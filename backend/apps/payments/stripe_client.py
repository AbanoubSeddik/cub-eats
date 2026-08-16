import stripe
from django.conf import settings

stripe.api_key = settings.STRIPE_SECRET_KEY


class PaymentNotConfirmedError(Exception):
    pass


class PaymentIntentCreationError(Exception):
    pass


class RefundCreationError(Exception):
    pass


def create_service_fee_intent(*, metadata=None):
    """Creates a Stripe PaymentIntent for the platform service fee only —
    food payment stays cash/card to the driver, untouched by Stripe (see
    CLAUDE.md Payment section). The frontend confirms this client-side
    (Stripe.js) before calling the order-placement endpoint.

    allow_redirects="never" restricts automatic payment methods to ones that
    confirm in-place (card, Apple Pay, Google Pay — CLAUDE.md's whole list).
    Without it, Stripe requires a return_url for methods that might redirect
    off-page, which we have no page built for.
    """
    try:
        return stripe.PaymentIntent.create(
            amount=settings.SERVICE_FEE_CENTS,
            currency=settings.SERVICE_FEE_CURRENCY,
            automatic_payment_methods={"enabled": True, "allow_redirects": "never"},
            metadata=metadata or {},
        )
    except stripe.error.StripeError as exc:
        raise PaymentIntentCreationError(f"Could not start payment: {exc}") from exc


def verify_payment_succeeded(payment_intent_id):
    """Server-side check that the fee was actually paid before an order is
    allowed to reach the restaurant. Raises PaymentNotConfirmedError if the
    PaymentIntent isn't a real, succeeded, correctly-priced fee payment.
    """
    try:
        intent = stripe.PaymentIntent.retrieve(payment_intent_id)
    except stripe.error.StripeError as exc:
        raise PaymentNotConfirmedError(f"Could not verify payment: {exc}") from exc

    if intent.status != "succeeded":
        raise PaymentNotConfirmedError(f"Payment status is '{intent.status}', not succeeded")
    if intent.amount != settings.SERVICE_FEE_CENTS or intent.currency != settings.SERVICE_FEE_CURRENCY:
        raise PaymentNotConfirmedError("Payment amount/currency does not match the service fee")

    return intent


def refund_service_fee(payment_intent_id):
    """Full refund of the service fee PaymentIntent — the only amount ever
    charged online (see CLAUDE.md Payment section; food itself is cash/card
    to the driver, never touched by Stripe, so there's nothing else to
    refund). Called when an order is refused.
    """
    try:
        return stripe.Refund.create(payment_intent=payment_intent_id)
    except stripe.error.StripeError as exc:
        raise RefundCreationError(f"Could not refund service fee: {exc}") from exc
