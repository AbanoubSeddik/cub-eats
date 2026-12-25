import logging
import uuid

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from apps.core.privacy import clear_driver_position_if_idle
from apps.liveactivities import services as live_activities
from apps.payments import stripe_client
from apps.payments.models import PaymentAttempt, PaymentAttemptOutcome
from apps.restaurants.models import Bundle, Driver
from apps.students.models import Referral, Student
from apps.students.phones import InvalidPhoneNumber, normalize_alert_phone
from apps.students.push import send_push_to_students

from . import eta, realtime, sms_client
from .models import (
    Order, OrderActor, OrderItem, OrderReadyTimeEvent, OrderStatus, OrderStatusEvent, PaymentStatus,
    ReadyTimeEventKind, RefundStatus,
)
from .totals import price_cart

logger = logging.getLogger(__name__)

# placed -> confirmed -> out_for_delivery -> delivered (driver marks it)
# placed -> refused
# placed -> cancelled (student, before the restaurant responds)
# placed -> expired (system, restaurant never responded — see expire_stale_orders)
ALLOWED_TRANSITIONS = {
    OrderStatus.PLACED: {OrderStatus.CONFIRMED, OrderStatus.REFUSED, OrderStatus.CANCELLED, OrderStatus.EXPIRED},
    OrderStatus.CONFIRMED: {OrderStatus.OUT_FOR_DELIVERY},
    OrderStatus.OUT_FOR_DELIVERY: {OrderStatus.DELIVERED},
    OrderStatus.DELIVERED: set(),
    OrderStatus.REFUSED: set(),
    OrderStatus.CANCELLED: set(),
    OrderStatus.EXPIRED: set(),
}

# Which denormalized timestamp field on Order to stamp for a given status.
STATUS_TIMESTAMP_FIELD = {
    OrderStatus.CONFIRMED: "confirmed_at",
    OrderStatus.OUT_FOR_DELIVERY: "out_for_delivery_at",
    OrderStatus.DELIVERED: "delivered_at",
    OrderStatus.REFUSED: "refused_at",
    OrderStatus.CANCELLED: "cancelled_at",
    OrderStatus.EXPIRED: "expired_at",
}

# The service fee has already been charged by the time any of these three
# statuses is reached, and in all three the student didn't get what they
# paid for — refused (restaurant declines), cancelled (student backs out
# pre-confirm), expired (nobody responded in time). All three get the same
# auto-refund treatment.
REFUNDABLE_TERMINAL_STATUSES = {OrderStatus.REFUSED, OrderStatus.CANCELLED, OrderStatus.EXPIRED}


class InvalidTransitionError(Exception):
    pass


def _build_order_item(order, sellable, quantity, notes, contributor=None):
    """Builds one (unsaved) OrderItem for place_order()'s bulk_create —
    branches on whether this line is a Bundle or a plain MenuItem. Both
    snapshot name/price the same way (see OrderItem's docstring); a bundle
    additionally freezes is_bundle=True and a bundle_items_snapshot of its
    constituents (quantity here is how many whole bundles, not
    per-constituent — see place_order's own docstring).

    `contributor` is a (Student, display_name) pair for a group-order line
    (see apps.groups), None for a solo order — snapshotted onto the line."""
    contributor_fields = (
        {"contributor": contributor[0], "contributor_name": contributor[1]} if contributor else {}
    )
    if isinstance(sellable, Bundle):
        snapshot = [{"name": bi.menu_item.name, "quantity": bi.quantity} for bi in sellable.bundle_items.all()]
        return OrderItem(
            order=order, bundle=sellable, name=sellable.name, price=sellable.price, quantity=quantity, notes=notes,
            is_bundle=True, bundle_items_snapshot=snapshot, **contributor_fields,
        )
    return OrderItem(
        order=order, menu_item=sellable, name=sellable.name, price=sellable.price, quantity=quantity, notes=notes,
        **contributor_fields,
    )


class PaymentAttemptUnavailableError(Exception):
    """The PaymentIntent this order was about to use has meanwhile been
    claimed by something else — released by the abandoned-authorization
    sweep, or used by a concurrent request. Raised inside place_order's
    transaction, so the order is rolled back; the student pays again."""


class NoCreditAvailableError(Exception):
    """Raised only on a genuine race — the view already checked
    free_service_fee_credits > 0 before calling place_order(), this is a
    second, transaction-locked check guarding the (rare, pilot-scale)
    window between that check and this one, e.g. two concurrent orders
    from the same student's two devices both spending the same one
    credit."""


