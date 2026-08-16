import logging

from django.db import transaction
from django.utils import timezone

from apps.payments import stripe_client

from . import realtime
from .models import Order, OrderActor, OrderItem, OrderStatus, OrderStatusEvent, RefundStatus

logger = logging.getLogger(__name__)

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
def place_order(*, student, restaurant_id, drop_point_id, payment_method, items, stripe_payment_reference, service_fee_amount):
    """The only place an Order is created. `student` is the authenticated
    Student (resolved by the view via StudentTokenAuthentication). `items`
    is an iterable of (MenuItem, quantity) pairs — already validated
    (belongs to the restaurant, available) by the caller.

    Runs as a single transaction so the "new order" broadcast (triggered by
    a post_save signal on Order, deferred to on_commit) only fires once both
    the order and its items exist — a client never sees an order with an
    empty item list.
    """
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


def transition_order_status(*, order_id, to_status, actor, reason=""):
    """The only place an Order's status is ever changed.

    The DB transition itself (_apply_transition) is atomic and always
    completes or rolls back as a unit. A refusal's refund attempt
    deliberately happens *after* that transaction has already committed —
    see _attempt_refund — so a Stripe outage can never block or roll back
    the refusal itself; the restaurant's refuse action always succeeds.
    """
    order = _apply_transition(order_id=order_id, to_status=to_status, actor=actor, reason=reason)

    if to_status == OrderStatus.REFUSED and order.refund_status == RefundStatus.PENDING:
        _attempt_refund(order)

    return order


@transaction.atomic
def _apply_transition(*, order_id, to_status, actor, reason):
    """Locks the order row, validates the transition against
    ALLOWED_TRANSITIONS, updates Order.status (+ its denormalized timestamp
    field, + refund_status when refusing), and writes an OrderStatusEvent
    audit record — all atomically.

    Idempotent: if the order is already in `to_status`, this is a no-op that
    returns the order as-is without writing a duplicate event or re-queuing
    a refund attempt. Safe to retry (e.g. a dashboard double-tap on
    [Accept]/[Refuse] or a client resending after a dropped response).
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

    if to_status == OrderStatus.REFUSED:
        # PENDING (not SUCCEEDED) here — the actual Stripe call happens in
        # _attempt_refund, after this transaction commits. NOT_APPLICABLE
        # only if there's genuinely nothing to refund (shouldn't happen for
        # a real order, but place_order doesn't hard-require the reference).
        order.refund_status = RefundStatus.PENDING if order.stripe_payment_reference else RefundStatus.NOT_APPLICABLE
        update_fields.append("refund_status")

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


def _attempt_refund(order):
    """Best-effort, run only after the refusal has already committed (see
    transition_order_status) — a Stripe failure here can never block or
    undo the refusal. Not a silent swallow: logged at ERROR with the order
    and payment reference, and recorded as refund_status=FAILED so it's
    visible/filterable in the Django admin — someone still needs to issue
    the refund manually if this happens. On success, pushes a second
    WebSocket update so the student's tracking screen reflects the refund
    without needing a reload.
    """
    try:
        refund = stripe_client.refund_service_fee(order.stripe_payment_reference)
    except stripe_client.RefundCreationError:
        logger.error(
            "Service fee refund failed for order #%s (PaymentIntent %s)",
            order.order_number, order.stripe_payment_reference, exc_info=True,
        )
        order.refund_status = RefundStatus.FAILED
        order.save(update_fields=["refund_status"])
    else:
        order.refund_status = RefundStatus.SUCCEEDED
        order.stripe_refund_reference = refund.id
        order.save(update_fields=["refund_status", "stripe_refund_reference"])

    realtime.notify_status_changed(order)
