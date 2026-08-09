from django.db import transaction
from django.utils import timezone

from apps.students.models import Student

from . import realtime
from .models import Order, OrderActor, OrderItem, OrderStatus, OrderStatusEvent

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
def place_order(*, student_phone_number, restaurant_id, drop_point_id, payment_method, items, stripe_payment_reference, service_fee_amount):
    """The only place an Order is created. `items` is an iterable of
    (MenuItem, quantity) pairs — already validated (belongs to the
    restaurant, available) by the caller.

    Runs as a single transaction so the "new order" broadcast (triggered by
    a post_save signal on Order, deferred to on_commit) only fires once both
    the order and its items exist — a client never sees an order with an
    empty item list.
    """
    student, _ = Student.objects.get_or_create(phone_number=student_phone_number)

    order = Order.objects.create(
        student=student,
        restaurant_id=restaurant_id,
        drop_point_id=drop_point_id,
        payment_method=payment_method,
        service_fee_amount=service_fee_amount,
        stripe_payment_reference=stripe_payment_reference,
    )

    OrderItem.objects.bulk_create(
        [
            OrderItem(order=order, menu_item=menu_item, name=menu_item.name, price=menu_item.price, quantity=quantity)
            for menu_item, quantity in items
        ]
    )

    OrderStatusEvent.objects.create(order=order, from_status=None, to_status=OrderStatus.PLACED, actor=OrderActor.STUDENT)

    return order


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
