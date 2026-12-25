from django.contrib import admin

from .models import LiveActivityToken


@admin.register(LiveActivityToken)
class LiveActivityTokenAdmin(admin.ModelAdmin):
    """Read-only, and never shows the token (not even encrypted)."""

    list_display = ("id", "order", "student", "created_at", "updated_at", "last_sent_at")
    fields = ("order", "student", "created_at", "updated_at", "last_sent_at")
    readonly_fields = fields
    raw_id_fields = ("order", "student")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
