from django.db import models
from django.utils import timezone

ACTION_CHOICES = [
    ("create", "Created"),
    ("update", "Updated"),
    ("delete", "Deleted"),
    ("login", "Login"),
    ("login_failed", "Failed login"),
    ("logout", "Logout"),
    ("export", "Exported"),
]

MODULE_CHOICES = [
    ("Security", "Security"),
    ("Accounts", "Accounts"),
    ("Categories", "Categories"),
    ("Products", "Products"),
    ("Orders", "Orders"),
    ("Reviews", "Reviews"),
    ("Audit", "Audit"),
]

# Bootstrap badge colour of every action
ACTION_BADGES = {
    "create": "success",
    "update": "primary",
    "delete": "danger",
    "login": "info",
    "login_failed": "warning",
    "logout": "secondary",
    "export": "dark",
}


class AuditLog(models.Model):
    """
    One line of the audit trail: who did what, to which record, when and from where.
    An entry is written once and never changed. The person is also copied into the
    entry (name, email, role) so it still reads correctly after the user is deleted.
    """

    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    user = models.ForeignKey(
        "accounts.User", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="audit_logs",
    )
    user_name = models.CharField(max_length=100, blank=True)
    user_email = models.CharField(max_length=254, blank=True)
    user_role = models.CharField(max_length=20, blank=True)

    action = models.CharField(max_length=20, choices=ACTION_CHOICES, db_index=True)
    module = models.CharField(max_length=30, choices=MODULE_CHOICES, db_index=True)

    object_type = models.CharField(max_length=50, blank=True)
    object_id = models.CharField(max_length=30, blank=True)
    object_repr = models.CharField(max_length=255, blank=True)

    summary = models.CharField(max_length=255, blank=True)

    # [{"field": "price", "label": "Price", "old": "1000.00", "new": "900.00"}, ...]
    changes = models.JSONField(default=list, blank=True)

    ip_address = models.GenericIPAddressField(null=True, blank=True)
    path = models.CharField(max_length=255, blank=True)
    method = models.CharField(max_length=10, blank=True)

    class Meta:
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return f"{self.created_at:%d/%m/%Y %H:%M} {self.user_name} {self.get_action_display()} {self.object_repr}"

    @property
    def badge(self):
        return ACTION_BADGES.get(self.action, "secondary")

    def save(self, *args, **kwargs):
        # An entry can be added, never edited
        if not self._state.adding:
            raise ValueError("Audit log entries cannot be changed.")

        super().save(*args, **kwargs)


class AuditSeen(models.Model):
    """
    How far an admin has read the notifications (the id of the last entry they saw),
    so the bell can show how many are new. Not part of the audit trail itself.
    """

    user = models.OneToOneField(
        "accounts.User", on_delete=models.CASCADE, related_name="audit_seen",
    )
    last_seen_id = models.BigIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.user_id} has read up to {self.last_seen_id}"
