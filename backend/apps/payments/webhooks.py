"""Stripe webhook event handling (the HTTP endpoint is views.StripeWebhookView,
which verifies the signature before anything here runs).

Idempotent twice over: each event id is recorded in ProcessedStripeEvent in
the same transaction as its handling (a replay is a no-op; a handler crash
rolls the record back so Stripe's retry gets another go), and every handler
only ever moves state forward with conditional updates.

Handled:
- account.updated → refresh the restaurant's cached Connect flags.
- payment_intent.succeeded → a capture we lost track of (process died
  after commit, or our request timed out after Stripe processed it):
  capture_pending/capture_failed/authorized → captured.
- payment_intent.canceled → a release we lost track of: cancel_pending/
  cancel_failed → cancelled. An authorization cancelled at Stripe while the
  order still expected to capture it (expired hold, manual cancel in the
  Stripe dashboard) → capture_failed, so the restaurant collects at the door.
Everything else is acknowledged and ignored.
"""

import logging

from django.db import transaction
from django.utils import timezone

from apps.orders import realtime
from apps.orders.models import Order, PaymentStatus

from . import connect
from .models import PaymentAttempt, PaymentAttemptOutcome, ProcessedStripeEvent

logger = logging.getLogger(__name__)


def _obj(event):
    data = event["data"] if hasattr(event, "__getitem__") else event.data
    return data["object"]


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
    connect.apply_account_state(_obj(event))


def handle_payment_intent_succeeded(event):
    intent = _obj(event)
    order = _update_order(
        intent["id"],
        [PaymentStatus.AUTHORIZED, PaymentStatus.CAPTURE_PENDING, PaymentStatus.CAPTURE_FAILED],
        payment_status=PaymentStatus.CAPTURED, payment_captured_at=timezone.now(), payment_failure_reason="",
    )
    if order is not None:
        logger.warning("Webhook reconciled order #%s to captured", order.order_number)


def handle_payment_intent_canceled(event):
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