@transaction.atomic
def place_order(
    *, student, restaurant_id, drop_point_id, custom_lat, custom_lng, custom_address,
    payment_method, items, stripe_payment_reference, service_fee_amount, consume_credit=False,
    delivery_slot=None, scheduled_for=None, payment_status=None, online_amount=None,
    application_fee_amount=None, stripe_connected_account_id="", pricing=None, source="",
):
    """The only place an Order is created. `student` is the authenticated
    Student (resolved by the view via StudentTokenAuthentication). `items`
    is an iterable of (sellable, quantity, notes) triples — already validated
    (belongs to the restaurant, available) by the caller. `sellable` is
    either a MenuItem or a Bundle (duck-typed below via a plain
    `isinstance` check — a bundle is one sellable unit, quantity multiplies
    the whole bundle, never its constituents; see models.OrderItem's
    docstring). `notes` is a free-text per-item customization (e.g. "no
    onions"), None if not given — bundles don't currently support per-item
    notes (out of this feature's scope), but the field is threaded through
    harmlessly either way. A line may carry an optional 4th element,
    `contributor` — a (Student, display_name) pair, only for group orders
    (apps.groups.services.checkout_group), snapshotted onto the OrderItem.

    `delivery_slot`/`scheduled_for`: both None for ASAP (the default), or
    the DeliverySlot and its concrete occurrence datetime, already
    re-validated (belongs to the restaurant, active, not past cutoff) by
    the caller via restaurants.slots.resolve_slot_occurrence — this just
    snapshots scheduled_for onto the order.

    `drop_point_id` XOR (`custom_lat`/`custom_lng`) — already validated
    mutually-exclusive, and a custom location already geofence-checked, by
    OrderCreateSerializer; this function just persists whichever was given.

    `consume_credit`: the caller (PlaceOrderView) has already decided the
    service fee is being waived by a referral credit instead of charged via
    Stripe — this re-checks and decrements under a row lock (see
    NoCreditAvailableError) rather than trusting that earlier check, same
    "never trust the client, always re-verify server-side" posture as the
    existing Stripe payment verification.

    Online payment snapshot (see Order.payment_status and CLAUDE.md's
    "Online payment (Stripe Connect)"): `payment_status`, `online_amount`,
    `application_fee_amount`, `stripe_connected_account_id` come from the
    caller's already-verified payment (orders.views.resolve_payment). If
    payment_status isn't given it defaults to AUTHORIZED when a
    PaymentIntent reference is present (every intent the server creates is
    manual-capture now) and NOT_APPLICABLE otherwise. The PaymentAttempt
    for the reference (if one exists) is claimed in this same transaction —
    conditionally, so an intent the abandoned-authorization sweep has just
    released (or a concurrent request has used) can't also become an order.

    `pricing`: the caller's CartPricing (totals.price_cart) when it already
    computed one to verify a "Pay now" amount — reused here so the order
    snapshots exactly the numbers that were charged; recomputed otherwise.

    Runs as a single transaction so the "new order" broadcast (triggered by
    a post_save signal on Order, deferred to on_commit) only fires once both
    the order and its items exist — a client never sees an order with an
    empty item list.
    """
    if stripe_payment_reference:
        claimed = PaymentAttempt.objects.filter(
            payment_intent_id=stripe_payment_reference, outcome=PaymentAttemptOutcome.OPEN,
        ).update(outcome=PaymentAttemptOutcome.USED, resolved_at=timezone.now())
        if not claimed and PaymentAttempt.objects.filter(payment_intent_id=stripe_payment_reference).exists():
            raise PaymentAttemptUnavailableError("This payment is no longer available.")
    if payment_status is None:
        payment_status = PaymentStatus.AUTHORIZED if stripe_payment_reference else PaymentStatus.NOT_APPLICABLE
    if online_amount is None and stripe_payment_reference:
        online_amount = service_fee_amount

    if consume_credit:
        locked_student = Student.objects.select_for_update().get(pk=student.pk)
        if locked_student.free_service_fee_credits <= 0:
            raise NoCreditAvailableError("No service-fee credit available.")
        locked_student.free_service_fee_credits -= 1
        locked_student.save(update_fields=["free_service_fee_credits"])

    # Auto-applied deal, if the restaurant currently has one active — food
    # price only, entirely separate from service_fee_amount above (which
    # the referral-credit logic already handled). Computed from `items`
    # directly (not from the OrderItem rows created below) since those
    # don't exist yet; materialized to a list first since it's iterated
    # twice (here, then again for OrderItem.objects.bulk_create below) and
    # callers may pass a one-shot generator. A bundle's own fixed price
    # counts toward the same food subtotal as any menu item — Deal doesn't
    # distinguish the two, it just discounts whatever the order's food
    # total comes to.
    items = [tuple(entry) if len(entry) == 4 else (*entry, None) for entry in items]
    pricing = pricing or price_cart(restaurant_id, items)
    deal, discount_amount = pricing.deal, pricing.discount

    order = Order.objects.create(
        student=student,
        restaurant_id=restaurant_id,
        drop_point_id=drop_point_id,
        custom_lat=custom_lat,
        custom_lng=custom_lng,
        custom_address=custom_address or "",
        payment_method=payment_method,
        service_fee_amount=service_fee_amount,
        stripe_payment_reference=stripe_payment_reference,
        deal=deal,
        deal_title=deal.title if deal else "",
        discount_amount=discount_amount,
        delivery_slot=delivery_slot,
        scheduled_for=scheduled_for,
        payment_status=payment_status,
        online_amount=online_amount,
        application_fee_amount=application_fee_amount,
        stripe_connected_account_id=stripe_connected_account_id or "",
        source=source or "",
        referral_credit_used=bool(consume_credit),
    )

    OrderItem.objects.bulk_create([
        _build_order_item(order, sellable, quantity, notes, contributor)
        for sellable, quantity, notes, contributor in items
    ])

    OrderStatusEvent.objects.create(order=order, from_status=None, to_status=OrderStatus.PLACED, actor=OrderActor.STUDENT)

    # The referral reward is NOT granted here any more (security hardening
    # M3): a placed order can still be cancelled/refused/expired with its
    # fee released, so "place + cancel" farmed credits. It is granted when
    # the referee's first order is delivered (_apply_transition).

    return order


