"""Stripe webhook event handling (the HTTP endpoint is views.StripeWebhookView,
which verifies the signature before anything here runs).

Idempotent twice over: each event id is recorded in ProcessedStripeEvent in
the same transaction as its handling (a replay is a no-op; a handler crash
rolls the record back so Stripe's retry gets another go), and every handler
only ever moves state forward with conditional updates.

Handled:
- account.updated → refresh the restaurant's cached Connect flags. Only for
  an account id that belongs to a restaurant (anything else is ignored);
  the event's `account` (Connect context) must be that same account; and
  the flags are re-read from Stripe rather than taken from the payload, so
  out-of-order delivery can't resurrect stale flags.
- payment_intent.succeeded → a capture we lost track of (process died
  after commit, or our request timed out after Stripe processed it):
  capture_pending/authorized → captured. NOT from capture_failed: that
  order's restaurant was told to collect at the door, so a late success
  means the student may pay twice → capture_review (admin refunds the
  online charge; the dashboard says so). Never auto-flipped to captured.
- payment_intent.canceled → a release we lost track of: cancel_pending/
  cancel_failed → cancelled. An authorization cancelled at Stripe while the
  order still expected to capture it (expired hold, manual cancel in the
  Stripe dashboard) → capture_failed, so the restaurant collects at the door.
Every payment_intent.* event delivered in a connected account's context
(event.account set) is ignored — the platform's intents are all
platform-owned (destination charges), so such an event is never ours.
Everything else is acknowledged and ignored.
"""

import logging

from django.db import transaction
from django.utils import timezone

from apps.orders import realtime
from apps.orders.models import Order, PaymentStatus

from . import connect, stripe_client
from .models import PaymentAttempt, PaymentAttemptOutcome, ProcessedStripeEvent

logger = logging.getLogger(__name__)


def _obj(event):
    data = event["data"] if hasattr(event, "__getitem__") else event.data
    return data["object"]


def _event_account(event):
    try:
        return event.get("account") if hasattr(event, "get") else getattr(event, "account", None)
    except (KeyError, AttributeError):
        return None


def _update_order(payment_intent_id, expected, **fields):
    order = Order.objects.filter(stripe_payment_reference=payment_intent_id).first()
    if order is None:
        return None
    if Order.objects.filter(pk=order.pk, payment_status__in=expected).update(**fields):
        order.refresh_from_db()
        transaction.on_commit(lambda order=order: realtime.notify_status_changed(order))
        return order
    return None


def handle_account_updated(event):
    from apps.restaurants.models import Restaurant

    account = _obj(event)
    account_id = account.get("id") if hasattr(account, "get") else getattr(account, "id", None)
    if not account_id or not Restaurant.objects.filter(stripe_account_id=account_id).exists():
        return
    context_account = _event_account(event)
    if context_account and context_account != account_id:
        logger.warning("Ignored account.updated for %s delivered in the context of %s", account_id, context_account)
        return
    if stripe_client.is_configured():
        # Fresh state, not the (possibly stale, out-of-order) payload. A
        # failure raises → 500 → Stripe retries the event later.
        account = stripe_client.retrieve_account(account_id)
    connect.apply_account_state(account)


def _ignore_connected_context(event):
    if _event_account(event):
        logger.warning("Ignored %s delivered in a connected account's context", event["type"])
        return True
    return False


def handle_payment_intent_succeeded(event):
    if _ignore_connected_context(event):
        return
    intent = _obj(event)
    order = _update_order(
        intent["id"],
        [PaymentStatus.AUTHORIZED, PaymentStatus.CAPTURE_PENDING],
        payment_status=PaymentStatus.CAPTURED, payment_captured_at=timezone.now(), payment_failure_reason="",
    )
    if order is not None:
        logger.warning("Webhook reconciled order #%s to captured", order.order_number)
        return
    review = _update_order(
        intent["id"], [PaymentStatus.CAPTURE_FAILED],
        payment_status=PaymentStatus.CAPTURE_REVIEW, payment_captured_at=timezone.now(),
        payment_failure_reason="Captured at Stripe after the capture was recorded as failed — refund the online charge "
                               "if the restaurant collected at the door",
    )
    if review is not None:
        logger.error(
            "Order #%s: online payment succeeded after a recorded capture failure — possible double collection, "
            "needs admin review", review.order_number,
        )


def handle_payment_intent_canceled(event):
    if _ignore_connected_context(event):
        return
    intent = _obj(event)
    PaymentAttempt.objects.filter(payment_intent_id=intent["id"], outcome=PaymentAttemptOutcome.OPEN).update(
        outcome=PaymentAttemptOutcome.RELEASED, resolved_at=timezone.now(),
    )
    _update_order(
        intent["id"], [PaymentStatus.CANCEL_PENDING, PaymentStatus.CANCEL_FAILED],
        payment_status=PaymentStatus.CANCELLED, payment_failure_reason="",
    )
    lost = _update_order(
        intent["id"], [PaymentStatus.AUTHORIZED, PaymentStatus.CAPTURE_PENDING],
        payment_status=PaymentStatus.CAPTURE_FAILED,
        payment_failure_reason="Authorization was cancelled at Stripe before capture",
    )
    if lost is not None:
        logger.error("Order #%s lost its payment authorization at Stripe — collect at the door", lost.order_number)


HANDLERS = {
    "account.updated": handle_account_updated,
    "payment_intent.succeeded": handle_payment_intent_succeeded,
    "payment_intent.canceled": handle_payment_intent_canceled,
}


def process_event(event):
    """Returns True if handled now, False if ignored or already processed."""
    event_type = event["type"]
    handler = HANDLERS.get(event_type)
    if handler is None:
        return False
    with transaction.atomic():
        _, created = ProcessedStripeEvent.objects.get_or_create(event_id=event["id"], defaults={"event_type": event_type})
        if not created:
            return False
        handler(event)
    return True
