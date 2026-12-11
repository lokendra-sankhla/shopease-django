from django.conf import settings
from django.http.request import split_domain_port

# Signed cookie: "<user id>|<page address>". Only the server can write a valid one.
COOKIE_NAME = "last_page"
COOKIE_SALT = "last-page"

# The visitor's choice in the cookie banner ("yes" or "no"), saved by the browser
CONSENT_COOKIE = "cookie_consent"

# Pages that are never remembered (login flow, payment return pages, files)
SKIP_PREFIXES = (
    "/login/", "/register/", "/guest/", "/logout/",
    "/static/", "/media/", "/admin/",
    "/orders/razorpay/", "/orders/paid/", "/orders/unpaid/", "/orders/pay/", "/orders/placed/",
)

MAX_LENGTH = 500


def is_admin_site(request):
    """True when the request came to the admin address (settings.ADMIN_HOST)."""
    admin_host = getattr(settings, "ADMIN_HOST", "")

    if not admin_host:
        return False

    domain, _port = split_domain_port(request.get_host())

    return domain == admin_host


class LastPageMiddleware:
    """
    Remembers the last normal page a logged-in customer or admin opened, in a
    cookie that lasts LAST_PAGE_COOKIE_AGE (24 hours) from the last page seen.
    Only when the visitor accepted cookies in the banner. After the next login
    the site opens that page. When cookies are declined the cookie is removed.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)

        if request.COOKIES.get(CONSENT_COOKIE) == "no" and COOKIE_NAME in request.COOKIES:
            response.delete_cookie(COOKIE_NAME)

        if self._should_remember(request, response):
            response.set_signed_cookie(
                COOKIE_NAME,
                "%s|%s" % (request.session["user_id"], request.get_full_path()),
                salt=COOKIE_SALT,
                max_age=settings.LAST_PAGE_COOKIE_AGE,
                httponly=True,
                samesite="Lax",
                secure=request.is_secure(),
            )

        return response

    def _should_remember(self, request, response):

        # No saving until the visitor has accepted cookies
        if request.COOKIES.get(CONSENT_COOKIE) != "yes":
            return False

        if request.method != "GET" or response.status_code != 200 or response.streaming:
            return False

        # Only registered users (a guest never logged in)
        if not request.session.get("user_id") or request.session.get("is_guest"):
            return False

        # Only real pages: no AJAX, JSON, PDF or files
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return False

        if not response.get("Content-Type", "").startswith("text/html"):
            return False

        path = request.get_full_path()

        if len(path) > MAX_LENGTH or path.startswith(SKIP_PREFIXES):
            return False

        return True
