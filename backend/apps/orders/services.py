from django.db import transaction
from django.utils import timezone

from . import realtime
from .models import Order, OrderStatus, OrderStatusEvent

# placed -> confirmed -> out_for_delivery
# placed -> refused
# (cancelled/expired/delivered are deliberately not in scope yet — see CLAUDE.md)
ALLOWED_TRANSITIONS = {
    OrderStatus.PLACED: {OrderStatus.CONFIRMED, OrderStatus.REFUSED},
    OrderStatus.CONFIRMED: {OrderStatus.OUT_FOR_DELIVERY},
    OrderStatus.OUT_FOR_DELIVERY: set(),
    OrderStatus.REFUSED: set(),
}

# Which denormalized timestamp field on Order to stamp for a given status.
STATUS_TIMESTAMP_FIELD = {
    OrderStatus.CONFIRMED: "confirmed_at",
    OrderStatus.OUT_FOR_DELIVERY: "out_for_delivery_at",
    OrderStatus.REFUSED: "refused_at",
}


class InvalidTransitionError(Exception):
    pass


@transaction.atomic
def transition_order_status(*, order_id, to_status, actor, reason=""):
    """The only place an Order's status is ever changed.

    Locks the order row, validates the transition against
    ALLOWED_TRANSITIONS, updates Order.status (+ its denormalized timestamp
    field), and writes an OrderStatusEvent audit record — all atomically.

    Idempotent: if the order is already in `to_status`, this is a no-op that
    returns the order as-is without writing a duplicate event. Safe to retry
    (e.g. a dashboard double-tap on [Accept] or a client resending after a
    dropped response).
    """
    order = Order.objects.select_for_update().get(pk=order_id)

    if order.status == to_status:
        return order

    allowed = ALLOWED_TRANSITIONS.get(order.status, set())
    if to_status not in allowed:
        raise InvalidTransitionError(
            f"Order #{order.order_number}: cannot go from '{order.status}' to '{to_status}'"
        )

    from_status = order.status
    order.status = to_status

    update_fields = ["status"]
    timestamp_field = STATUS_TIMESTAMP_FIELD.get(to_status)
    if timestamp_field:
        setattr(order, timestamp_field, timezone.now())
        update_fields.append(timestamp_field)

    order.save(update_fields=update_fields)

    OrderStatusEvent.objects.create(
        order=order,
        from_status=from_status,
        to_status=to_status,
        actor=actor,
        reason=reason,
    )

    # Deferred to on_commit so a later rollback in this transaction can never
    # cause a client to be notified of a status change that didn't happen.
    transaction.on_commit(lambda order=order: realtime.notify_status_changed(order))

    return order
