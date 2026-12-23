"""Server-side memory of what the platform asked Stripe to do.

The money fields that matter long-term live on apps.orders.models.Order
(payment_status, online_amount, …). This app only keeps the bookkeeping
Stripe itself can't give us cheaply:

- PaymentAttempt: every PaymentIntent the server creates for a checkout,
  *before* any order exists. It is what order placement verifies a
  client-supplied payment_intent_id against (the intent must be one we
  created, for this student, for this kind of charge and amount), and what
  lets the abandoned-authorization sweep find authorizations that never
  became an order (student closed the tab between authorizing and
  placing) and release them, instead of leaving money held on a card for
  Stripe's 7-day authorization window.
- ProcessedStripeEvent: webhook idempotency (Stripe delivers at least
  once; a replay must be a no-op).
"""

from django.db import models


class PaymentAttemptKind(models.TextChoices):
    # Platform-only PaymentIntent for the service fee of a cash/card order.
    SERVICE_FEE = "service_fee", "Service fee only"
    # Destination charge for the full order ("Pay now in the app").
    ORDER_TOTAL = "order_total", "Full order (Stripe Connect)"


class PaymentAttemptOutcome(models.TextChoices):
    OPEN = "open", "Open (no order yet)"
    USED = "used", "Used by an order"
    RELEASED = "released", "Released / cancelled"
    RELEASE_FAILED = "release_failed", "Release failed"


class PaymentAttempt(models.Model):
    payment_intent_id = models.CharField(max_length=255, unique=True)
    kind = models.CharField(max_length=20, choices=PaymentAttemptKind.choices)
    student = models.ForeignKey("students.Student", on_delete=models.PROTECT, related_name="payment_attempts")
    restaurant = models.ForeignKey("restaurants.Restaurant", on_delete=models.PROTECT, related_name="payment_attempts")
    # Set for a group checkout — the intent was priced from that group's
    # locked cart, and only that group's checkout may use it.
    group = models.ForeignKey(
        "groups.GroupOrder", on_delete=models.SET_NULL, null=True, blank=True, related_name="payment_attempts",
    )
    # What we asked Stripe for, in cents. Verification compares Stripe's
    # copy of the intent against these *and* against a fresh recomputation
    # at placement time.
    amount_cents = models.PositiveIntegerField()
    service_fee_cents = models.PositiveIntegerField()
    application_fee_cents = models.PositiveIntegerField(null=True, blank=True)
    connected_account_id = models.CharField(max_length=255, blank=True, default="")
    currency = models.CharField(max_length=3, default="eur")

    outcome = models.CharField(max_length=20, choices=PaymentAttemptOutcome.choices, default=PaymentAttemptOutcome.OPEN)
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["outcome", "created_at"])]

    def __str__(self):
        return f"{self.get_kind_display()} {self.payment_intent_id} ({self.outcome})"


class ProcessedStripeEvent(models.Model):
    event_id = models.CharField(max_length=255, unique=True)
    event_type = models.CharField(max_length=100)
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-received_at"]

    def __str__(self):
        return f"{self.event_type} {self.event_id}"
