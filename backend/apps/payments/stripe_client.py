"""The only module that talks to Stripe. Every function wraps
stripe.error.StripeError into one of this module's own exceptions, so
callers never handle SDK types (same pattern as otp_client/sms_client).

Two kinds of PaymentIntent, both authorize-now / capture-later
(capture_method="manual" — see CLAUDE.md's "Online payment (Stripe
Connect)"):

- service fee only (cash/card on delivery) — a plain platform charge;
- the full order ("Pay now in the app") — a Connect *destination charge*
  with on_behalf_of=<restaurant account> and
  transfer_data[destination]=<restaurant account>, application fee = the
  platform's service fee. The restaurant is the merchant of record and
  settlement merchant for the food; the platform's balance only ever
  keeps its application fee (minus Stripe's processing fee, which the
  platform pays on destination charges).

The capture happens when the restaurant accepts. If it refuses, or the
student cancels, or the order expires, the authorization is cancelled —
no money moves and no Stripe fee is incurred.

Safety net for dev/tests: with a blank or placeholder secret key every
call fails fast with this module's error *without* touching the network
(StripeNotConfiguredError subclasses each caller-facing error), and the
key is read from settings at call time — so override_settings works and
the test suite can never reach the real API, whatever is in .env.

Error text (security hardening M9): the message of every exception raised
here is our own fixed, generic text — never Stripe's. Stripe's message is
kept on `.provider_message` for logs and the admin-only
Order.payment_failure_reason, so nothing a caller might echo into an API
response can carry provider internals (request ids, parameter names, …).

Idempotency keys on every mutating call: PaymentIntent create (a fresh key
per checkout attempt, so an SDK/network retry can't create a second
intent), capture/cancel (per intent) and refunds (per intent, or a caller-
supplied key for a deliberate admin retry).
"""

import logging
import uuid

import stripe
from django.conf import settings

logger = logging.getLogger(__name__)

# PaymentIntent statuses that can still be cancelled (everything except
# succeeded/canceled/processing).
CANCELLABLE_STATUSES = {"requires_payment_method", "requires_confirmation", "requires_action", "requires_capture"}


class StripeClientError(Exception):
    def __init__(self, message, provider_message=""):
        super().__init__(message)
        self.provider_message = provider_message


def _wrap(error_class, public_message, exc):
    """error_class(public_message) carrying Stripe's own text for logs only."""
    provider_message = getattr(exc, "user_message", None) or str(exc)
    logger.warning("Stripe call failed (%s): %s", error_class.__name__, provider_message)
    return error_class(public_message, provider_message=provider_message)


class PaymentNotConfirmedError(StripeClientError):
    pass


class PaymentIntentCreationError(StripeClientError):
    pass


class RefundCreationError(StripeClientError):
    pass


class PaymentCaptureError(StripeClientError):
    pass


class PaymentCancelError(StripeClientError):
    pass


class ConnectAccountError(StripeClientError):
    pass


class WebhookVerificationError(StripeClientError):
    pass


class StripeNotConfiguredError(
    PaymentNotConfirmedError, PaymentIntentCreationError, RefundCreationError,
    PaymentCaptureError, PaymentCancelError, ConnectAccountError,
):
    """Raised instead of making a network call when no real key is set."""


def _is_placeholder(value):
    return not value or "placeholder" in value.lower()


def is_configured():
    return not _is_placeholder(settings.STRIPE_SECRET_KEY)


def _api_key():
    key = settings.STRIPE_SECRET_KEY
    if _is_placeholder(key):
        raise StripeNotConfiguredError("Stripe is not configured (STRIPE_SECRET_KEY is blank or a placeholder).")
    return key


# --- PaymentIntents ----------------------------------------------------------

def create_service_fee_intent(*, amount_cents, metadata, idempotency_key=None):
    """Platform-only PaymentIntent for the service fee of a cash/card
    order. allow_redirects="never" restricts automatic payment methods to
    ones that confirm in place (card, Apple Pay, Google Pay) — we have no
    return_url page. capture_method="manual" limits them further to
    methods that support separate authorization and capture, which all
    three do."""
    try:
        return stripe.PaymentIntent.create(
            api_key=_api_key(),
            amount=amount_cents,
            currency=settings.SERVICE_FEE_CURRENCY,
            capture_method="manual",
            automatic_payment_methods={"enabled": True, "allow_redirects": "never"},
            metadata=metadata,
            idempotency_key=idempotency_key or f"cubeats-pi-{uuid.uuid4()}",
        )
    except stripe.error.StripeError as exc:
        raise _wrap(PaymentIntentCreationError, "Could not start payment", exc) from exc