def _maybe_grant_referral_reward(student):
    """Fires once per referee, when their first order reaches `delivered`
    — the first order that was actually fulfilled and paid for (a placed
    order can still end refused/cancelled/expired with its payment released
    and its credit restored, so placement alone was farmable). Called from
    _apply_transition inside the delivered transition's transaction; the
    Referral row lock + reward_granted flag make it exactly-once even for
    two concurrent deliveries of the same referee.

    Reward is a free-service-fee credit for *both* sides, per spec — not a
    cash amount, a countable credit (see Student.free_service_fee_credits).
    """
    try:
        referral = Referral.objects.select_for_update().get(referee=student, reward_granted=False)
    except Referral.DoesNotExist:
        return

    referral.reward_granted = True
    referral.save(update_fields=["reward_granted"])

    Student.objects.filter(pk=referral.referrer_id).update(free_service_fee_credits=F("free_service_fee_credits") + 1)
    Student.objects.filter(pk=student.pk).update(free_service_fee_credits=F("free_service_fee_credits") + 1)


def transition_order_status(*, order_id, to_status, actor, reason="", prep_minutes=None):
    """The only place an Order's status is ever changed.

    The DB transition itself (_apply_transition) is atomic and always
    completes or rolls back as a unit. Every Stripe side-effect of a
    transition deliberately happens *after* that transaction has already
    committed, so a Stripe outage can never block or roll back the
    transition itself — the restaurant's accept/refuse always succeeds:

    - accept (placed → confirmed) with an authorized payment → capture it
      (_attempt_capture). A failed capture leaves the order confirmed and
      flags it capture_failed (see that function for why);
    - refused/cancelled/expired with an authorized payment → release the
      authorization (_attempt_cancel_authorization): nothing was ever
      charged, so there is nothing to refund and no Stripe fee is lost;
    - refused/cancelled/expired with an already-captured fee (legacy
      orders from before authorize-then-capture) → refund (_attempt_refund).

    Like the refund path, a repeated call that finds the order already in
    `to_status` with a payment step still *_pending re-attempts it — the
    capture is idempotency-keyed and a release of a released intent counts
    as success, so a double-tapped Accept can't double-charge.

    `prep_minutes` (accept only, already validated 5–120 by the caller;
    None = the restaurant's default_prep_minutes): snapshotted as
    Order.ready_at inside the same transition (see eta.compute_ready_at).
    """
    order = _apply_transition(
        order_id=order_id, to_status=to_status, actor=actor, reason=reason, prep_minutes=prep_minutes,
    )

    if to_status == OrderStatus.CONFIRMED and order.payment_status == PaymentStatus.CAPTURE_PENDING:
        _attempt_capture(order)
    elif to_status in REFUNDABLE_TERMINAL_STATUSES:
        if order.payment_status == PaymentStatus.CANCEL_PENDING:
            _attempt_cancel_authorization(order)
        elif order.refund_status == RefundStatus.PENDING:
            _attempt_refund(order)

    return order


