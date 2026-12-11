import time

from django.http import JsonResponse
from django.views.decorators.cache import never_cache

from .idle import timeout_seconds


@never_cache
def session_status(request):
    """
    Tiny JSON answer for static/session_watch.js:
      {"logged_in": false}                       -> session is over (or never existed)
      {"logged_in": true, "remaining": 123}      -> seconds left before the idle logout
      {"logged_in": true, "remaining": null}     -> this session never times out

    IdleTimeoutMiddleware runs before this view and ends an expired session, so an
    idle user simply gets logged_in = false. This path is in BACKGROUND_PATHS
    (jobs/middleware.py), so asking does NOT count as activity and never extends
    the session.
    """
    session = request.session

    if not session.get("user_id"):
        return JsonResponse({"logged_in": False})

    limit = timeout_seconds()

    if not limit or session.get("no_idle_timeout"):
        return JsonResponse({"logged_in": True, "remaining": None})

    last = session.get("last_activity") or time.time()
    remaining = max(0, int(limit - (time.time() - last)))

    return JsonResponse({
        "logged_in": True,
        "remaining": remaining,
        "guest": bool(session.get("is_guest")),
    })