def create_order_payment_intent(*, amount_cents, application_fee_cents, connected_account_id, metadata, idempotency_key=None):
    """Destination charge for the full order. on_behalf_of makes the
    restaurant the settlement merchant (its name on the card statement,
    its country's fee schedule); transfer_data.destination sends
    amount − application_fee to its connected account at capture.
    application_fee_amount is omitted when 0 (a referral credit waived the
    service fee) — Stripe then transfers the whole amount."""
    params = dict(
        api_key=_api_key(),
        amount=amount_cents,
        currency=settings.SERVICE_FEE_CURRENCY,
        capture_method="manual",
        automatic_payment_methods={"enabled": True, "allow_redirects": "never"},
        on_behalf_of=connected_account_id,
        transfer_data={"destination": connected_account_id},
        metadata=metadata,
        idempotency_key=idempotency_key or f"cubeats-pi-{uuid.uuid4()}",
    )
    if application_fee_cents:
        params["application_fee_amount"] = application_fee_cents
    try:
        return stripe.PaymentIntent.create(**params)
    except stripe.error.StripeError as exc:
        raise _wrap(PaymentIntentCreationError, "Could not start payment", exc) from exc


def retrieve_payment_intent(payment_intent_id):
    try:
        return stripe.PaymentIntent.retrieve(payment_intent_id, api_key=_api_key())
    except stripe.error.StripeError as exc:
        raise _wrap(PaymentNotConfirmedError, "Could not verify payment", exc) from exc


def _destination(intent):
    transfer_data = getattr(intent, "transfer_data", None)
    if not transfer_data:
        return None
    destination = transfer_data.get("destination") if hasattr(transfer_data, "get") else getattr(transfer_data, "destination", None)
    # Expanded or not, compare by id.
    return getattr(destination, "id", destination)


def _metadata(intent):
    metadata = getattr(intent, "metadata", None) or {}
    return metadata if hasattr(metadata, "get") else {}


def verify_authorized_intent(payment_intent_id, *, amount_cents, application_fee_cents=None, connected_account_id="", student_id=None):
    """Server-side check that the student really authorized exactly what
    this order costs, before the order is allowed to exist. Raises
    PaymentNotConfirmedError otherwise. Checks every field that matters,
    not just status: a client could otherwise authorize a cheaper intent,
    or a fee-only intent for a "Pay now" order, or one destined to another
    restaurant.

    - status "requires_capture" (authorized, not yet captured) and
      capture_method "manual";
    - amount + currency;
    - for a destination charge: destination == on_behalf_of == this
      restaurant's account, and the application fee;
    - for a fee-only intent: no destination at all;
    - (student_id given) Stripe's own metadata binds it to this student —
      defense in depth on top of the PaymentAttempt lookup.
    """
    intent = retrieve_payment_intent(payment_intent_id)

    if getattr(intent, "id", payment_intent_id) != payment_intent_id:
        raise PaymentNotConfirmedError("Payment does not match this order")
    if student_id is not None and _metadata(intent).get("cubeats_student_id") != str(student_id):
        raise PaymentNotConfirmedError("Payment does not belong to this student")

    if intent.status != "requires_capture":
        raise PaymentNotConfirmedError(f"Payment status is '{intent.status}', not authorized")
    if getattr(intent, "capture_method", None) != "manual":
        raise PaymentNotConfirmedError("Payment was not created for capture on acceptance")
    if intent.amount != amount_cents or intent.currency != settings.SERVICE_FEE_CURRENCY:
        raise PaymentNotConfirmedError("Payment amount/currency does not match this order")

    destination = _destination(intent)
    on_behalf_of = getattr(intent, "on_behalf_of", None)
    on_behalf_of = getattr(on_behalf_of, "id", on_behalf_of)
    if connected_account_id:
        if destination != connected_account_id or on_behalf_of != connected_account_id:
            raise PaymentNotConfirmedError("Payment is not destined to this restaurant")
        if (getattr(intent, "application_fee_amount", None) or 0) != (application_fee_cents or 0):
            raise PaymentNotConfirmedError("Payment application fee does not match the service fee")
    elif destination or on_behalf_of:
        raise PaymentNotConfirmedError("Payment does not match this order's payment method")

    return intent


def capture_payment_intent(payment_intent_id, *, idempotency_key=None):
    """Captures an authorized intent. If Stripe errors, re-reads the
    intent once: a capture that actually went through (e.g. our request
    timed out after Stripe processed it, or a retry of an already-captured
    intent) is reported as success, not as a failure. The idempotency key
    makes a retried capture of the same intent safe on Stripe's side too.
    Stripe replays a key's first *result* (errors included) for 24 h, so a
    deliberate admin retry passes its own fresh key; a PaymentIntent can
    only ever be captured once, whatever the key."""
    key = _api_key()
    try:
        return stripe.PaymentIntent.capture(
            payment_intent_id, api_key=key, idempotency_key=idempotency_key or f"capture-{payment_intent_id}",
        )
    except stripe.error.StripeError as exc:
        try:
            intent = stripe.PaymentIntent.retrieve(payment_intent_id, api_key=key)
        except stripe.error.StripeError:
            intent = None
        if intent is not None and intent.status == "succeeded":
            return intent
        raise _wrap(PaymentCaptureError, "Capture failed", exc) from exc