@transaction.atomic
def _apply_transition(*, order_id, to_status, actor, reason, prep_minutes=None):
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
        # Idempotent re-accept: the first accept's ready_at (and prep time)
        # stands — a double-tap with a different button changes nothing.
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

    ready_event = None
    if to_status == OrderStatus.CONFIRMED:
        # Prep time & estimated arrival: the ready-time snapshot is part of
        # the acceptance itself, so it commits (or rolls back) with it.
        chosen_prep = prep_minutes if prep_minutes is not None else order.restaurant.default_prep_minutes
        order.ready_at = eta.compute_ready_at(order, chosen_prep, now=getattr(order, timestamp_field))
        update_fields.append("ready_at")
        ready_event = OrderReadyTimeEvent(
            order=order, kind=ReadyTimeEventKind.ACCEPTED, actor=actor, prep_minutes=chosen_prep, ready_at=order.ready_at,
        )

    if to_status == OrderStatus.CONFIRMED and order.payment_status == PaymentStatus.AUTHORIZED:
        # The restaurant has committed to the order → take the money. Only
        # marked here; the capture itself runs after commit
        # (transition_order_status → _attempt_capture).
        order.payment_status = PaymentStatus.CAPTURE_PENDING
        update_fields.append("payment_status")

    if to_status in REFUNDABLE_TERMINAL_STATUSES:
        if order.payment_status == PaymentStatus.AUTHORIZED:
            # Never captured → release the hold instead of refunding.
            order.payment_status = PaymentStatus.CANCEL_PENDING
            order.refund_status = RefundStatus.NOT_APPLICABLE
            update_fields += ["payment_status", "refund_status"]
        else:
            # PENDING (not SUCCEEDED) here — the actual Stripe call happens
            # in _attempt_refund, after this transaction commits. Only a
            # captured payment (legacy fee-only orders, charged at
            # placement) has anything to refund.
            captured = order.payment_status == PaymentStatus.CAPTURED and order.stripe_payment_reference
            order.refund_status = RefundStatus.PENDING if captured else RefundStatus.NOT_APPLICABLE
            update_fields.append("refund_status")

    if reason:
        # Denormalized copy for the student to actually read (see
        # Order.decline_message's docstring for the bug this fixes) —
        # reason is only ever non-empty for a refusal today (see
        # RefuseOrderView), but this stays generic rather than gated on
        # to_status == REFUSED specifically, same as the field itself.
        order.decline_message = reason
        update_fields.append("decline_message")

    order.save(update_fields=update_fields)
    if ready_event is not None:
        ready_event.save()

    if to_status == OrderStatus.DELIVERED:
        _maybe_grant_referral_reward(order.student)
    if to_status in REFUNDABLE_TERMINAL_STATUSES and order.referral_credit_used:
        # The credit paid a fee that is now released/refunded — give it
        # back. A terminal status is reached at most once (this function is
        # the only writer and is row-locked + idempotent), so exactly once.
        Student.objects.filter(pk=order.student_id).update(free_service_fee_credits=F("free_service_fee_credits") + 1)
    if from_status == OrderStatus.OUT_FOR_DELIVERY:
        # Privacy: drop the driver's last GPS fix once their round is over
        # (see apps/core/privacy.py).
        clear_driver_position_if_idle(order.driver_id)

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
    live_activities.schedule_order_update(order)  # iOS Live Activity push (after commit, best-effort)

    if to_status == OrderStatus.OUT_FOR_DELIVERY:
        # Real server-sent push, not the WS-driven local showNotification()
        # this used to rely on exclusively — that only fires while the app
        # is open somewhere (even backgrounded); this reaches a student who
        # has fully closed it. Best-effort and deferred to on_commit for the
        # same reason as the WS notify above: a rollback must never result
        # in a push about a transition that didn't actually happen. A push
        # failure (dead subscription, network blip) is swallowed inside
        # send_push_to_students itself and must never affect the transition
        # that already succeeded.
        # order_status_notifications=True filters this to nothing if the
        # student turned this category off in Settings — send_push_to_students
        # itself is category-agnostic, so each caller is responsible for
        # applying its own preference filter before calling it.
        transaction.on_commit(
            lambda order=order: send_push_to_students(
                Student.objects.filter(pk=order.student_id, order_status_notifications=True),
                "Out for delivery",
                f"Order #{order.order_number} is on its way — head to your drop-off point.",
            )
        )

    return order


def _attempt_refund(order, idempotency_key=None):
    """Best-effort, run only after the terminal transition (refused/
    cancelled/expired) has already committed (see transition_order_status)
    — a Stripe failure here can never block or undo that transition. Not a
    silent swallow: logged at ERROR with the order and payment reference,
    and recorded as refund_status=FAILED so it's visible/filterable in the
    Django admin — someone still needs to issue the refund manually if this
    happens. On success, pushes a second WebSocket update so the student's
    tracking screen reflects the refund without needing a reload.
    """
    try:
        # A captured destination charge is refunded with its transfer
        # reversed and application fee refunded (see refund_payment).
        refund = stripe_client.refund_payment(
            order.stripe_payment_reference, connected=bool(order.stripe_connected_account_id),
            idempotency_key=idempotency_key,
        )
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


def _set_payment_outcome(order, *, expected, **fields):
    """Conditionally moves order.payment_status from one of `expected` to
    fields["payment_status"] — a no-op if something else (a concurrent
    attempt, a webhook) already resolved it, so a late failure can never
    overwrite a recorded success. Refreshes `order` either way."""
    updated = Order.objects.filter(pk=order.pk, payment_status__in=expected).update(**fields)
    order.refresh_from_db()
    return bool(updated)


def _failure_reason(exc):
    """Admin-only (never serialized to clients)."""
    return (getattr(exc, "provider_message", "") or str(exc))[:255]


