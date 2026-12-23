"""Ratings (👍/👎 + quick tags) and "Problem with my order" reports.

See CLAUDE.md → "Ratings & problem reports" for the product rules. In short:

- OrderRating: one per (order, student). Every student who can see the
  order (the payer, or a member of the group order it came from —
  orders.access) may rate it; the **payer's** rating is "the order rating"
  that restaurants, analytics and founder metrics use. Editable for
  FEEDBACK_RATING_EDIT_HOURS after it was first given.
- ProblemReport: at most one *open* report per order (DB-enforced),
  resolved by the founder in Django admin — refund (full/partial, Stripe,
  pay-now captured orders only), goodwill service-fee credit, "ask the
  restaurant", no action — or rejected. Never auto-refunded.
- ProblemRefund: one row per refund attempt (pending → succeeded|failed),
  so the refundable cap, the idempotency key and failures are all on
  record.
"""

import os
import uuid

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.db import models
from django.db.models import Q

from apps.orders.models import Order, OrderItem
from apps.students.models import Student


class RatingValue(models.TextChoices):
    UP = "up", "👍"
    DOWN = "down", "👎"


# Quick tags per rating value. Keys are stored; labels are what the student
# app shows (English only) and the dashboard localizes by key.
RATING_TAGS = {
    RatingValue.UP: {"fast": "Fast", "tasty": "Tasty", "friendly_driver": "Friendly driver"},
    RatingValue.DOWN: {"late": "Late", "cold": "Cold", "wrong_item": "Wrong item", "missing_item": "Missing item", "rude": "Rude"},
}


class OrderRating(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="ratings")
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="order_ratings")
    value = models.CharField(max_length=4, choices=RatingValue.choices)
    tags = models.JSONField(default=list, blank=True)
    comment = models.CharField(max_length=300, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["order", "student"], name="feedback_one_rating_per_student_order")]
        ordering = ["-created_at"]

    @property
    def is_payer_rating(self):
        return self.student_id == self.order.student_id

    def __str__(self):
        return f"{self.get_value_display()} for #{self.order.order_number}"


class ProblemCategory(models.TextChoices):
    MISSING_ITEMS = "missing_items", "Missing items"
    WRONG_ITEM = "wrong_item", "Wrong item"
    COLD_DAMAGED = "cold_damaged", "Cold or damaged"
    NEVER_ARRIVED = "never_arrived", "Never arrived"
    CHARGED_INCORRECTLY = "charged_incorrectly", "Charged incorrectly"
    OTHER = "other", "Other"


class ProblemStatus(models.TextChoices):
    OPEN = "open", "Open"
    RESOLVED = "resolved", "Resolved"
    REJECTED = "rejected", "Rejected"


class Resolution(models.TextChoices):
    REFUND_FULL = "refund_full", "Full refund"
    REFUND_PARTIAL = "refund_partial", "Partial refund"
    CREDIT = "credit", "Service-fee credit"
    ASK_RESTAURANT = "ask_restaurant", "Passed to the restaurant"
    NO_ACTION = "no_action", "No action"


class PrivateFileStorage(FileSystemStorage):
    # Read the setting on every access (not frozen when the model field is
    # built), so FEEDBACK_PRIVATE_MEDIA_ROOT overrides apply.
    @property
    def base_location(self):
        return str(settings.FEEDBACK_PRIVATE_MEDIA_ROOT)

    @property
    def location(self):
        return os.path.abspath(self.base_location)

    def url(self, name):
        # Deliberately no URL: a private file must never end up linked from
        # a public path. Serve it through an authenticated view instead.
        raise ValueError("Private files have no public URL.")


def private_photo_storage():
    """Problem photos are evidence about one student's order — never public
    media. Stored outside MEDIA_ROOT (no URL at all; base_url=None) and only
    served through the staff-only admin view (ProblemReportAdmin.photo_view).
    A callable so tests can point FEEDBACK_PRIVATE_MEDIA_ROOT elsewhere and
    migrations don't freeze a path."""
    return PrivateFileStorage(location=settings.FEEDBACK_PRIVATE_MEDIA_ROOT)


def photo_upload_path(instance, filename):
    # Never the client's filename: a random name + our own extension (the
    # image is re-encoded server-side, see images.py).
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "jpg"
    return f"problem_reports/{uuid.uuid4().hex}.{ext}"


class ProblemReport(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="problem_reports")
    reporter = models.ForeignKey(Student, on_delete=models.PROTECT, related_name="problem_reports")
    category = models.CharField(max_length=30, choices=ProblemCategory.choices)
    description = models.TextField(max_length=1000, blank=True, default="")
    photo = models.ImageField(upload_to=photo_upload_path, storage=private_photo_storage, null=True, blank=True)
    status = models.CharField(max_length=10, choices=ProblemStatus.choices, default=ProblemStatus.OPEN)
    resolution = models.CharField(max_length=20, choices=Resolution.choices, blank=True, default="")
    # Shown to the student verbatim, together with the status.
    resolution_note = models.TextField(
        max_length=1000, blank=True, default="", help_text="Shown to the student together with the outcome.",
    )
    credits_granted = models.PositiveSmallIntegerField(default=0)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            # Race-proof "one open report per order" (the service also
            # checks under a row lock, this is the backstop).
            models.UniqueConstraint(fields=["order"], condition=Q(status="open"), name="feedback_one_open_report_per_order"),
        ]
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_category_display()} — #{self.order.order_number}"


class ProblemReportItem(models.Model):
    """For missing/wrong items: which order lines and how many of each."""

    report = models.ForeignKey(ProblemReport, on_delete=models.CASCADE, related_name="items")
    order_item = models.ForeignKey(OrderItem, on_delete=models.CASCADE, related_name="+")
    quantity = models.PositiveIntegerField()

    def __str__(self):
        return f"{self.quantity}× {self.order_item.name}"


class RefundAttemptStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    SUCCEEDED = "succeeded", "Succeeded"
    FAILED = "failed", "Failed"


class ProblemRefund(models.Model):
    """One Stripe refund attempt made while resolving a report. A PENDING
    row is committed *before* Stripe is called, so it already counts against
    the refundable amount (two concurrent clicks can't over-refund); a
    FAILED row doesn't count."""

    report = models.ForeignKey(ProblemReport, on_delete=models.PROTECT, related_name="refunds")
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="problem_refunds")
    amount = models.DecimalField(max_digits=8, decimal_places=2)
    status = models.CharField(max_length=10, choices=RefundAttemptStatus.choices, default=RefundAttemptStatus.PENDING)
    idempotency_key = models.CharField(max_length=100, unique=True)
    stripe_refund_id = models.CharField(max_length=255, blank=True, default="")
    failure_reason = models.CharField(max_length=255, blank=True, default="")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"€{self.amount} ({self.status}) for #{self.order.order_number}"
