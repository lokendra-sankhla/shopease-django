"""
Where does a page get its data from?  The database (as always) or the FastAPI service.

  .env      DATA_SOURCE=db      (default)  or  DATA_SOURCE=api
  one page  ?source=api  or  ?source=db   overrides .env for that request only

A view opts in with one line above it:

    @use_api(api_views.product_list)
    def product_list(request):
        ...the normal database code, untouched...

With source "db" the normal view runs. With "api" the API version of the view runs
(it fills the same template). When the API cannot be reached the normal view runs
instead and the page shows a small notice.
"""
import functools
import json
import logging
from urllib import error as urlerror
from urllib import parse as urlparse
from urllib import request as urlrequest

from django.conf import settings
from django.contrib import messages
from django.http import Http404

log = logging.getLogger(__name__)

SOURCES = ("db", "api")

FALLBACK_NOTICE = "The API is not reachable right now, so this page was loaded from the database."


class ApiUnavailable(Exception):
    """The API did not give a usable answer (down, too slow, an error, or an old version)."""


def get_source(request):
    """'db' or 'api' for this request: ?source= wins, then DATA_SOURCE from .env."""
    asked = request.GET.get("source", "").strip().lower()

    if asked in SOURCES:
        return asked

    default = str(getattr(settings, "DATA_SOURCE", "db")).strip().lower()

    return default if default in SOURCES else "db"


def api_get(request, path, params=None):
    """
    GET {API_URL}{path} and return the JSON as a dict.

    The visitor's session cookie is forwarded, so the API sees the same login.
    A 404 from the API is a real "not found" (Http404). Anything else that goes
    wrong raises ApiUnavailable, so the caller can fall back to the database.
    """
    clean = {}

    for key, value in (params or {}).items():
        if value is None or value == "" or value == []:
            continue

        clean[key] = value

    url = settings.API_URL.rstrip("/") + path

    if clean:
        url += "?" + urlparse.urlencode(clean, doseq=True)

    headers = {"Accept": "application/json"}
    session_key = request.COOKIES.get(settings.SESSION_COOKIE_NAME)

    if session_key:
        headers["Cookie"] = f"{settings.SESSION_COOKIE_NAME}={session_key}"

    timeout = float(getattr(settings, "API_TIMEOUT_SECONDS", 5))

    try:
        with urlrequest.urlopen(urlrequest.Request(url, headers=headers), timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))

    except urlerror.HTTPError as error:
        # The API answered: 404 means the thing really does not exist
        if error.code == 404:
            raise Http404("Not found")

        raise ApiUnavailable(f"The API answered {error.code} for {path}")

    except (urlerror.URLError, OSError, ValueError) as error:
        # Not running, refused, timed out, or not JSON
        raise ApiUnavailable(f"The API could not be used for {path}: {error}")


def use_api(api_view, notice=True):
    """
    Decorator for a Django view: run `api_view` instead when the source is "api".
    `api_view` takes the same arguments and returns a response (or raises ApiUnavailable).
    notice=False: no "API not reachable" toast on fallback (for background JSON calls like the search box).
    The answer carries an X-Data-Source header (db or api) so you can see which side served it.
    """
    def decorator(db_view):

        @functools.wraps(db_view)
        def wrapper(request, *args, **kwargs):

            if get_source(request) == "api":
                try:
                    response = api_view(request, *args, **kwargs)
                except ApiUnavailable as error:
                    log.warning("API mode: %s - using the database instead.", error)

                    # A "Load more" click would pile the notice up: only full pages show it
                    if notice and request.GET.get("ajax") != "1":
                        messages.warning(request, FALLBACK_NOTICE)
                else:
                    response["X-Data-Source"] = "api"
                    return response

            response = db_view(request, *args, **kwargs)
            response["X-Data-Source"] = "db"

            return response

        return wrapper

    return decorator