def cancel_payment_intent(payment_intent_id):
    """Releases an authorization (nothing is charged, no Stripe fee). An
    intent that is already canceled counts as success."""
    key = _api_key()
    try:
        return stripe.PaymentIntent.cancel(payment_intent_id, api_key=key, idempotency_key=f"cancel-{payment_intent_id}")
    except stripe.error.StripeError as exc:
        try:
            intent = stripe.PaymentIntent.retrieve(payment_intent_id, api_key=key)
        except stripe.error.StripeError:
            intent = None
        if intent is not None and intent.status == "canceled":
            return intent
        raise _wrap(PaymentCancelError, "Could not release the authorization", exc) from exc


def refund_payment(payment_intent_id, *, connected=False, idempotency_key=None, amount_cents=None):
    """Refund of a *captured* intent — in full, or `amount_cents` of it (a
    partial refund, used by apps.feedback's problem-report resolution; the
    caller bounds it by what is still refundable). For a destination charge
    (connected=True) the transfer to the restaurant is reversed and the
    application fee refunded, so the restaurant gives back the food money
    and the platform gives back its fee — the student gets everything back.
    Stripe's own processing fee is not returned by Stripe; the platform
    absorbs it."""
    params = {
        "payment_intent": payment_intent_id, "api_key": _api_key(),
        # A full refund can only succeed once per intent anyway; the key
        # makes a network-level retry return the same Refund.
        "idempotency_key": idempotency_key or f"refund-{payment_intent_id}",
    }
    if amount_cents is not None:
        # Partial refund. With reverse_transfer/refund_application_fee
        # Stripe reverses the transfer and refunds the application fee
        # *proportionally* to amount / charge amount.
        params["amount"] = int(amount_cents)
    if connected:
        params.update(reverse_transfer=True, refund_application_fee=True)
    try:
        return stripe.Refund.create(**params)
    except stripe.error.StripeError as exc:
        raise _wrap(RefundCreationError, "Could not refund payment", exc) from exc


def refund_service_fee(payment_intent_id, *, idempotency_key=None):
    """Legacy name: full refund of a captured fee-only intent (orders
    placed before authorize-then-capture, whose fee was charged at once)."""
    return refund_payment(payment_intent_id, connected=False, idempotency_key=idempotency_key)


# --- Connect (Express accounts) ----------------------------------------------

def create_express_account(*, restaurant_id, restaurant_name):
    """Creates the restaurant's Express connected account (country DE).
    Requests card_payments (needed for on_behalf_of) and transfers (needed
    for destination charges). The idempotency key makes two staff tabs
    clicking "Set up" at the same moment produce one account, not two."""
    try:
        return stripe.Account.create(
            api_key=_api_key(),
            type="express",
            country="DE",
            capabilities={"card_payments": {"requested": True}, "transfers": {"requested": True}},
            business_profile={"name": restaurant_name, "mcc": "5812"},  # 5812 = eating places / restaurants
            metadata={"cubeats_restaurant_id": str(restaurant_id)},
            idempotency_key=f"cubeats-connect-account-{restaurant_id}",
        )
    except stripe.error.StripeError as exc:
        raise _wrap(ConnectAccountError, "Could not create the Stripe account", exc) from exc


def retrieve_account(account_id):
    try:
        return stripe.Account.retrieve(account_id, api_key=_api_key())
    except stripe.error.StripeError as exc:
        raise _wrap(ConnectAccountError, "Could not read the Stripe account", exc) from exc


def create_account_onboarding_link(account_id, *, refresh_url, return_url):
    try:
        return stripe.AccountLink.create(
            api_key=_api_key(), account=account_id, refresh_url=refresh_url, return_url=return_url, type="account_onboarding",
        )
    except stripe.error.StripeError as exc:
        raise _wrap(ConnectAccountError, "Could not start Stripe onboarding", exc) from exc


def create_express_login_link(account_id):
    try:
        return stripe.Account.create_login_link(account_id, api_key=_api_key())
    except stripe.error.StripeError as exc:
        raise _wrap(ConnectAccountError, "Could not open the Stripe dashboard", exc) from exc


# --- Webhooks ----------------------------------------------------------------

def webhook_secrets():
    """Configured, non-placeholder signing secrets: the platform endpoint's
    and (optionally) the Connect endpoint's — account.updated for connected
    accounts is delivered to a separate Connect endpoint with its own
    secret in the Stripe dashboard. `stripe listen` uses one secret for
    both."""
    return [
        secret
        for secret in (settings.STRIPE_WEBHOOK_SECRET, settings.STRIPE_CONNECT_WEBHOOK_SECRET)
        if not _is_placeholder(secret)
    ]


def construct_webhook_event(payload, signature_header):
    """Verifies the Stripe-Signature header against each configured
    secret. Fails closed: no usable secret configured, a missing header,
    or no secret matching → WebhookVerificationError (the view answers
    400). Never parses an unsigned payload."""
    secrets = webhook_secrets()
    if not secrets:
        raise WebhookVerificationError("No webhook signing secret configured")
    if not signature_header:
        raise WebhookVerificationError("Missing Stripe-Signature header")
    for secret in secrets:
        try:
            return stripe.Webhook.construct_event(payload, signature_header, secret)
        except stripe.error.SignatureVerificationError:
            continue
        except ValueError as exc:  # malformed JSON
            raise WebhookVerificationError("Malformed payload") from exc
    raise WebhookVerificationError("Signature verification failed")
