from django.conf import settings
from rest_framework import serializers

from .models import MenuImportJob


class MenuImportJobSerializer(serializers.ModelSerializer):
    """Read shape for the dashboard. `items` is the sanitized draft with
    `duplicate_of` annotations computed against the *current* menu (see
    views), only present once the job is ready for review."""

    items = serializers.SerializerMethodField()
    truncated = serializers.SerializerMethodField()

    class Meta:
        model = MenuImportJob
        fields = [
            "id", "status", "error_code", "source_kind", "file_count", "page_count",
            "created_at", "finished_at", "created_items_count", "items", "truncated",
        ]

    def get_items(self, job):
        return self.context.get("items")

    def get_truncated(self, job):
        return bool((job.result or {}).get("truncated"))


class ConfirmRowSerializer(serializers.Serializer):
    # Loose on purpose: the real rules are DashboardMenuItemWriteSerializer's
    # (run per row in service.confirm_import). These only bound the input.
    name = serializers.CharField(allow_blank=True, max_length=400, trim_whitespace=True)
    price = serializers.CharField(allow_blank=True, max_length=32, trim_whitespace=True)


class ConfirmSerializer(serializers.Serializer):
    items = ConfirmRowSerializer(many=True, allow_empty=False)
    make_available = serializers.BooleanField(default=True)

    def validate_items(self, items):
        if len(items) > settings.MENU_IMPORT_MAX_ITEMS:
            raise serializers.ValidationError(f"At most {settings.MENU_IMPORT_MAX_ITEMS} items per import.")
        return items
