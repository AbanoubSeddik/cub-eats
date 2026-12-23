from django.apps import AppConfig


class OrdersConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.orders"
    label = "orders"

    def ready(self):
        from . import checks, scheduler, signals  # noqa: F401

        scheduler.start_expiry_sweep_thread()