def _attempt_capture(order, idempotency_key=None):
    """Captures the authorized payment of an order the restaurant has just
    accepted. Runs only after the confirmed transition has committed.

    Capture failure (authorization expired or was declined, Stripe
    outage…), decided behaviour: the order STAYS confirmed — the
    restaurant has accepted and is cooking, and un-accepting would leave a
    student who believes they paid without food — but it is flagged
    payment_status=capture_failed, logged at ERROR, filterable in admin
    (with a "Retry capture" action), and surfaced prominently on the
    dashboard card and the driver app: the restaurant collects the food
    money at the door, exactly like a cash/card order. The platform's
    service fee for that order is lost (only the food is collected). For a
    fee-only intent (cash/card order) a failed capture means just the
    platform fee is lost; nothing changes for the restaurant.
    """
    try:
        stripe_client.capture_payment_intent(order.stripe_payment_reference, idempotency_key=idempotency_key)
    except stripe_client.PaymentCaptureError as exc:
        logger.error(
            "Payment capture failed for order #%s (PaymentIntent %s, method %s)",
            order.order_number, order.stripe_payment_reference, order.payment_method, exc_info=True,
        )
        _set_payment_outcome(
            order, expected=[PaymentStatus.CAPTURE_PENDING],
            payment_status=PaymentStatus.CAPTURE_FAILED, payment_failure_reason=_failure_reason(exc),
        )
    else:
        _set_payment_outcome(
            order, expected=[PaymentStatus.CAPTURE_PENDING, PaymentStatus.CAPTURE_FAILED],
            payment_status=PaymentStatus.CAPTURED, payment_captured_at=timezone.now(), payment_failure_reason="",
        )

    realtime.notify_status_changed(order)


def _attempt_cancel_authorization(order):
    """Releases the authorization of an order that was refused, cancelled
    or expired before capture. Runs only after that transition committed.
    A failure is logged at ERROR and recorded as cancel_failed (admin
    filter): the hold then simply lapses at Stripe after its authorization
    window, nothing is ever captured — but releasing it promptly matters
    to a student watching their banking app."""
    try:
        stripe_client.cancel_payment_intent(order.stripe_payment_reference)
    except stripe_client.PaymentCancelError as exc:
        logger.error(
            "Releasing the payment authorization failed for order #%s (PaymentIntent %s)",
            order.order_number, order.stripe_payment_reference, exc_info=True,
        )
        _set_payment_outcome(
            order, expected=[PaymentStatus.CANCEL_PENDING],
            payment_status=PaymentStatus.CANCEL_FAILED, payment_failure_reason=_failure_reason(exc),
        )
    else:
        _set_payment_outcome(
            order, expected=[PaymentStatus.CANCEL_PENDING, PaymentStatus.CANCEL_FAILED],
            payment_status=PaymentStatus.CANCELLED, payment_failure_reason="",
        )

    realtime.notify_status_changed(order)


class PaymentActionError(Exception):
    pass


def retry_capture(order):
    """Admin action: re-try a failed (or stuck pending) capture, only while
    the order is still confirmed — once it's out for delivery the driver
    may already be collecting at the door, and a late capture would charge
    the student twice."""
    if order.status != OrderStatus.CONFIRMED:
        raise PaymentActionError("Only possible while the order is confirmed (not yet out for delivery).")
    if not _set_payment_outcome(
        order, expected=[PaymentStatus.CAPTURE_FAILED, PaymentStatus.CAPTURE_PENDING],
        payment_status=PaymentStatus.CAPTURE_PENDING,
    ):
        raise PaymentActionError("Nothing to capture.")
    # A fresh idempotency key: Stripe replays a key's first result (incl.
    # the failure being retried) for 24 h. Capturing twice is impossible
    # at Stripe regardless.
    _attempt_capture(order, idempotency_key=f"capture-{order.stripe_payment_reference}-retry-{uuid.uuid4()}")
    return order


def refund_captured_payment(order):
    """Admin action: full refund of a captured payment (e.g. a delivered
    order that went wrong). For a "Paid in app" order the transfer to the
    restaurant is reversed and the platform's application fee refunded
    (stripe_client.refund_payment). Same commit-then-call shape as the
    automatic refund: refund_status is claimed PENDING first."""
    if order.payment_status not in (PaymentStatus.CAPTURED, PaymentStatus.CAPTURE_REVIEW) or not order.stripe_payment_reference:
        raise PaymentActionError("Only a captured payment can be refunded.")
    claimed = Order.objects.filter(pk=order.pk).exclude(
        refund_status__in=[RefundStatus.PENDING, RefundStatus.SUCCEEDED],
    ).update(refund_status=RefundStatus.PENDING)
    if not claimed:
        raise PaymentActionError("A refund is already pending or done.")
    order.refresh_from_db()
    # Fresh key per admin attempt (a failed refund's result would otherwise
    # be replayed); a second *full* refund is rejected by Stripe anyway.
    _attempt_refund(order, idempotency_key=f"refund-{order.stripe_payment_reference}-admin-{uuid.uuid4()}")
    return order


