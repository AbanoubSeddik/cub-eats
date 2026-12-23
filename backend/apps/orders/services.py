import logging
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from apps.payments import stripe_client
from apps.restaurants.models import Bundle, Deal, Driver
from apps.students.models import Referral, Student
from apps.students.push import send_push_to_students

from . import realtime, sms_client
from .models import Order, OrderActor, OrderItem, OrderStatus, OrderStatusEvent, RefundStatus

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
    delivery_slot=None, scheduled_for=None,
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

    Runs as a single transaction so the "new order" broadcast (triggered by
    a post_save signal on Order, deferred to on_commit) only fires once both
    the order and its items exist — a client never sees an order with an
    empty item list.
    """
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
    food_subtotal = sum((sellable.price * quantity for sellable, quantity, _notes, _contributor in items), Decimal("0"))
    deal = Deal.objects.filter(restaurant_id=restaurant_id, starts_at__lte=timezone.now(), ends_at__gte=timezone.now()).first()
    discount_amount = deal.compute_discount(food_subtotal) if deal else Decimal("0")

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
    )

    OrderItem.objects.bulk_create([
        _build_order_item(order, sellable, quantity, notes, contributor)
        for sellable, quantity, notes, contributor in items
    ])

    OrderStatusEvent.objects.create(order=order, from_status=None, to_status=OrderStatus.PLACED, actor=OrderActor.STUDENT)

    _maybe_grant_referral_reward(student)

    return order


def _maybe_grant_referral_reward(student):
    """Fires once per referee, on their first order — 'trigger on the
    referee's first *successfully paid* order, not signup alone' per spec.
    Every Order row in this system already represents a successfully
    verified service-fee payment (PlaceOrderView verifies the Stripe
    PaymentIntent, or — for a credit-covered order — the credit itself,
    before creating it), so 'first successfully paid order' is just 'this
    student's first Order row', checked via count() == 1 right after
    creating it (same transaction, sees its own uncommitted write).

    Reward is a free-service-fee credit for *both* sides, per spec — not a
    cash amount, a countable credit (see Student.free_service_fee_credits).
    """
    try:
        referral = Referral.objects.select_for_update().get(referee=student, reward_granted=False)
    except Referral.DoesNotExist:
        return

    if Order.objects.filter(student=student).count() != 1:
        return

    referral.reward_granted = True
    referral.save(update_fields=["reward_granted"])

    Student.objects.filter(pk=referral.referrer_id).update(free_service_fee_credits=F("free_service_fee_credits") + 1)
    Student.objects.filter(pk=student.pk).update(free_service_fee_credits=F("free_service_fee_credits") + 1)


def transition_order_status(*, order_id, to_status, actor, reason=""):
    """The only place an Order's status is ever changed.

    The DB transition itself (_apply_transition) is atomic and always
    completes or rolls back as a unit. A refusal's refund attempt
    deliberately happens *after* that transaction has already committed —
    see _attempt_refund — so a Stripe outage can never block or roll back
    the refusal itself; the restaurant's refuse action always succeeds.
    """
    order = _apply_transition(order_id=order_id, to_status=to_status, actor=actor, reason=reason)

    if to_status in REFUNDABLE_TERMINAL_STATUSES and order.refund_status == RefundStatus.PENDING:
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

    if to_status in REFUNDABLE_TERMINAL_STATUSES:
        # PENDING (not SUCCEEDED) here — the actual Stripe call happens in
        # _attempt_refund, after this transaction commits. NOT_APPLICABLE
        # only if there's genuinely nothing to refund (shouldn't happen for
        # a real order, but place_order doesn't hard-require the reference).
        order.refund_status = RefundStatus.PENDING if order.stripe_payment_reference else RefundStatus.NOT_APPLICABLE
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


def _attempt_refund(order):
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
        try:
            sent = sms_client.send_sms(order.restaurant.alert_phone, _escalation_sms_body(order))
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
    order.driver = driver
    order.save(update_fields=["driver"])
    realtime.notify_assignment_changed(order)
    return order


@transaction.atomic
def unassign_order_from_driver(*, order_id, restaurant):
    """The "drag back out of a driver's zone" case — clears Order.driver
    without touching status. Idempotent: unassigning an already-unassigned
    order is a harmless no-op, no duplicate broadcast."""
    order = Order.objects.select_for_update().get(pk=order_id, restaurant=restaurant)
    if order.driver_id is not None:
        order.driver = None
        order.save(update_fields=["driver"])
        realtime.notify_assignment_changed(order)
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
