"""What a CUB Eats Live Activity shows — one definition shared by the app
(GET snapshot endpoint → plugin → ActivityKit, locally) and the APNs sender
(remote push-to-update), so the two can never disagree.

The JSON keys here are the *Swift property names* of
``OrderActivityAttributes`` / ``OrderActivityAttributes.ContentState``
(frontend/student-app/ios/App/Shared/OrderActivityAttributes.swift). Apple
decodes ``content-state`` with a default ``JSONDecoder`` ("don't use any
custom JSON encoding strategies"), so:

- keys are exactly the camelCase property names;
- times are plain integers (Unix seconds) — NOT ``Date``: a default
  decoder reads a ``Date`` as seconds since 2001-01-01, a silent 31-year
  error if the server sent 1970-based numbers;
- optionals may be null or absent.

Keep this file and the Swift struct in lockstep (the tests pin the key set).
"""

from django.utils import timezone

from apps.orders import eta
from apps.orders.models import OrderStatus

# The progress the activity draws: placed → confirmed → out for delivery →
# delivered. Refused/cancelled/expired are terminal "failed" states.
STEPS = {
    OrderStatus.PLACED: 0,
    OrderStatus.CONFIRMED: 1,
    OrderStatus.OUT_FOR_DELIVERY: 2,
    OrderStatus.DELIVERED: 3,
}
FAILED_STEP = -1

# The activity ends on any of these.
ENDING_STATUSES = frozenset({OrderStatus.DELIVERED, OrderStatus.REFUSED, OrderStatus.CANCELLED, OrderStatus.EXPIRED})

ATTRIBUTE_KEYS = ("orderId", "orderNumber", "restaurantName", "dropOff")
CONTENT_STATE_KEYS = ("status", "step", "readyAt", "etaAt", "updatedAt")

MAX_DROP_OFF_LENGTH = 60


def _unix(moment):
    return int(moment.timestamp()) if moment else None


def drop_off_label(order):
    """"Krupp — Block A", "Nordmetall", or the custom address (shortened)."""
    point = order.drop_point if order.drop_point_id else None
    if point is not None:
        college = point.college.name
        return f"{college} — Block {point.block_label}" if point.block_label else college
    label = (order.custom_address or "").strip() or "Custom drop-off"
    if len(label) > MAX_DROP_OFF_LENGTH:
        label = label[: MAX_DROP_OFF_LENGTH - 1].rstrip() + "…"
    return label


def attributes(order):
    """Static data, fixed when the activity starts."""
    return {
        "orderId": order.id,
        "orderNumber": order.order_number,
        "restaurantName": order.restaurant.name,
        "dropOff": drop_off_label(order),
    }


def content_state(order, now=None):
    """Dynamic data: status, step, ready time and arrival estimate (from
    apps/orders/eta.py — never recomputed differently here)."""
    now = now or timezone.now()
    return {
        "status": order.status,
        "step": STEPS.get(order.status, FAILED_STEP),
        "readyAt": _unix(order.ready_at) if order.status in (OrderStatus.CONFIRMED, OrderStatus.OUT_FOR_DELIVERY) else None,
        "etaAt": _unix(eta.estimated_delivery_at(order, now)),
        "updatedAt": _unix(now),
    }


def is_ending(order):
    return order.status in ENDING_STATUSES
