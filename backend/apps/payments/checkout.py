"""Checkout-side payment rules, shared by solo order placement
(orders.views.PlaceOrderView) and group checkout
(groups.views.GroupCheckoutView), so the two can never drift.

Flow (see CLAUDE.md's "Online payment (Stripe Connect)"):

1. start_payment() — the server prices the charge, creates a manual-capture
   PaymentIntent and records it as a PaymentAttempt. The client confirms it
   with Stripe.js: the card is *authorized*, nothing is captured yet.
2. resolve_payment() — at placement, re-derives what this order must cost
   *now* and verifies the client's intent against both our PaymentAttempt
   and Stripe's own copy (orders.services.place_order then claims the
   attempt in the order's own transaction).
3. orders.services captures on acceptance, releases on refuse/cancel/
   expire.

Any failure after the student has authorized but before an order exists
releases the authorization (release_unused_authorization), and the
background sweep (release_abandoned_authorizations) catches the rest — so a
successful authorization can no longer leave money held with no order.

The service fee is the same amount for every payment method (no card
surcharge — §270a BGB); a referral credit waives it for any method.
"""

import hashlib
import logging
import uuid
from dataclasses import dataclass
from decimal import Decimal

from django.conf import settings
from django.utils import timezone
from rest_framework import status

from apps.orders.models import Order, PaymentMethod, PaymentStatus
from apps.orders.totals import to_cents

from . import stripe_client
from .models import PaymentAttempt, PaymentAttemptKind, PaymentAttemptOutcome

logger = logging.getLogger(__name__)


class CheckoutPaymentError(Exception):
    """`detail` is always our own user-facing text (never Stripe's — see
    stripe_client's module docstring); `code` is a stable machine-readable
    error code the frontends branch on."""

    def __init__(self, detail, status_code=status.HTTP_400_BAD_REQUEST, code="payment_error"):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code
        self.code = code

    def response_data(self):
        return {"detail": self.detail, "code": self.code}


PROVIDER_ERROR_DETAIL = "We couldn't reach the payment provider — nothing was charged. Please try again in a moment."


@dataclass(frozen=True)
class ResolvedPayment:
    """How a new order is paid — fed straight into place_order()."""

    payment_intent_id: str | None
    service_fee_amount: Decimal
    use_credit: bool
    payment_status: str
    online_amount: Decimal | None = None
    application_fee_amount: Decimal | None = None
    connected_account_id: str = ""

    def place_order_kwargs(self):
        return {
            "stripe_payment_reference": self.payment_intent_id,
            "service_fee_amount": self.service_fee_amount,
            "consume_credit": self.use_credit,
            "payment_status": self.payment_status,
            "online_amount": self.online_amount,
            "application_fee_amount": self.application_fee_amount,
            "stripe_connected_account_id": self.connected_account_id,
        }


def service_fee_for(student):
    """(fee_cents, use_credit). One fee for every payment method; a
    referral credit waives it (decided from the student's server-side
    balance, never a client flag)."""
    if student.free_service_fee_credits > 0:
        return 0, True
    return settings.SERVICE_FEE_CENTS, False


def _cents_to_decimal(cents):
    return (Decimal(cents) / 100).quantize(Decimal("0.01"))


# --- 1. Creating the PaymentIntent -------------------------------------------

def cart_fingerprint(lines):
    """Short, order-independent hash of a cart's (kind, id, quantity) lines
    — written into the PaymentIntent's metadata so a Pay-now intent is
    traceable to the exact cart it was priced from (Radar rules, disputes,
    forensics). `lines`: (sellable, quantity, ...) tuples."""
    from apps.restaurants.models import Bundle

    parts = sorted(
        f"{'b' if isinstance(line[0], Bundle) else 'm'}{line[0].pk}x{line[1]}" for line in lines
    )
    return hashlib.sha256(",".join(parts).encode()).hexdigest()[:16]


