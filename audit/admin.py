from django.contrib import admin
from .models import AuditLog


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    """Read only: the trail cannot be added to, changed or deleted by hand."""

    list_display = ("created_at", "user_name", "action", "module", "object_repr", "summary")
    list_filter = ("action", "module")
    search_fields = ("user_name", "user_email", "object_repr", "summary")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
