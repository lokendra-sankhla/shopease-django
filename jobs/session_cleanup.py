"""
Job 1 (background part): every few minutes remove the sessions of people who
went away, so they are logged out even if they never click again.

Only the login ticket (the session row) is deleted. The user's account, cart,
orders and wishlist stay in the database untouched.
"""
import logging

from django.contrib.sessions.backends.db import SessionStore
from django.contrib.sessions.models import Session
from django.utils import timezone

from .idle import is_idle, log_idle_logout

logger = logging.getLogger(__name__)


def clean_sessions():
    """Returns how many sessions were removed."""
    now = timezone.now()
    removed = 0

    # 1) Sessions that Django itself already considers expired
    expired = Session.objects.filter(expire_date__lte=now)
    removed += expired.count()
    expired.delete()

    # 2) Sessions of people who have been idle for too long
    for row in Session.objects.filter(expire_date__gt=now).iterator():
        try:
            data = SessionStore().decode(row.session_data)
        except Exception:
            continue

        if is_idle(data):
            log_idle_logout(data.get("user_id"))
            row.delete()
            removed += 1

    logger.info("clean_sessions: %s session(s) removed.", removed)

    return removed
