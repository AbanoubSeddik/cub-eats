"""Privacy / data-minimisation helpers (see PRIVACY_NOTES.md and CLAUDE.md's
"Security hardening: settings, uploads, privacy").

Kept in one place, called from a couple of surgical hook points
(apps/orders/services.py, apps/orders/views.DashboardOrderHistoryView) and
the purge_old_personal_data management command, so the retention rules are
readable as a whole.
"""

from datetime import timedelta

from django.conf import settings
from django.utils import timezone


# ---- Restaurant-dashboard phone visibility ---------------------------------

def phone_visibility_cutoff(now=None):
    """Orders placed before this instant show the restaurant a masked
    student phone number and can't be found by phone-number search.
    Active orders (Queue) are unaffected — staff/drivers need the number to
    reach the student; history beyond a few days doesn't."""
    return (now or timezone.now()) - timedelta(days=settings.DASHBOARD_PHONE_VISIBLE_DAYS)


def mask_phone(phone):
    """"+4915123456789" -> "+49•••••••••89": keeps the country code (so
    staff can still tell a foreign number from a German one) and the last
    two digits (enough to tell two regulars apart in a list), nothing that
    lets the number be dialled or looked up."""
    if not phone:
        return phone
    head, tail = phone[:3], phone[-2:]
    hidden = max(len(phone) - len(head) - len(tail), 0)
    return f"{head}{'•' * hidden}{tail}"


def mask_old_phone_numbers(serialized_orders, cutoff):
    """In-place on OrderDashboardSerializer output (a list of dicts). Uses
    the serialized `placed_at` (ISO string) so this works on already-paged
    data without a second query."""
    from django.utils.dateparse import parse_datetime

    for order in serialized_orders:
        placed_at = parse_datetime(order.get("placed_at") or "")
        if placed_at is not None and placed_at < cutoff:
            order["student_phone_number"] = mask_phone(order.get("student_phone_number"))
            order["student_phone_masked"] = True
        else:
            order["student_phone_masked"] = False
    return serialized_orders


# ---- Driver live position --------------------------------------------------

def clear_driver_position_if_idle(driver_id):
    """Forget a driver's last GPS fix once they have no out_for_delivery
    order left. update_driver_location() already refuses to *store* a
    position outside an active delivery; this closes the other end, so the
    last point of a round (often right next to where the driver lives or
    parks) isn't kept indefinitely. Called after a transition out of
    out_for_delivery and after an unassign. Cheap: one EXISTS + at most one
    UPDATE, inside the caller's transaction."""
    if driver_id is None:
        return False
    from apps.orders.models import Order, OrderStatus
    from apps.restaurants.models import Driver

    if Order.objects.filter(driver_id=driver_id, status=OrderStatus.OUT_FOR_DELIVERY).exists():
        return False
    return bool(
        Driver.objects.filter(pk=driver_id)
        .exclude(last_lat__isnull=True, last_lng__isnull=True, last_location_at__isnull=True)
        .update(last_lat=None, last_lng=None, last_location_at=None)
    )
