from django.contrib import admin

from .models import MenuImportJob


@admin.register(MenuImportJob)
class MenuImportJobAdmin(admin.ModelAdmin):
    """Read-only cost/usage visibility for the founder."""

    list_display = ["id", "restaurant", "status", "error_code", "source_kind", "file_count", "page_count",
                    "input_tokens", "output_tokens", "model_used", "created_items_count", "created_at"]
    list_filter = ["status", "error_code", "source_kind"]
    search_fields = ["restaurant__name", "request_id"]
    readonly_fields = [f.name for f in MenuImportJob._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