def expire_stale_orders():
    """Finds every order still `placed` past ORDER_EXPIRY_MINUTES and
    transitions each to `expired` (auto-refunding, same as refuse/cancel).
    Called both by the background sweep thread (scheduler.py) and by the
    standalone `expire_stale_orders` management command — same function
    either way, just a different trigger.

    Each order is transitioned independently: if one raises
    InvalidTransitionError (a genuine race — e.g. the restaurant accepted
    it in the instant between this query and that order's own row lock),
    that's logged and skipped rather than aborting the whole sweep, so one
    contested order can never stall every other order's timeout.

    Returns the number of orders actually expired, for the management
    command's summary output.
    """
    cutoff = timezone.now() - timezone.timedelta(minutes=settings.ORDER_EXPIRY_MINUTES)
    stale_order_ids = list(
        Order.objects.filter(status=OrderStatus.PLACED, placed_at__lt=cutoff).values_list("id", flat=True)
    )

    expired_count = 0
    for order_id in stale_order_ids:
        try:
            transition_order_status(order_id=order_id, to_status=OrderStatus.EXPIRED, actor=OrderActor.SYSTEM)
        except InvalidTransitionError:
            logger.info("Skipped expiring order #%s — status changed before the sweep reached it", order_id)
        else:
            expired_count += 1

    return expired_count


def _escalation_sms_body(order):
    waited_minutes = max(1, round(settings.ESCALATION_SMS_SECONDS / 60))
    return (
        f"CUB Eats: order #{order.order_number} has been waiting {waited_minutes} min "
        f"— open your dashboard"
    )


def escalate_unaccepted_orders():
    """Missed-order escalation, SMS half (the audible dashboard alarm is
    the other half, entirely client-side — see the restaurant dashboard's
    EscalationContext). Every order still `placed` for at least
    ESCALATION_SMS_SECONDS whose restaurant has an alert_phone gets exactly
    ONE SMS to that phone. Called by the same background sweep thread as
    expire_stale_orders (scheduler.run_sweeps_once) and by the standalone
    `escalate_unaccepted_orders` management command.

    Race-safety / idempotency: each order is *claimed* with a conditional
    UPDATE (status still placed AND escalation_sms_sent_at still NULL)
    before any SMS is attempted. Only the caller whose UPDATE actually
    changed a row sends — so two overlapping sweeps, or an accept landing
    between the candidate query and the claim, can never produce a second
    SMS or an SMS for an already-accepted order. The claim commits on its
    own (autocommit, no surrounding transaction) before the network call —
    same commit-then-side-effect rule as the Stripe refund path: a slow or
    failing Twilio never holds a row lock or rolls anything back.

    At-most-once, deliberately: a send failure is logged at ERROR and the
    claim is NOT undone (see Order.escalation_sms_sent_at). One failing
    order never aborts the rest of the batch.

    Returns the number of SMS actually handed to Twilio (0 in local dev
    with placeholder creds, where sms_client logs instead of sending).
    """
    cutoff = timezone.now() - timezone.timedelta(seconds=settings.ESCALATION_SMS_SECONDS)
    candidates = list(
        Order.objects.filter(
            status=OrderStatus.PLACED,
            placed_at__lte=cutoff,
            escalation_sms_sent_at__isnull=True,
        )
        .exclude(restaurant__alert_phone="")
        .select_related("restaurant")
    )

    sent_count = 0
    for order in candidates:
        claimed = Order.objects.filter(
            pk=order.pk, status=OrderStatus.PLACED, escalation_sms_sent_at__isnull=True,
        ).update(escalation_sms_sent_at=timezone.now())
        if not claimed:
            logger.info("Skipped escalation SMS for order #%s — accepted/refused or already escalated", order.order_number)
            continue
        # Re-check the number at send time, not only when it was saved: it
        # may have been entered through a path that skipped validation
        # (Django admin, a data fix) or the country allowlist may have been
        # narrowed since. A premium-rate / foreign number must never be
        # SMS'd (toll fraud) — skip it and say so in the log.
        try:
            to_number = normalize_alert_phone(order.restaurant.alert_phone)
        except InvalidPhoneNumber:
            logger.warning(
                "Escalation SMS skipped for order #%s: restaurant %s alert phone is not an allowed number",
                order.order_number, order.restaurant_id,
            )
            continue
        try:
            sent = sms_client.send_sms(to_number, _escalation_sms_body(order))
        except Exception:
            # Broad on purpose (SmsError, but also e.g. a requests
            # ConnectionError the Twilio SDK doesn't wrap): this runs on a
            # supervisor-less background thread, and one bad send must not
            # stop the remaining orders' escalations or the expiry sweep.
            logger.exception(
                "Escalation SMS failed for order #%s (restaurant %s) — not retried",
                order.order_number, order.restaurant_id,
            )
            continue
        if sent:
            sent_count += 1
            logger.info("Escalation SMS sent for order #%s", order.order_number)

    return sent_count