def start_payment(*, student, restaurant, mode, pricing=None, group=None, lines=None):
    """Creates the PaymentIntent for a checkout and records it. `mode` is
    "service_fee" (cash/card on delivery) or "pay_now" (`pricing` — a
    totals.CartPricing of the cart — required; `lines`, the priced cart,
    for the metadata fingerprint). Returns (intent, attempt); raises
    CheckoutPaymentError.

    Callers are authenticated-student only and throttled per student and
    per IP (payments.throttling) — card-testing protection. The intent's
    metadata binds it to the student, restaurant, kind, group and cart, and
    placement re-checks the student binding against Stripe's own copy."""
    fee_cents, use_credit = service_fee_for(student)
    metadata = {
        "cubeats_student_id": str(student.id),
        "cubeats_restaurant_id": str(restaurant.id),
    }
    if group is not None:
        metadata["cubeats_group_id"] = str(group.id)
    if lines:
        metadata["cubeats_cart"] = cart_fingerprint(lines)
    idempotency_key = f"cubeats-pi-{student.id}-{uuid.uuid4()}"

    if mode == "pay_now":
        if not restaurant.accepts_online_payment:
            raise CheckoutPaymentError(
                "This restaurant doesn't accept online payment yet — choose cash or card on delivery.",
                code="online_payment_unavailable",
            )
        amount_cents = pricing.net_cents + fee_cents
        if amount_cents < settings.STRIPE_MINIMUM_CHARGE_CENTS:
            raise CheckoutPaymentError(
                "This order is too small to pay online — choose cash or card on delivery.", code="amount_too_small",
            )
        kind = PaymentAttemptKind.ORDER_TOTAL
        metadata["cubeats_kind"] = kind
        try:
            intent = stripe_client.create_order_payment_intent(
                amount_cents=amount_cents, application_fee_cents=fee_cents,
                connected_account_id=restaurant.stripe_account_id, metadata=metadata, idempotency_key=idempotency_key,
            )
        except stripe_client.PaymentIntentCreationError:
            raise CheckoutPaymentError(PROVIDER_ERROR_DETAIL, status.HTTP_502_BAD_GATEWAY, code="payment_provider_error")
        application_fee_cents, connected = fee_cents, restaurant.stripe_account_id
    else:
        if use_credit:
            # Stripe can't create a zero-amount intent; checkout places a
            # credit-covered cash/card order with no payment step at all.
            raise CheckoutPaymentError(
                "Your referral credit covers the service fee — no payment needed.", code="credit_covers_fee",
            )
        amount_cents = fee_cents
        kind = PaymentAttemptKind.SERVICE_FEE
        metadata["cubeats_kind"] = kind
        try:
            intent = stripe_client.create_service_fee_intent(
                amount_cents=amount_cents, metadata=metadata, idempotency_key=idempotency_key,
            )
        except stripe_client.PaymentIntentCreationError:
            raise CheckoutPaymentError(PROVIDER_ERROR_DETAIL, status.HTTP_502_BAD_GATEWAY, code="payment_provider_error")
        application_fee_cents, connected = None, ""

    attempt = PaymentAttempt.objects.create(
        payment_intent_id=intent.id, kind=kind, student=student, restaurant=restaurant, group=group,
        amount_cents=amount_cents, service_fee_cents=fee_cents, application_fee_cents=application_fee_cents,
        connected_account_id=connected, currency=settings.SERVICE_FEE_CURRENCY,
    )
    return intent, attempt


# --- 2. Verifying at placement -----------------------------------------------

def _verify(*, student, restaurant, group, payment_intent_id, kind, amount_cents, application_fee_cents, connected_account_id):
    """Checks the client's intent against our own PaymentAttempt record and
    then against Stripe. Raises CheckoutPaymentError; on a mismatch with an
    intent that *is* this student's and unused, releases it first (the
    student was authorized for something this order can't use). An intent
    that isn't ours, or is already used, is never touched."""
    attempt = PaymentAttempt.objects.filter(payment_intent_id=payment_intent_id, student=student).first()
    if attempt is None:
        # Unknown, or another student's intent — same answer either way,
        # and the intent is never touched.
        raise CheckoutPaymentError(
            "We couldn't find that payment — please pay again.", status.HTTP_402_PAYMENT_REQUIRED, code="payment_not_found",
        )
    if attempt.outcome != PaymentAttemptOutcome.OPEN:
        raise CheckoutPaymentError(
            "This payment is no longer valid — please pay again.", status.HTTP_402_PAYMENT_REQUIRED, code="payment_not_open",
        )

    def reject(detail, code):
        release_attempt(attempt)
        raise CheckoutPaymentError(detail, status.HTTP_402_PAYMENT_REQUIRED, code=code)

    if attempt.kind != kind or attempt.restaurant_id != restaurant.id or attempt.group_id != (group.id if group else None):
        reject("That payment was started for a different checkout — please pay again.", "payment_mismatch")
    if attempt.amount_cents != amount_cents or (attempt.application_fee_cents or 0) != (application_fee_cents or 0):
        reject(
            "The order total changed since you started paying (nothing was charged) — please pay again.", "total_changed",
        )
    try:
        stripe_client.verify_authorized_intent(
            payment_intent_id, amount_cents=amount_cents,
            application_fee_cents=application_fee_cents, connected_account_id=connected_account_id,
            student_id=student.id,
        )
    except stripe_client.PaymentNotConfirmedError as exc:
        # Our own reason goes to the log; the client gets a generic message.
        logger.warning("PaymentIntent %s failed verification: %s", payment_intent_id, exc)
        reject("We couldn't confirm your payment (nothing was charged) — please pay again.", "payment_not_confirmed")
    return attempt


