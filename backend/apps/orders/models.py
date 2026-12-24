import uuid
from decimal import Decimal

from django.db import models

from apps.locations.models import DropPoint
from apps.restaurants.models import Bundle, Deal, DeliverySlot, Driver, MenuItem, Restaurant
from apps.students.models import Student


class OrderStatus(models.TextChoices):
    PLACED = "placed", "Placed"
    CONFIRMED = "confirmed", "Confirmed"
    OUT_FOR_DELIVERY = "out_for_delivery", "Out for delivery"
    # Only reachable from OUT_FOR_DELIVERY, via the driver-authenticated
    # mark-delivered endpoint (see services.ALLOWED_TRANSITIONS) — this is
    # the driver flow's un-deferral of the state machine's original stop
    # point (see CLAUDE.md's "Driver flow" section).
    DELIVERED = "delivered", "Delivered"
    REFUSED = "refused", "Refused"
    # Both only reachable from PLACED — once a restaurant has responded
    # (confirmed/refused), neither applies (see services.ALLOWED_TRANSITIONS).
    CANCELLED = "cancelled", "Cancelled"
    EXPIRED = "expired", "Expired"


class PaymentMethod(models.TextChoices):
    CASH = "cash", "Cash"
    CARD = "card", "Card"
    # "Pay now in the app": the full amount (food net + service fee) is
    # charged online as a Stripe Connect destination charge — the food part
    # goes straight to the restaurant's connected account, the service fee
    # is the platform's application fee (see CLAUDE.md's "Online payment
    # (Stripe Connect)" section). The driver collects nothing at the door —
    # unless capture failed (Order.payment_status == capture_failed), in
    # which case the restaurant collects the food at the door instead.
    ONLINE = "online", "Paid in app"


class PaymentStatus(models.TextChoices):
    """Lifecycle of whatever was charged online for this order — the
    service fee alone (cash/card orders) or the full amount (online). One
    model for both, since both are authorize-at-checkout,
    capture-on-acceptance PaymentIntents (capture_method=manual):

        authorized ─(restaurant accepts)─► capture_pending ─► captured
                                                         └──► capture_failed
        authorized ─(refused/cancelled/expired)─► cancel_pending ─► cancelled
                                                              └──► cancel_failed

    The *_pending states are written inside the status transition's own
    transaction; the Stripe call happens only after it commits, then
    resolves them (services._attempt_capture / _attempt_cancel_authorization)
    — same commit-then-side-effect rule as the refund path, so a Stripe
    outage never blocks or undoes an accept/refuse. A *_pending that
    outlives a few seconds means the process died between the two steps:
    filterable in admin, and the payment_intent.* webhooks reconcile it.

    NOT_APPLICABLE: nothing was charged online (a referral credit covered
    the fee of an on-delivery order). CAPTURED is also what legacy orders
    (placed before authorize-then-capture existed, when the fee was
    charged immediately) were backfilled to — they keep using the
    refund path on refusal.

    CAPTURE_REVIEW: Stripe reports the intent succeeded *after* we recorded
    capture_failed (the restaurant was already told to collect at the door)
    — possible double collection. Never auto-flipped to captured: the door
    collection stands (amount_to_collect = food net), and an admin refunds
    the online charge ("Refund captured payment") once confirmed."""

    NOT_APPLICABLE = "not_applicable", "Not applicable"
    AUTHORIZED = "authorized", "Authorized (not yet captured)"
    CAPTURE_PENDING = "capture_pending", "Capture pending"
    CAPTURED = "captured", "Captured"
    CAPTURE_FAILED = "capture_failed", "Capture failed"
    CAPTURE_REVIEW = "capture_review", "Captured after failure — review (possible double collection)"
    CANCEL_PENDING = "cancel_pending", "Authorization release pending"
    CANCELLED = "cancelled", "Authorization released (nothing charged)"
    CANCEL_FAILED = "cancel_failed", "Authorization release failed"


class OrderSource(models.TextChoices):
    """Where the student came from, for attributing orders to the
    restaurant's WhatsApp share link (see CLAUDE.md's "Restaurant share
    link"). Blank = unknown/direct."""

    WHATSAPP = "wa", "WhatsApp share link"


class OrderActor(models.TextChoices):
    STUDENT = "student", "Student"
    RESTAURANT = "restaurant", "Restaurant"
    DRIVER = "driver", "Driver"
    SYSTEM = "system", "System"


class RefundStatus(models.TextChoices):
    NOT_APPLICABLE = "not_applicable", "Not applicable"
    PENDING = "pending", "Pending"
    SUCCEEDED = "succeeded", "Succeeded"
    FAILED = "failed", "Failed"


