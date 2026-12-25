from django.apps import AppConfig


class FeaturesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.features"
    label = "features"
    verbose_name = "Feature flags"

    def ready(self):
        from . import signals  # noqa: F401 — cache invalidation on save/delete
