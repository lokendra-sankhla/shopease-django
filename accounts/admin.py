from django.contrib import admin
from .models import User


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = ("email", "name", "role", "is_guest", "is_active")
    list_filter = ("role", "is_guest", "is_active")
    search_fields = ("email", "name")

    def get_readonly_fields(self, request, obj=None):
        # The email can be set when a user is created, never changed afterwards
        if obj is not None:
            return ("email",)

        return ()
