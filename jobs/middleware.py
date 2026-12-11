"""
Job 1 (live part): log a user out when he has been inactive for too long.

Every request of a logged-in user (guests too) stamps the time in the session
("last_activity"). The next request after a long silence finds the old time and
ends the session.
"""
import time

from django.contrib import messages

from .idle import is_idle, log_idle_logout, timeout_seconds

# Written to the session at most this often (saves a database write per click)
STAMP_EVERY_SECONDS = 30

# The admin bell and the session timer (static/session_watch.js) ask the server on their own.
# That is not the person being active, so it must not keep the session alive.
BACKGROUND_PATHS = ("/audit/notifications/", "/session/status/")


class IdleTimeoutMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if timeout_seconds() and request.session.get("user_id"):
            self._check(request)

        return self.get_response(request)

    def _check(self, request):
        session = request.session

        if is_idle(session):
            user_id = session.get("user_id")
            was_guest = session.get("is_guest")

            log_idle_logout(user_id)
            session.flush()

            if not was_guest:
                messages.info(request, "You were logged out because you were inactive for a while.")

            return

        # A "background" request (the bell) does not count as activity
        if request.method == "GET" and request.path in BACKGROUND_PATHS:
            return

        now = time.time()
        last = session.get("last_activity")

        if not last or now - last >= STAMP_EVERY_SECONDS:
            session["last_activity"] = now
