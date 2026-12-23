"""Onboarding progress of one restaurant — shared by the founder's admin
columns and the dashboard's GET /api/onboarding/me/ so both always agree."""

import importlib.util


def stripe_status(restaurant):
    if not restaurant.stripe_account_id:
        return "not_started"
    if restaurant.stripe_charges_enabled:
        return "enabled"
    return "incomplete"


def progress_for(restaurant):
    from .visibility import is_listed

    return {
        "has_menu": restaurant.menu_items.filter(is_available=True).exists(),
        "has_photo": bool(restaurant.image) or bool(restaurant.image_url),
        "has_alert_phone": bool(restaurant.alert_phone),
        "has_drivers": restaurant.drivers.filter(is_active=True).exists(),
        "has_slots": restaurant.delivery_slots.filter(is_active=True).exists(),
        "stripe": stripe_status(restaurant),
        "is_open": restaurant.is_active,
        "listed": is_listed(restaurant),
    }


def menu_import_available():
    """Feature-detect the menu-import-from-photo feature (built separately in
    apps/restaurants/menu_import/). The join wizard only offers "Import from
    photo" when it exists; nothing here depends on it."""
    try:
        return importlib.util.find_spec("apps.restaurants.menu_import") is not None
    except (ImportError, ValueError):
        return False
