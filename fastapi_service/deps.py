"""
What every API endpoint needs, in one place:

  * who is calling       -> the Django login session (same cookie as the website)
  * the idle logout      -> same rule as the website (jobs app)
  * the origin check     -> a web page of another site cannot make a logged-in
                            visitor's browser change data through the API
  * clean database use   -> connections are closed after each call
"""
import ipaddress
import time
from contextlib import contextmanager

from django.conf import settings
from django.contrib.sessions.backends.db import SessionStore
from django.db import close_old_connections
from django.http import HttpRequest
from fastapi import Depends, Request

from audit.context import reset_request, set_request

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

# The session is written to the database at most this often (same as jobs/middleware.py)
STAMP_EVERY_SECONDS = 30


class ApiError(Exception):
    """Raise this anywhere: the caller gets  {"ok": false, "error": message}  with this status."""

    def __init__(self, status, message, extra=None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.extra = extra or {}      # more fields for the JSON, e.g. {"errors": {...}}


# ---------------------------------------------------------------- the caller

def _valid_ip(text):
    """The audit log column is an IP field: anything else (like the test client's name) is left out."""
    try:
        ipaddress.ip_address(text)
    except ValueError:
        return ""

    return text


class ApiContext:
    """Who is calling. `request` is a Django-style request, so the existing helpers work with it."""

    def __init__(self, request, session):
        self.session = session
        self.request = self._django_request(request, session)
        self.host = request.headers.get("host", "")
        self.cookie_key = request.cookies.get(settings.SESSION_COOKIE_NAME)

    @staticmethod
    def _django_request(request, session):
        shim = HttpRequest()
        shim.method = request.method
        shim.path = shim.path_info = request.url.path
        shim.META["REMOTE_ADDR"] = _valid_ip(request.client.host if request.client else "")
        shim.META["QUERY_STRING"] = request.url.query
        shim.session = session

        return shim

    @property
    def user_id(self):
        return self.session.get("user_id")

    @property
    def role(self):
        return self.session.get("role")

    @property
    def is_admin(self):
        return bool(self.user_id) and self.role == "admin"

    @property
    def is_real_user(self):
        """Logged in and not a guest."""
        return bool(self.user_id) and not self.session.get("is_guest")

    @property
    def is_admin_site(self):
        """The request came to the admin address (settings.ADMIN_HOST), like accounts.middleware.is_admin_site."""
        admin_host = getattr(settings, "ADMIN_HOST", "")

        return bool(admin_host) and self.host.split(":")[0].lower() == admin_host

    def commit(self, response):
        """
        Call at the end of an endpoint that may have changed the session (cart, login ...).
        It saves the session and, when the session is new or has a new key, sends its
        cookie - the same cookie the website uses, so both sides share the login and the cart.
        """
        session = self.session

        if not session.modified:
            return

        session.save()

        if session.session_key and session.session_key != self.cookie_key:
            response.set_cookie(
                settings.SESSION_COOKIE_NAME,
                session.session_key,
                max_age=None if session.get_expire_at_browser_close() else session.get_expiry_age(),
                path=settings.SESSION_COOKIE_PATH,
                domain=settings.SESSION_COOKIE_DOMAIN,
                secure=settings.SESSION_COOKIE_SECURE or False,
                httponly=settings.SESSION_COOKIE_HTTPONLY,
                samesite=settings.SESSION_COOKIE_SAMESITE or None,
            )

            self.cookie_key = session.session_key

    def forget_cookie(self, response):
        """After a logout: remove the session cookie."""
        response.delete_cookie(
            settings.SESSION_COOKIE_NAME,
            path=settings.SESSION_COOKIE_PATH,
            domain=settings.SESSION_COOKIE_DOMAIN,
        )

    def save_session(self):
        """Write changes made to the session (for example the recently viewed list)."""
        if not self.session.session_key:
            return

        try:
            self.session.save()
        except Exception:
            # The session was removed a moment ago (logout): nothing to save
            pass


def _check_origin(request):
    """
    A browser always tells where a request comes from (the Origin header).
    A request that changes data must come from this API itself or from a site
    listed in API_ALLOWED_ORIGINS (.env). Tools such as curl send no Origin.
    """
    if request.method in SAFE_METHODS:
        return

    origin = request.headers.get("origin")

    if origin is None:
        return

    own = f"{request.url.scheme}://{request.url.netloc}"
    allowed = set(getattr(settings, "API_ALLOWED_ORIGINS", [])) | {own}

    if origin not in allowed:
        raise ApiError(403, "This site is not allowed to use the API.")


def _load_session(request):
    from jobs.idle import is_idle, log_idle_logout, timeout_seconds

    key = request.cookies.get(settings.SESSION_COOKIE_NAME)

    try:
        session = SessionStore(session_key=key)

        if session.get("user_id"):

            # The idle logout of the website: a long silence ends the login
            if is_idle(session):
                log_idle_logout(session.get("user_id"))
                session.flush()

            # Using the API counts as being active
            elif timeout_seconds():
                now = time.time()
                last = session.get("last_activity")

                if not last or now - last >= STAMP_EVERY_SECONDS:
                    session["last_activity"] = now

                    try:
                        session.save()
                    except Exception:
                        pass

                    session.modified = False

        return session
    finally:
        close_old_connections()


def get_context(request: Request) -> ApiContext:
    """Dependency: anybody (logged in or not)."""
    _check_origin(request)

    return ApiContext(request, _load_session(request))


def require_login(ctx: ApiContext = Depends(get_context)) -> ApiContext:
    """Dependency: a logged-in user (a guest counts, like on the website)."""
    if not ctx.user_id:
        raise ApiError(401, "Please login.")

    return ctx


def require_admin(ctx: ApiContext = Depends(get_context)) -> ApiContext:
    """Dependency: a logged-in admin."""
    if not ctx.user_id:
        raise ApiError(401, "Please login.")

    if ctx.role != "admin":
        raise ApiError(403, "Only an admin can do this.")

    return ctx


# ---------------------------------------------------------------- database work

@contextmanager
def scope(ctx):
    """
    Wrap the body of every endpoint:  with scope(ctx): ...
    The audit log learns who did the change, and the database connection of
    this thread is closed at the end (Django does this for you on the website).
    """
    token = set_request(ctx.request)
    close_old_connections()

    try:
        yield
    finally:
        reset_request(token)
        close_old_connections()


# ---------------------------------------------------------------- a request for PDFs

def site_request(ctx):
    """
    A Django-style request that looks like it came to the website (SITE_URL),
    for the PDF code (it needs a host to turn /static/... into full addresses).
    """
    from urllib.parse import urlparse

    site = urlparse(getattr(settings, "SITE_URL", "http://localhost:8000"))

    shim = HttpRequest()
    shim.method = "GET"
    shim.path = shim.path_info = "/"
    shim.META["HTTP_HOST"] = site.netloc
    shim.META["SERVER_NAME"] = site.hostname or "localhost"
    shim.META["SERVER_PORT"] = str(site.port or (443 if site.scheme == "https" else 80))
    shim.META["wsgi.url_scheme"] = site.scheme or "http"
    shim.session = ctx.session

    return shim
