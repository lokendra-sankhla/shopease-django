import csv
from datetime import timedelta
from django.db.models import Max
from django.http import Http404, HttpResponse, JsonResponse
from django.urls import reverse
from django.views.decorators.http import require_POST
from django.shortcuts import render
from django.utils import timezone
from accounts.decorators import admin_required
from config.utils import decrypt_pk, encrypt_pk
from .models import ACTION_CHOICES, MODULE_CHOICES, AuditLog, AuditSeen
from .utils import day_end, day_start, log_event, parse_date

PAGE_LIMIT = 5000        # rows shown in the table; narrow the dates for more
EXPORT_LIMIT = 50000


def _filters(request):
    """From / To / Action / Module of the filter form. No dates in the address means today."""
    today = timezone.localdate()

    if "from" not in request.GET and "to" not in request.GET:
        date_from = date_to = today
    else:
        date_from = parse_date(request.GET.get("from"))
        date_to = parse_date(request.GET.get("to"))

    action = request.GET.get("action", "")
    module = request.GET.get("module", "")

    if action not in dict(ACTION_CHOICES):
        action = ""

    if module not in dict(MODULE_CHOICES):
        module = ""

    return date_from, date_to, action, module


def _entries(date_from, date_to, action, module):
    entries = AuditLog.objects.all()

    if date_from:
        entries = entries.filter(created_at__gte=day_start(date_from))

    if date_to:
        entries = entries.filter(created_at__lt=day_end(date_to))

    if action:
        entries = entries.filter(action=action)

    if module:
        entries = entries.filter(module=module)

    return entries


@admin_required
def audit_list(request):
    date_from, date_to, action, module = _filters(request)

    entries = _entries(date_from, date_to, action, module)
    total = entries.count()
    entries = list(entries[:PAGE_LIMIT])

    for entry in entries:
        entry.enc = encrypt_pk(entry.pk)
        entry.preview = [
            f"{change['label']}: {change['old'] or '—'} → {change['new'] or '—'}"
            for change in entry.changes[:3]
        ]
        entry.more = max(0, len(entry.changes) - 3)

    today = timezone.localdate()
    yesterday = today - timedelta(days=1)
    month_start = today.replace(day=1)

    active_range = ""

    if date_from and date_to:
        if date_from == date_to == today:
            active_range = "today"
        elif date_from == date_to == yesterday:
            active_range = "yesterday"
        elif date_from == month_start and date_to == today:
            active_range = "month"

    return render(request, "audit/audit_list.html", {
        "entries": entries,
        "total": total,
        "truncated": total > PAGE_LIMIT,
        "page_limit": PAGE_LIMIT,
        "actions": ACTION_CHOICES,
        "modules": MODULE_CHOICES,
        "action": action,
        "module": module,
        "date_from": date_from.isoformat() if date_from else "",
        "date_to": date_to.isoformat() if date_to else "",
        "today": today.isoformat(),
        "yesterday": yesterday.isoformat(),
        "month_start": month_start.isoformat(),
        "active_range": active_range,
        "query": request.GET.urlencode() if request.GET else "from=%s&to=%s" % (today.isoformat(), today.isoformat()),
    })


@admin_required
def audit_detail(request, pk):
    entry_id = decrypt_pk(pk)
    entry = AuditLog.objects.filter(pk=entry_id).first() if entry_id else None

    if entry is None:
        raise Http404("Audit entry not found")

    return render(request, "audit/audit_detail.html", {"entry": entry})


def _safe_cell(value):
    """A spreadsheet runs text that starts with = + - @ as a formula: make it plain text."""
    text = "" if value is None else str(value)

    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


