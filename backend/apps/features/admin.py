from django.contrib import admin

from .models import FeatureFlag


@admin.register(FeatureFlag)
class FeatureFlagAdmin(admin.ModelAdmin):
    list_display = ("key", "enabled", "rollout_percentage", "audience", "updated_at")
    list_editable = ("enabled", "rollout_percentage")
    list_filter = ("enabled", "audience")
    search_fields = ("key", "description")
    readonly_fields = ("created_at", "updated_at")
    fieldsets = (
        (None, {"fields": ("key", "description")}),
        ("Who gets it", {"fields": ("enabled", "audience", "rollout_percentage")}),
        ("History", {"fields": ("created_at", "updated_at")}),
    )
    # Flags are UI switches only (GET /api/features/ is public); never use
    # one to protect anything — see apps/features/models.py.