@transaction.atomic
def assign_order_to_driver(*, order_id, driver_id, restaurant):
    """The only place Order.driver is ever set. Scoped to `restaurant` (the
    caller has already authenticated as this restaurant, via
    DashboardTokenAuthentication) so cross-restaurant assignment is
    impossible.

    Assignment is deliberately NOT a status change — the order stays
    `confirmed`, just "sitting in that driver's zone" per the driver-flow
    spec; batch_dispatch below is what actually moves it to
    out_for_delivery. Raises Order.DoesNotExist / Driver.DoesNotExist (the
    view maps both to 404) and InvalidTransitionError if the order isn't
    confirmed yet — assigning a still-`placed` order, before the kitchen
    has even accepted it, doesn't make sense.
    """
    order = Order.objects.select_for_update().get(pk=order_id, restaurant=restaurant)
    if order.status != OrderStatus.CONFIRMED:
        raise InvalidTransitionError(f"Order #{order.order_number} must be confirmed before it can be assigned to a driver.")

    driver = Driver.objects.get(pk=driver_id, restaurant=restaurant, is_active=True)
    previous_driver_id = order.driver_id
    order.driver = driver
    order.save(update_fields=["driver"])
    realtime.notify_assignment_changed(order)
    # Driver app "upcoming pickups" (ready time per order) — both the new
    # and a replaced driver refetch.
    for affected in {previous_driver_id, driver.id} - {None}:
        transaction.on_commit(lambda affected=affected: realtime.notify_driver_upcoming_changed(affected))
    return order


@transaction.atomic
def unassign_order_from_driver(*, order_id, restaurant):
    """The "drag back out of a driver's zone" case — clears Order.driver
    without touching status. Idempotent: unassigning an already-unassigned
    order is a harmless no-op, no duplicate broadcast."""
    order = Order.objects.select_for_update().get(pk=order_id, restaurant=restaurant)
    if order.driver_id is not None:
        previous_driver_id = order.driver_id
        order.driver = None
        order.save(update_fields=["driver"])
        clear_driver_position_if_idle(previous_driver_id)  # privacy, see apps/core/privacy.py
        realtime.notify_assignment_changed(order)
        transaction.on_commit(lambda: realtime.notify_driver_upcoming_changed(previous_driver_id))
    return order


@transaction.atomic
def batch_dispatch(*, driver_id, restaurant):
    """Transitions every one of `driver`'s currently-assigned `confirmed`
    orders to `out_for_delivery` in one atomic operation. Each order still
    gets its own OrderStatusEvent — transition_order_status is called once
    per order, same idempotent/audit-logged pattern as every other
    transition — but the whole batch is wrapped in one transaction, so
    nothing dispatches unless the whole batch can. The realtime/push
    on_commit callbacks queued inside each transition_order_status call
    only fire once this outer transaction actually commits, so a mid-batch
    failure can never leave some orders broadcast as dispatched while
    others silently weren't.
    """
    driver = Driver.objects.get(pk=driver_id, restaurant=restaurant)
    order_ids = list(Order.objects.filter(driver=driver, status=OrderStatus.CONFIRMED).values_list("id", flat=True))
    return [
        transition_order_status(order_id=order_id, to_status=OrderStatus.OUT_FOR_DELIVERY, actor=OrderActor.RESTAURANT)
        for order_id in order_ids
    ]


def update_driver_location(*, driver, lat, lng):
    """The only place Driver.last_lat/last_lng/last_location_at are ever
    set. Only stores (and broadcasts) the position if the driver actually
    has at least one currently out_for_delivery order — both to respect
    driver privacy while off-duty and to avoid pointless broadcast traffic
    for a driver nobody is tracking. Returns whether the position was
    actually stored, so the (lightweight, high-frequency) view can report
    that back without needing to duplicate this check itself.

    No row lock / transaction — this is a frequent (every few seconds),
    last-write-wins overwrite of an absolute value, not a read-modify-write
    that could race destructively; the same lightweight-on-purpose posture
    as the endpoint calling this (see DriverLocationView).

    select_related("drop_point") here (not a second query per order) so
    the restaurant dashboard's route-line map (Stage 4's ETA/route-line
    follow-up) gets each active order's drop-off coordinates in the same
    broadcast, without realtime.py needing to query anything itself — that
    module's own convention is "given already-known state, broadcast it,"
    never look anything up on its own.
    """
    active_orders = list(
        Order.objects.filter(driver=driver, status=OrderStatus.OUT_FOR_DELIVERY).select_related("drop_point")
    )
    if not active_orders:
        return False

    driver.last_lat = lat
    driver.last_lng = lng
    driver.last_location_at = timezone.now()
    driver.save(update_fields=["last_lat", "last_lng", "last_location_at"])

    order_ids = [order.id for order in active_orders]
    # Falls back to the custom lat/lng when an active order has no
    # drop_point (a custom, off-the-fixed-list location — see CLAUDE.md's
    # "Custom student location" section) so the route-line map still gets a
    # real coordinate either way.
    drop_points = [
        {"lat": str(order.drop_point.lat), "lng": str(order.drop_point.lng)}
        if order.drop_point_id
        else {"lat": str(order.custom_lat), "lng": str(order.custom_lng)}
        for order in active_orders
    ]
    realtime.notify_driver_location(driver, order_ids, drop_points)
    return True


