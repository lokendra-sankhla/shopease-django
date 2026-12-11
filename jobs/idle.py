"""Small helpers shared by the idle-logout middleware and the cleanup job."""
import time

from django.conf import settings


def timeout_seconds():
    """The idle limit in seconds. 0 means the feature is switched off."""
    return max(0, int(settings.SESSION_TIMEOUT_MINUTES)) * 60


def is_idle(data, now=None):
    """
    Has this logged-in session been silent for too long?
    `data` is the decoded session dictionary.
    """
    limit = timeout_seconds()

    if not limit or not data.get("user_id"):
        return False

    # The private admin link keeps its long (30 day) session
    if data.get("no_idle_timeout"):
        return False

    last = data.get("last_activity")

    if not last:
        return False

    return (now or time.time()) - last > limit


def log_idle_logout(user_id):
    """Write 'logged out after N minutes' in the audit log (registered users only)."""
    from accounts.models import User
    from audit.utils import log_event

    user = User.objects.filter(pk=user_id).first()

    if user is None or user.is_guest:
        return

    log_event(
        "logout", "Security",
        summary=f"Logged out after {settings.SESSION_TIMEOUT_MINUTES} minutes of inactivity",
        object_type="User", object_id=user.id, object_repr=f"{user.name} ({user.email})",
        user=user,
    )