def generate_order_number():
    """Short human-readable code for the dashboard card ("Order #A1B2C3")."""
    return uuid.uuid4().hex[:6].upper()


class Order(models.Model):
    order_number = models.CharField(max_length=6, unique=True, default=generate_order_number, editable=False)

    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name="orders")
    # Not in CLAUDE.md's field list but required for the dashboard to know
    # which restaurant's queue an order belongs to — flagged for confirmation.
    restaurant = models.ForeignKey(Restaurant, on_delete=models.PROTECT, related_name="orders")

    # Exactly one of drop_point OR the custom_* fields is ever set, never
    # both — same discriminated-choice pattern as OrderItem's menu_item vs
    # bundle (see that model's docstring), enforced at the serializer layer
    # (OrderCreateSerializer.validate), not a DB CheckConstraint, matching
    # that same precedent. drop_point is now nullable to make room for a
    # custom (geocoded, off the fixed college list) drop-off — see
    # CLAUDE.md's "Custom student location" section. custom_lat/custom_lng
    # mirror DropPoint's own precision; custom_address is the human-readable
    # label a student searched for or that reverse-geocoding produced, shown
    # back to them (and, eventually, the restaurant/driver) in place of a
    # college/block name.
    drop_point = models.ForeignKey(DropPoint, on_delete=models.PROTECT, related_name="orders", null=True, blank=True)
    custom_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    custom_lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    custom_address = models.CharField(max_length=255, blank=True, default="")

    # Currently-assigned driver, if any. SET_NULL — losing the Driver record
    # (e.g. a restaurant removing them from their roster) must never corrupt
    # order history; the order simply becomes unassigned again. Assignment
    # itself doesn't change `status` (see services.assign_order_to_driver) —
    # it's a separate "which driver's zone is this sitting in" concern.
    driver = models.ForeignKey(
        Driver, on_delete=models.SET_NULL, null=True, blank=True, related_name="orders",
    )

    # Batched delivery time (see restaurants.models.DeliverySlot). Null
    # scheduled_for = ASAP, the default and the pre-existing behaviour.
    # scheduled_for is the snapshot — the concrete occurrence datetime the
    # student picked, frozen at placement time — so a restaurant editing or
    # deleting the slot afterwards never moves an already-placed order.
    # delivery_slot is reference-only (SET_NULL, same as Order.deal).
    #
    # Interaction with auto-expiry (scheduler.py / ORDER_EXPIRY_MINUTES),
    # decided deliberately: expiry applies UNCHANGED to scheduled orders.
    # Only *delivery* is deferred to the slot — *acceptance* is still
    # required within the normal window after placement, so a student who
    # picks the 19:00 slot at 14:00 knows by ~14:08 whether the restaurant
    # has actually taken it, instead of finding out at 18:59. It also keeps
    # the state machine and the sweep's query completely untouched.
    delivery_slot = models.ForeignKey(
        DeliverySlot, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="orders", help_text="Reference only — scheduled_for is the authoritative snapshot.",
    )
    scheduled_for = models.DateTimeField(
        null=True, blank=True, help_text="Chosen delivery-slot time, snapshotted at order time. Null = ASAP.",
    )

    payment_method = models.CharField(max_length=10, choices=PaymentMethod.choices)
    status = models.CharField(max_length=20, choices=OrderStatus.choices, default=OrderStatus.PLACED)

    service_fee_amount = models.DecimalField(
        max_digits=5, decimal_places=2,
        help_text="Platform service fee in EUR (~0.50-1.00). Food payment itself is cash/card to driver, unaffected.",
    )
    # True when a referral credit paid this order's service fee (consumed in
    # place_order). The credit is given back if the order ends refused/
    # cancelled/expired (services._apply_transition), exactly once.
    referral_credit_used = models.BooleanField(default=False)
    stripe_payment_reference = models.CharField(
        max_length=255, blank=True, null=True, unique=True,
        help_text="Stripe PaymentIntent id (service fee only, or the full amount for 'Paid in app'). Unique so the same payment can't be replayed onto a second order.",
    )

    # What was charged online, frozen at placement (see PaymentStatus for
    # the lifecycle). Snapshots, same principle as every other money field
    # on this model: they record what the verified PaymentIntent actually
    # was, never recomputed later.
    # - online_amount: the PaymentIntent amount — the service fee for a
    #   cash/card order, food net + service fee for a "Paid in app" order.
    #   Null when nothing was charged online.
    # - application_fee_amount: "Paid in app" only — the platform's cut of
    #   the destination charge (== service_fee_amount; 0 when a referral
    #   credit waived the fee). The restaurant receives
    #   online_amount − application_fee_amount == the food net exactly; the
    #   platform pays Stripe's processing fee out of its application fee.
    # - stripe_connected_account_id: the restaurant's acct_… the charge was
    #   destined to, frozen so a later account swap can't confuse a refund.
    payment_status = models.CharField(max_length=20, choices=PaymentStatus.choices, default=PaymentStatus.NOT_APPLICABLE)
    online_amount = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    application_fee_amount = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    stripe_connected_account_id = models.CharField(max_length=255, blank=True, default="")
    payment_captured_at = models.DateTimeField(null=True, blank=True)
    # Last Stripe error for a failed capture/release — for the admin and
    # the logs, never shown to students verbatim.
    payment_failure_reason = models.CharField(max_length=255, blank=True, default="")

    source = models.CharField(
        max_length=20, choices=OrderSource.choices, blank=True, default="",
        help_text="Where the order came from (e.g. the restaurant's WhatsApp share link). Blank = direct/unknown.",
    )

    # Deal auto-applied at order time (see apps/orders/services.place_order),
    # if the restaurant had one active — discounts food price only, entirely
    # separate from service_fee_amount above. `deal` is a reference-only FK
    # (SET_NULL — same pattern as OrderItem.menu_item); `deal_title` and
    # `discount_amount` are the actual snapshot, same audit-trail principle
    # as OrderItem's own name/price snapshotting, so a deal being edited or
    # deleted later can never retroactively change what a past order shows.
    deal = models.ForeignKey(
        Deal, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="orders", help_text="Reference only, for analytics — not authoritative",
    )
    deal_title = models.CharField(max_length=150, blank=True, default="")
    discount_amount = models.DecimalField(
        max_digits=6, decimal_places=2, default=Decimal("0"),
        help_text="Food-price discount actually applied at order time, from deal_title's deal (0 if none was active).",
    )

    # Set on refusal: transition_order_status() flips this to PENDING in the
    # same atomic update as the status change, then attempts the actual
    # Stripe refund immediately after (see services.py) and updates these to
    # their final state. A refund failure never blocks or rolls back the
    # refusal itself — see services.py for why.
    refund_status = models.CharField(max_length=20, choices=RefundStatus.choices, default=RefundStatus.NOT_APPLICABLE)
    stripe_refund_reference = models.CharField(
        max_length=255, blank=True, null=True,
        help_text="Stripe Refund id for the service fee, once one has been successfully issued.",
    )

    # Denormalized copies of the matching OrderStatusEvent.created_at, for
    # cheap reads. OrderStatusEvent remains the source of truth (see below).
    placed_at = models.DateTimeField(auto_now_add=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    out_for_delivery_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    refused_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    expired_at = models.DateTimeField(null=True, blank=True)

    # Denormalized copy of the composed refusal message (restaurant's own
    # reason + the fixed "Please place a new order :)" append — see
    # RefuseOrderView) — same "OrderStatusEvent is the source of truth,
    # Order carries cheap-read copies" pattern as the timestamp fields
    # above. Real bug found live: this was only ever written to
    # OrderStatusEvent.reason (the audit log), never anywhere the student
    # could actually read it — OrderDetailSerializer (the student's own GET
    # /api/orders/<id>/ and its WS status-push counterpart) had no field
    # for it at all, so a refused order's "declined" screen always showed
    # only the generic "The restaurant couldn't take this order" line,
    # never the restaurant's actual reason or the "place a new order"
    # nudge, despite both being composed and stored correctly all along.
    decline_message = models.TextField(blank=True, default="")

    # Prep time & estimated arrival (see CLAUDE.md and apps/orders/eta.py).
    # When the kitchen expects the food to be ready for pickup — snapshotted
    # inside the placed→confirmed transition (now + the prep time chosen at
    # accept, or the slot rule for a scheduled order), later moved only by
    # services.adjust_ready_time ("+10 min" / "Ready now"), each change
    # audit-logged as an OrderReadyTimeEvent. Null until accepted (and for
    # orders confirmed before this field existed).
    ready_at = models.DateTimeField(null=True, blank=True)

    # Missed-order escalation idempotency marker (see
    # services.escalate_unaccepted_orders). Set by a single conditional
    # UPDATE ("... WHERE escalation_sms_sent_at IS NULL") *before* the SMS
    # is attempted, so two concurrent sweeps (e.g. the runserver thread and
    # a cron'd management command overlapping) can never both claim the
    # same order — the database decides the winner, not Python. Deliberately
    # at-most-once: a failed send is logged at ERROR but not retried, since
    # a second SMS for the same order is worse than none (the dashboard's
    # audible alarm is the primary channel; SMS is the backstop), and the
    # order auto-expires at ORDER_EXPIRY_MINUTES regardless. Null = no SMS
    # was ever attempted for this order.
    escalation_sms_sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-placed_at"]

    def __str__(self):
        return f"Order #{self.order_number}"


class OrderItem(models.Model):
    """Snapshot of a menu item (or a bundle — see is_bundle below) at order
    time — name/price/qty are copied in, not live references, so later menu
    edits don't alter historical orders.

    A line is either a plain menu item OR a bundle, never both — a bundle is
    one sellable unit (quantity multiplies the whole bundle, not its
    constituents). `menu_item`/`bundle` are both reference-only FKs
    (SET_NULL, same pattern as each other and as Order.deal) for analytics;
    `is_bundle` + `bundle_items_snapshot` are the actual frozen record, same
    audit-trail principle as `name`/`price` themselves — a bundle edited or
    deleted later must never retroactively change what a past order shows.
    `is_bundle` (not just `bundle_id is not None`) is what a caller checks:
    it stays correct even after SET_NULL clears `bundle_id` on deletion."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    menu_item = models.ForeignKey(
        MenuItem, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="order_items", help_text="Reference only, for analytics — not authoritative",
    )
    bundle = models.ForeignKey(
        Bundle, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="order_items", help_text="Reference only, for analytics — not authoritative. Set only when is_bundle is True.",
    )

    name = models.CharField(max_length=150)
    price = models.DecimalField(max_digits=6, decimal_places=2)
    quantity = models.PositiveIntegerField(default=1)
    notes = models.TextField(null=True, blank=True, help_text="Per-item customization, e.g. \"no onions\"")

    # Group orders (see apps.groups): who in the group added this line.
    # contributor_name is the snapshot the kitchen/driver read ("for Alex:
    # 2x Falafel") — frozen at checkout so a later name change doesn't
    # rewrite the order; contributor is reference-only (SET_NULL). Both are
    # empty/null for an ordinary solo order. Deliberately a name, never a
    # phone number — group members never see each other's numbers, and the
    # restaurant already has the payer's (host's) number on the order.
    contributor = models.ForeignKey(
        Student, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="contributed_order_items", help_text="Reference only — contributor_name is the snapshot.",
    )
    contributor_name = models.CharField(max_length=100, blank=True, default="")

    is_bundle = models.BooleanField(
        default=False,
        help_text="If True, name/price above are the Bundle's own (not a single menu item's) — bundle_items_snapshot holds what's inside.",
    )
    bundle_items_snapshot = models.JSONField(
        default=list, blank=True,
        help_text="Snapshot of the bundle's constituent items ([{'name': ..., 'quantity': ...}]) at order time — only meaningful when is_bundle is True.",
    )

    def __str__(self):
        return f"{self.quantity}x {self.name}"


class OrderStatusEvent(models.Model):
    """Audit log of every status change (actor, timestamp) — the source of
    truth for order history. Order's own timestamp fields are denormalized
    copies of these, kept only for cheap reads."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="status_events")
    from_status = models.CharField(max_length=20, choices=OrderStatus.choices, null=True, blank=True)
    to_status = models.CharField(max_length=20, choices=OrderStatus.choices)
    actor = models.CharField(max_length=20, choices=OrderActor.choices)
    reason = models.TextField(blank=True, help_text="e.g. restaurant's refusal reason")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"Order #{self.order.order_number}: {self.from_status} -> {self.to_status}"


class ReadyTimeEventKind(models.TextChoices):
    ACCEPTED = "accepted", "Accepted with prep time"
    DELAYED = "delayed", "Delayed"
    READY_NOW = "ready_now", "Marked ready now"


class OrderReadyTimeEvent(models.Model):
    """Audit log of every Order.ready_at change — the initial snapshot at
    accept and each restaurant adjustment. Also the rate-limit ledger for
    adjustments and for the student push they may trigger
    (services.adjust_ready_time), so the limits survive restarts and need
    no cache."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="ready_time_events")
    kind = models.CharField(max_length=20, choices=ReadyTimeEventKind.choices)
    actor = models.CharField(max_length=20, choices=OrderActor.choices)
    prep_minutes = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Chosen at accept.")
    delay_minutes = models.PositiveSmallIntegerField(null=True, blank=True, help_text="For a delay.")
    previous_ready_at = models.DateTimeField(null=True, blank=True)
    ready_at = models.DateTimeField()
    student_notified = models.BooleanField(default=False, help_text="Whether this change sent the student a push.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"Order #{self.order.order_number}: {self.kind} -> {self.ready_at:%H:%M}"