# --- Prep time & estimated arrival: restaurant adjustments -----------------

class ReadyTimeAdjustmentError(Exception):
    """Maps to an HTTP status in the view (`status_code`)."""

    def __init__(self, message, status_code=400):
        super().__init__(message)
        self.status_code = status_code


def adjust_ready_time(*, order_id, restaurant, action, delay_minutes=10, actor=OrderActor.RESTAURANT):
    """The only place Order.ready_at changes after acceptance.

    `action` = "delay" (ready_at += delay_minutes, from max(ready_at, now)
    so delaying an already-overdue order means "delay_minutes from now") or
    "ready_now" (ready_at = now; a no-op if it's already due — nothing is
    logged or sent). Scoped to `restaurant` (Order.DoesNotExist → 404);
    only while `confirmed` (400 — before accept there is no ready time,
    after dispatch the live driver ETA owns the estimate).

    Rate limits, counted from OrderReadyTimeEvent under the order row lock
    (so two staff tabs can't race past them):
    - at most READY_TIME_MAX_ADJUSTMENTS_PER_ORDER adjustments per order
      (429), and a delay may not push ready_at past now + PREP_MINUTES_MAX;
    - the student push ("new ready time") goes out at most once per
      READY_TIME_PUSH_MIN_INTERVAL_SECONDS per order and only if the
      student kept "Order updates" on; the WS update always goes out.

    Commit-then-side-effect: the WS/push fan-out is deferred to on_commit.
    Returns the updated order."""
    from apps.restaurants.models import PREP_MINUTES_MAX

    with transaction.atomic():
        order = (
            Order.objects.select_for_update(of=("self",))
            .select_related("restaurant", "drop_point", "driver")
            .get(pk=order_id, restaurant=restaurant)
        )
        if order.status != OrderStatus.CONFIRMED or order.ready_at is None:
            raise ReadyTimeAdjustmentError("The ready time can only be changed while the order is accepted and not yet out for delivery.")

        adjustments = order.ready_time_events.exclude(kind=ReadyTimeEventKind.ACCEPTED)
        if adjustments.count() >= settings.READY_TIME_MAX_ADJUSTMENTS_PER_ORDER:
            raise ReadyTimeAdjustmentError("This order's ready time has been changed too often.", status_code=429)

        now = timezone.now()
        previous = order.ready_at
        if action == "ready_now":
            if previous <= now:
                return order
            new_ready_at, kind = now, ReadyTimeEventKind.READY_NOW
        elif action == "delay":
            new_ready_at = max(previous, now) + timezone.timedelta(minutes=delay_minutes)
            if new_ready_at > now + timezone.timedelta(minutes=PREP_MINUTES_MAX):
                raise ReadyTimeAdjustmentError(f"Ready time can't be more than {PREP_MINUTES_MAX} minutes from now.")
            kind = ReadyTimeEventKind.DELAYED
        else:
            raise ReadyTimeAdjustmentError("Unknown action.")

        last_push = (
            order.ready_time_events.filter(student_notified=True).order_by("-created_at").values_list("created_at", flat=True).first()
        )
        push_allowed = last_push is None or (now - last_push).total_seconds() >= settings.READY_TIME_PUSH_MIN_INTERVAL_SECONDS
        notify_student = push_allowed and Student.objects.filter(pk=order.student_id, order_status_notifications=True).exists()

        order.ready_at = new_ready_at
        order.save(update_fields=["ready_at"])
        OrderReadyTimeEvent.objects.create(
            order=order, kind=kind, actor=actor, previous_ready_at=previous, ready_at=new_ready_at,
            delay_minutes=delay_minutes if kind == ReadyTimeEventKind.DELAYED else None,
            student_notified=notify_student,
        )

        transaction.on_commit(lambda order=order: realtime.notify_eta_changed(order))
        live_activities.schedule_order_update(order, reason="eta")  # iOS Live Activity push
        if notify_student:
            transaction.on_commit(lambda order=order: _push_ready_time(order))
    return order


def _push_ready_time(order):
    """Best-effort (send_push_to_students swallows per-subscription
    failures). Times in Europe/Berlin, like every other campus time."""
    local = timezone.localtime
    estimate = eta.estimated_delivery_at(order)
    body = f"Order #{order.order_number} is now ready around {local(order.ready_at):%H:%M}"
    if estimate:
        body += f" · arriving ~{local(estimate):%H:%M}"
    send_push_to_students(
        Student.objects.filter(pk=order.student_id, order_status_notifications=True), "New ready time", body + ".",
    )
