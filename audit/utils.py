import logging
from datetime import date, datetime, time, timedelta
from django.db import transaction
from django.utils import timezone
from .context import client_ip, get_request
from .models import AuditLog

logger = logging.getLogger(__name__)

SYSTEM = {"user": None, "user_name": "System", "user_email": "", "user_role": ""}
VISITOR = {"user": None, "user_name": "Visitor", "user_email": "", "user_role": ""}
RAZORPAY = {"user": None, "user_name": "Razorpay (webhook)", "user_email": "", "user_role": ""}


def _actor_from_user(user):
    return {
        "user": user, "user_name": user.name,
        "user_email": user.email, "user_role": user.role,
    }


def actor_of(request, user=None):
    """Who is doing this: the given user, the logged-in user of the request, or System / Visitor."""
    if user is not None:
        return _actor_from_user(user)

    if request is None:
        return SYSTEM

    if request.path.endswith("/razorpay/webhook/"):
        return RAZORPAY

    session = getattr(request, "session", None)
    user_id = session.get("user_id") if session is not None else None

    if not user_id:
        return VISITOR

    # One lookup per request and person (an import can write many entries)
    cached = getattr(request, "_audit_actor", None)

    if cached and cached[0] == user_id:
        return cached[1]

    from accounts.models import User

    found = User.objects.filter(pk=user_id).first()
    actor = _actor_from_user(found) if found else VISITOR

    request._audit_actor = (user_id, actor)

    return actor


def log_event(action, module, *, summary="", object_type="", object_id="",
              object_repr="", changes=None, user=None):
    """
    Write one audit entry. A problem in the log must never break the site, so
    every error is caught (inside its own savepoint, which keeps the caller's
    transaction usable).
    """
    request = get_request()
    actor = actor_of(request, user)

    try:
        with transaction.atomic():
            AuditLog.objects.create(
                user=actor["user"],
                user_name=actor["user_name"][:100],
                user_email=actor["user_email"][:254],
                user_role=actor["user_role"][:20],
                action=action,
                module=module,
                object_type=object_type[:50],
                object_id=str(object_id)[:30],
                object_repr=str(object_repr)[:255],
                summary=summary[:255],
                changes=changes or [],
                ip_address=client_ip(request),
                path=(request.get_full_path()[:255] if request is not None else ""),
                method=(request.method if request is not None else ""),
            )
    except Exception:
        logger.exception("Could not write the audit log entry.")


# ---------- dates ----------

def parse_date(text):
    try:
        return date.fromisoformat(text)
    except (TypeError, ValueError):
        return None


def day_start(day):
    return timezone.make_aware(datetime.combine(day, time.min), timezone.get_current_timezone())


def day_end(day):
    return day_start(day) + timedelta(days=1)
