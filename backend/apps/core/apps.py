from django.apps import AppConfig


class CoreConfig(AppConfig):
    """Cross-cutting platform plumbing that doesn't belong to any one
    domain app: production-config system checks, DRF deny-by-default
    permission + default throttles, list pagination, image-upload
    sanitizing, privacy/retention helpers, the health endpoint. See
    CLAUDE.md's "Security hardening: settings, uploads, privacy"."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.core"
    label = "core"

    def ready(self):
        from . import checks  # noqa: F401  (registers the system checks)