def resolve_payment(*, student, restaurant, payment_method, payment_intent_id, pricing, group=None):
    """Decides and verifies how a new order is paid. Returns a
    ResolvedPayment; raises CheckoutPaymentError (the order must not be
    created). `pricing` is the order's totals.CartPricing, recomputed by the
    caller from the validated items at placement time."""
    fee_cents, use_credit = service_fee_for(student)
    fee = _cents_to_decimal(fee_cents)

    if payment_method == PaymentMethod.ONLINE:
        if not restaurant.accepts_online_payment:
            release_unused_authorization(payment_intent_id, student)
            raise CheckoutPaymentError(
                "This restaurant doesn't accept online payment right now — choose cash or card on delivery.",
                code="online_payment_unavailable",
            )
        kind = PaymentAttemptKind.ORDER_TOTAL
        amount_cents = pricing.net_cents + fee_cents
        application_fee_cents, connected = fee_cents, restaurant.stripe_account_id
    else:
        if use_credit:
            # Credit covers the only online part of a cash/card order. An
            # intent the client authorized anyway is released, not used.
            release_unused_authorization(payment_intent_id, student)
            return ResolvedPayment(None, Decimal("0"), True, PaymentStatus.NOT_APPLICABLE)
        kind = PaymentAttemptKind.SERVICE_FEE
        amount_cents = fee_cents
        application_fee_cents, connected = None, ""

    if not payment_intent_id:
        raise CheckoutPaymentError("payment_intent_id is required", code="payment_required")
    if Order.objects.filter(stripe_payment_reference=payment_intent_id).exists():
        # (The caller returns the existing order instead when it is this
        # student's — see orders.views.place_order_with_payment.)
        raise CheckoutPaymentError(
            "This payment has already been used for an order.", status.HTTP_409_CONFLICT, code="payment_already_used",
        )

    _verify(
        student=student, restaurant=restaurant, group=group, payment_intent_id=payment_intent_id, kind=kind,
        amount_cents=amount_cents, application_fee_cents=application_fee_cents, connected_account_id=connected,
    )
    return ResolvedPayment(
        payment_intent_id=payment_intent_id,
        service_fee_amount=fee,
        use_credit=use_credit,
        payment_status=PaymentStatus.AUTHORIZED,
        online_amount=_cents_to_decimal(amount_cents),
        application_fee_amount=fee if payment_method == PaymentMethod.ONLINE else None,
        connected_account_id=connected,
    )


# --- Releasing unused authorizations -----------------------------------------

def release_attempt(attempt):
    """Cancels an OPEN attempt's PaymentIntent (authorization released,
    nothing charged). Claimed with a conditional update first so it runs
    at most once and never races an order claiming the same attempt
    (place_order claims OPEN → USED in its own transaction). Never raises:
    a failure is logged at ERROR and recorded as release_failed — the hold
    then lapses at Stripe on its own."""
    claimed = PaymentAttempt.objects.filter(pk=attempt.pk, outcome=PaymentAttemptOutcome.OPEN).update(
        outcome=PaymentAttemptOutcome.RELEASED, resolved_at=timezone.now(),
    )
    if not claimed:
        return False
    if Order.objects.filter(stripe_payment_reference=attempt.payment_intent_id).exists():
        # Defensive: an order owns it after all — undo the claim, never cancel.
        PaymentAttempt.objects.filter(pk=attempt.pk).update(outcome=PaymentAttemptOutcome.USED)
        return False
    try:
        stripe_client.cancel_payment_intent(attempt.payment_intent_id)
    except stripe_client.PaymentCancelError:
        logger.error("Releasing unused PaymentIntent %s failed", attempt.payment_intent_id, exc_info=True)
        PaymentAttempt.objects.filter(pk=attempt.pk).update(outcome=PaymentAttemptOutcome.RELEASE_FAILED)
        return False
    return True


def release_unused_authorization(payment_intent_id, student):
    """Called on every failure path between "student authorized" and
    "order exists" (validation error, credit race, cart changed…). Only
    ever touches an intent the server created for this same student that
    no order uses."""
    if not payment_intent_id:
        return False
    attempt = PaymentAttempt.objects.filter(
        payment_intent_id=payment_intent_id, student=student, outcome=PaymentAttemptOutcome.OPEN,
    ).first()
    return release_attempt(attempt) if attempt else False


def release_abandoned_authorizations(now=None):
    """Background sweep (scheduler.run_sweeps_once and the
    `release_abandoned_authorizations` command): every attempt still OPEN
    after PAYMENT_ABANDONED_AUTH_MINUTES has no order — the student
    authorized (or just opened the payment form) and never placed the
    order. Cancelling also covers intents that were never confirmed, which
    is harmless. Returns how many were released."""
    now = now or timezone.now()
    cutoff = now - timezone.timedelta(minutes=settings.PAYMENT_ABANDONED_AUTH_MINUTES)
    stale = list(PaymentAttempt.objects.filter(outcome=PaymentAttemptOutcome.OPEN, created_at__lt=cutoff))
    return sum(1 for attempt in stale if release_attempt(attempt))
