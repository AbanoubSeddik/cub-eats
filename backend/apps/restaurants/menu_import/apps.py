from django.apps import AppConfig


class MenuImportConfig(AppConfig):
    """Import a restaurant's menu from a photo/PDF with Claude — see
    CLAUDE.md "Menu import from photo/PDF". Its own Django app (own label,
    own migrations) rather than more models in apps.restaurants, so it can
    evolve without touching that app's migration chain."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.restaurants.menu_import"
    label = "menu_import"
    verbose_name = "Menu import"