@admin_required
def audit_export(request):
    """The entries of the current filter as a CSV file (the export itself is logged too)."""
    date_from, date_to, action, module = _filters(request)

    entries = _entries(date_from, date_to, action, module)[:EXPORT_LIMIT]

    stamp = timezone.localtime().strftime("%Y%m%d-%H%M")

    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="audit-log-{stamp}.csv"'
    response.write("﻿")        # so Excel reads the rupee sign and other letters correctly

    writer = csv.writer(response)
    writer.writerow([
        "Date & time", "User", "Email", "Role", "Action", "Module",
        "Record", "Summary", "Changes", "IP address", "Page",
    ])

    count = 0

    for entry in entries:
        changes = "; ".join(
            f"{change['label']}: {change['old'] or '—'} -> {change['new'] or '—'}" for change in entry.changes
        )

        writer.writerow([_safe_cell(value) for value in (
            timezone.localtime(entry.created_at).strftime("%d/%m/%Y %H:%M:%S"),
            entry.user_name, entry.user_email, entry.user_role,
            entry.get_action_display(), entry.module,
            f"{entry.object_type} {entry.object_repr}".strip(), entry.summary, changes,
            entry.ip_address or "", f"{entry.method} {entry.path}".strip(),
        )])
        count += 1

    log_event("export", "Audit", summary=f"Audit log exported ({count} entries)")

    return response


# =====================================================
# NOTIFICATIONS (the bell and the pop-ups in the top bar)
# =====================================================

# Logins, logouts, failed logins, and every change to a record (new orders included).
# Downloading the CSV is not a notification, and nobody is told about their own actions.
NOTIFY_ACTIONS = ("create", "update", "delete", "login", "login_failed", "logout")
BELL_ITEMS = 10          # entries in the bell list
TOAST_LIMIT = 5          # pop-ups sent at once

TOAST_ICONS = {
    "create": "success", "update": "info", "delete": "error",
    "login": "info", "login_failed": "warning", "logout": "info",
}


def _notify_feed(request):
    return (
        AuditLog.objects
        .filter(action__in=NOTIFY_ACTIONS)
        .exclude(user_id=request.session["user_id"])
    )


def _seen_row(request):
    """The admin's "read up to" marker. A first-time admin starts with nothing unread."""
    latest = AuditLog.objects.aggregate(last=Max("pk"))["last"] or 0
    row, _ = AuditSeen.objects.get_or_create(
        user_id=request.session["user_id"], defaults={"last_seen_id": latest},
    )
    return row


def _notice(entry, seen_id=0):
    who = entry.user_name or "Visitor"
    what = entry.summary or f"{entry.get_action_display()} {entry.object_repr}".strip()

    # "Customer: Logged in" reads better than the object name for sign-ins
    if entry.object_repr and entry.action not in ("login", "login_failed", "logout") \
            and entry.object_repr not in what:
        what = f"{what} ({entry.object_repr})"

    return {
        "id": entry.pk,
        "who": who,
        "what": what,
        "action": entry.get_action_display(),
        "badge": entry.badge,
        "icon": TOAST_ICONS.get(entry.action, "info"),
        "time": timezone.localtime(entry.created_at).strftime("%d/%m %I:%M %p"),
        "url": reverse("audit_detail", args=[encrypt_pk(entry.pk)]),
        "new": entry.pk > seen_id,
    }


@admin_required
def audit_notifications(request):
    """
    Answer for the bell: how many are unread and the latest few.
    With ?after=<id> it also lists the entries newer than that id (for pop-ups);
    without it only the newest id is returned, so the page starts with no pop-ups.
    """
    feed = _notify_feed(request)
    seen_id = _seen_row(request).last_seen_id

    unread = feed.filter(pk__gt=seen_id).count()
    latest = [_notice(entry, seen_id) for entry in feed[:BELL_ITEMS]]
    newest_id = AuditLog.objects.aggregate(last=Max("pk"))["last"] or 0

    fresh = []
    fresh_total = 0
    after = request.GET.get("after", "")

    if after.isdigit():
        newer = feed.filter(pk__gt=int(after))
        fresh_total = newer.count()
        fresh = [_notice(entry, seen_id) for entry in newer.order_by("pk")[:TOAST_LIMIT]]

    return JsonResponse({
        "unread": unread,
        "newest_id": newest_id,
        "items": latest,
        "fresh": fresh,
        "fresh_total": fresh_total,
    })


@require_POST
@admin_required
def audit_notifications_read(request):
    """Mark everything as read."""
    row = _seen_row(request)
    row.last_seen_id = AuditLog.objects.aggregate(last=Max("pk"))["last"] or 0
    row.save(update_fields=["last_seen_id", "updated_at"])

    return JsonResponse({"ok": True})
