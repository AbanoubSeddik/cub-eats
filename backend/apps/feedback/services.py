"""Business rules for ratings and problem reports. Views and the admin are
thin wrappers around these functions."""

import logging
import uuid
from dataclasses import dataclass
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import F, Sum
from django.utils import timezone

from apps.orders.models import Order, OrderStatus, PaymentMethod, PaymentStatus, RefundStatus
from apps.payments import stripe_client
from apps.students.models import Student
from apps.students.push import send_push_to_students

from .models import (
    RATING_TAGS,
    OrderRating,
    ProblemCategory,
    ProblemRefund,
    ProblemReport,
    ProblemReportItem,
    ProblemStatus,
    RatingValue,
    RefundAttemptStatus,
    Resolution,
)

logger = logging.getLogger(__name__)

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


class FeedbackError(Exception):
    """A rule violation; `status` is the HTTP status the API answers with."""

    def __init__(self, message, *, code, status=409):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status


class ResolutionError(Exception):
    """Admin-side resolution failure (shown as an admin message)."""


# --- Ratings -----------------------------------------------------------------

def rating_window_open(order, now=None):
    now = now or timezone.now()
    return (
        order.status == OrderStatus.DELIVERED
        and order.delivered_at is not None
        and now <= order.delivered_at + timedelta(days=settings.FEEDBACK_RATING_WINDOW_DAYS)
    )


def rating_editable_until(rating):
    return rating.created_at + timedelta(hours=settings.FEEDBACK_RATING_EDIT_HOURS)


def clean_tags(value, tags):
    allowed = RATING_TAGS[RatingValue(value)]
    cleaned = []
    for tag in tags:
        if tag not in allowed:
            raise FeedbackError(f"'{tag}' isn't a valid tag for this rating.", code="invalid_tag", status=400)
        if tag not in cleaned:
            cleaned.append(tag)
    return cleaned


def rate_order(*, student, order, value, tags, comment, now=None):
    """Creates or updates `student`'s rating of `order` (the caller has
    already checked the student may see the order). Returns (rating,
    created)."""
    now = now or timezone.now()
    if order.status != OrderStatus.DELIVERED:
        raise FeedbackError("You can rate an order once it has been delivered.", code="not_delivered")
    tags = clean_tags(value, tags)
    with transaction.atomic():
        existing = OrderRating.objects.select_for_update().filter(order=order, student=student).first()
        if existing is None:
            if not rating_window_open(order, now):
                raise FeedbackError("This order is too old to rate.", code="rating_window_closed")
            try:
                with transaction.atomic():
                    rating = OrderRating.objects.create(order=order, student=student, value=value, tags=tags, comment=comment)
            except IntegrityError:
                # Lost a create race against the same student's other tab.
                raise FeedbackError("You've already rated this order.", code="already_rated")
            return rating, True
        if now > rating_editable_until(existing):
            raise FeedbackError("Ratings can only be changed for 24 hours.", code="rating_locked")
        existing.value, existing.tags, existing.comment = value, tags, comment
        existing.save(update_fields=["value", "tags", "comment", "updated_at"])
        return existing, False


# --- Problem reports: who may report what, when -------------------------------

ITEM_CATEGORIES = {ProblemCategory.MISSING_ITEMS, ProblemCategory.WRONG_ITEM}


def allowed_categories(order, now=None):
    """Categories a report may be filed under right now ([] = can't report).

    - delivered, within FEEDBACK_REPORT_WINDOW_HOURS of delivery: all;
    - out_for_delivery for more than FEEDBACK_NEVER_ARRIVED_MINUTES: only
      "never arrived" (the driver hasn't marked it delivered yet).
    """
    now = now or timezone.now()
    if order.status == OrderStatus.DELIVERED and order.delivered_at:
        if now <= order.delivered_at + timedelta(hours=settings.FEEDBACK_REPORT_WINDOW_HOURS):
            return list(ProblemCategory.values)
        return []
    if order.status == OrderStatus.OUT_FOR_DELIVERY and order.out_for_delivery_at:
        if now >= order.out_for_delivery_at + timedelta(minutes=settings.FEEDBACK_NEVER_ARRIVED_MINUTES):
            return [ProblemCategory.NEVER_ARRIVED.value]
    return []


def window_message():
    return f"Problems can be reported up to {settings.FEEDBACK_REPORT_WINDOW_HOURS} hours after delivery."


def report_blocker(order, student, now=None):
    """(code, message) explaining why `student` can't file a report on
    `order` now, or None."""
    if not allowed_categories(order, now):
        return "report_window_closed", window_message()
    reports = ProblemReport.objects.filter(order=order)
    if reports.filter(status=ProblemStatus.OPEN).exists():
        return "report_already_open", "There's already an open report for this order."
    if reports.count() >= settings.FEEDBACK_MAX_REPORTS_PER_ORDER:
        return "report_limit_order", "This order already had a report — contact us if something's still wrong."
    open_mine = ProblemReport.objects.filter(reporter=student, status=ProblemStatus.OPEN).count()
    if open_mine >= settings.FEEDBACK_MAX_OPEN_REPORTS_PER_STUDENT:
        return "report_limit_student", "You have several open reports already — we'll get to them soon."
    return None


@dataclass
class ReportLine:
    order_item_id: int
    quantity: int


def file_report(*, student, order, category, description, lines, photo=None, now=None):
    """Creates an open ProblemReport. `lines` (list[ReportLine]) is
    required for missing items, optional for a wrong item and rejected for
    every other category. `photo` must already be sanitised
    (images.sanitize_photo)."""
    now = now or timezone.now()
    if category in ITEM_CATEGORIES:
        if category == ProblemCategory.MISSING_ITEMS and not lines:
            raise FeedbackError("Select which items were missing.", code="items_required", status=400)
    elif lines:
        raise FeedbackError("Items can only be selected for missing or wrong items.", code="items_not_allowed", status=400)

    with transaction.atomic():
        # Lock the order so two concurrent submissions serialise on the
        # "one open report" check (the partial unique index is the backstop).
        order = Order.objects.select_for_update().get(pk=order.pk)
        if category not in allowed_categories(order, now):
            if allowed_categories(order, now):
                raise FeedbackError("Until the driver marks it delivered, you can only report that it never arrived.",
                                    code="category_not_allowed", status=400)
            raise FeedbackError(window_message(), code="report_window_closed")
        blocker = report_blocker(order, student, now)
        if blocker:
            code, message = blocker
            raise FeedbackError(message, code=code, status=429 if code == "report_limit_student" else 409)

        order_items = {item.id: item for item in order.items.all()}
        seen = set()
        for line in lines:
            item = order_items.get(line.order_item_id)
            if item is None or line.order_item_id in seen:
                raise FeedbackError("One of the selected items isn't part of this order.", code="invalid_item", status=400)
            if not 1 <= line.quantity <= item.quantity:
                raise FeedbackError(f"You can select at most {item.quantity}× {item.name}.", code="invalid_quantity", status=400)
            seen.add(line.order_item_id)

        try:
            with transaction.atomic():
                report = ProblemReport.objects.create(
                    order=order, reporter=student, category=category, description=description,
                )
        except IntegrityError:
            raise FeedbackError("There's already an open report for this order.", code="report_already_open")
        if photo is not None:
            report.photo.save(photo.name, photo, save=True)
        ProblemReportItem.objects.bulk_create(
            ProblemReportItem(report=report, order_item=order_items[line.order_item_id], quantity=line.quantity)
            for line in lines
        )
    return report


# --- Founder resolution -------------------------------------------------------

def can_refund_online(order):
    return (
        order.payment_status in (PaymentStatus.CAPTURED, PaymentStatus.CAPTURE_REVIEW)
        and bool(order.stripe_payment_reference)
        and order.online_amount is not None
    )


def refunded_so_far(order):
    """Refund amounts that count against the cap: succeeded + still pending
    problem refunds (a pending one may still go through)."""
    total = ProblemRefund.objects.filter(
        order=order, status__in=[RefundAttemptStatus.PENDING, RefundAttemptStatus.SUCCEEDED],
    ).aggregate(total=Sum("amount"))["total"]
    return total or ZERO


def refundable_amount(order):
    """What may still be refunded online for this order: the captured
    online amount minus earlier (pending/succeeded) problem refunds; zero
    if the order-level full refund (the existing "Refund captured payment"
    admin action / auto-refund) is pending or done, or nothing was captured
    online. For a fee-only intent (cash/card on delivery) that's at most
    the service fee — the food money never went through the platform."""
    if not can_refund_online(order):
        return ZERO
    if order.refund_status in (RefundStatus.PENDING, RefundStatus.SUCCEEDED):
        return ZERO
    return max(order.online_amount - refunded_so_far(order), ZERO)


def _require_open(report_id):
    report = ProblemReport.objects.select_for_update().select_related("order").get(pk=report_id)
    if report.status != ProblemStatus.OPEN:
        raise ResolutionError("This report has already been closed.")
    return report


def _close(report, *, status, resolution, note, user, credits=0):
    report.status = status
    report.resolution = resolution
    report.resolution_note = note
    report.resolved_at = timezone.now()
    report.resolved_by = user if getattr(user, "pk", None) else None
    report.credits_granted = credits
    report.save(update_fields=["status", "resolution", "resolution_note", "resolved_at", "resolved_by", "credits_granted"])
    transaction.on_commit(lambda: notify_resolution(report))


def refund_report(*, report_id, amount, user, note):
    """Refunds `amount` (EUR) of the order's captured online payment and
    resolves the report. Superuser only (same rule as the existing
    "Refund captured payment" action). Never automatic.

    Commit-then-side-effect: the PENDING ProblemRefund row (which already
    counts against the cap) commits before Stripe is called; the outcome
    is recorded afterwards. Failure → row FAILED with the reason, logged at
    ERROR, report stays open (retry or pick another resolution).
    Returns the ProblemRefund."""
    if not (getattr(user, "is_active", False) and getattr(user, "is_superuser", False)):
        raise ResolutionError("Only a superuser can refund money.")
    try:
        amount = Decimal(str(amount)).quantize(CENT, rounding=ROUND_HALF_UP)
    except Exception:
        raise ResolutionError("Enter a valid amount.")
    if amount <= ZERO:
        raise ResolutionError("The refund amount must be positive.")

    with transaction.atomic():
        report = _require_open(report_id)
        order = Order.objects.select_for_update().get(pk=report.order_id)
        if not can_refund_online(order):
            raise ResolutionError(
                "Nothing was captured online for this order, so the platform can't refund it — "
                "grant a credit or ask the restaurant instead."
            )
        cap = refundable_amount(order)
        if amount > cap:
            raise ResolutionError(f"At most €{cap} can still be refunded for this order.")
        refund = ProblemRefund.objects.create(
            report=report, order=order, amount=amount, created_by=user,
            idempotency_key=f"cubeats-problem-refund-{report.pk}-{uuid.uuid4().hex}",
        )
        is_full = refunded_so_far(order) >= order.online_amount  # includes this row

    try:
        stripe_refund = stripe_client.refund_payment(
            order.stripe_payment_reference,
            connected=bool(order.stripe_connected_account_id),
            idempotency_key=refund.idempotency_key,
            amount_cents=int(amount * 100),
        )
    except stripe_client.RefundCreationError as exc:
        logger.error(
            "Problem-report refund of €%s failed for order #%s (report %s, PaymentIntent %s)",
            amount, order.order_number, report.pk, order.stripe_payment_reference, exc_info=True,
        )
        refund.status = RefundAttemptStatus.FAILED
        refund.failure_reason = (getattr(exc, "provider_message", "") or str(exc))[:255]
        refund.save(update_fields=["status", "failure_reason"])
        return refund

    # The money moved: record that first, in its own transaction, so
    # nothing that happens to the report below can roll it back.
    with transaction.atomic():
        refund.status = RefundAttemptStatus.SUCCEEDED
        refund.stripe_refund_id = stripe_refund.id
        refund.save(update_fields=["status", "stripe_refund_id"])
        if is_full:
            # Keep the order-level refund fields truthful so the existing
            # full-refund action and the founder money metrics see it.
            Order.objects.filter(pk=order.pk).update(
                refund_status=RefundStatus.SUCCEEDED, stripe_refund_reference=stripe_refund.id,
            )
    try:
        with transaction.atomic():
            report = _require_open(report.pk)
            _close(
                report, status=ProblemStatus.RESOLVED,
                resolution=Resolution.REFUND_FULL if is_full else Resolution.REFUND_PARTIAL,
                note=note or f"We've refunded €{amount} to your card. It can take 5–10 days to show up.",
                user=user,
            )
    except ResolutionError:
        logger.warning("Report %s was closed by someone else while its refund ran; refund %s kept.", report.pk, refund.pk)
    return refund


def grant_credit(*, report_id, credits, user, note):
    """Goodwill: +`credits` free-service-fee credits to the reporter —
    the same counter referral rewards use (Student.free_service_fee_credits),
    so it is spent and restored by exactly the same checkout code."""
    credits = int(credits)
    if not 1 <= credits <= settings.FEEDBACK_MAX_CREDITS_PER_REPORT:
        raise ResolutionError(f"Grant between 1 and {settings.FEEDBACK_MAX_CREDITS_PER_REPORT} credits.")
    with transaction.atomic():
        report = _require_open(report_id)
        Student.objects.filter(pk=report.reporter_id).update(free_service_fee_credits=F("free_service_fee_credits") + credits)
        plural = "s" if credits > 1 else ""
        _close(
            report, status=ProblemStatus.RESOLVED, resolution=Resolution.CREDIT, credits=credits, user=user,
            note=note or f"Sorry about that — your next {credits} service fee{plural} are on us.",
        )
    return report


def close_without_refund(*, report_id, resolution, user, note):
    """"Passed to the restaurant" (e.g. cash/card order: the restaurant
    settles the food money directly) or "No action"."""
    if resolution not in (Resolution.ASK_RESTAURANT, Resolution.NO_ACTION):
        raise ResolutionError("Unsupported resolution.")
    if resolution == Resolution.ASK_RESTAURANT and not note:
        raise ResolutionError("Add a note telling the student what the restaurant will do.")
    with transaction.atomic():
        report = _require_open(report_id)
        _close(report, status=ProblemStatus.RESOLVED, resolution=resolution, note=note, user=user)
    return report


def reject_report(*, report_id, user, note):
    if not note:
        raise ResolutionError("A note is required when rejecting a report.")
    with transaction.atomic():
        report = _require_open(report_id)
        _close(report, status=ProblemStatus.REJECTED, resolution="", note=note, user=user)
    return report


def notify_resolution(report):
    """Push to the reporter — the "Order updates" preference
    (order_status_notifications) applies, it's news about their order."""
    outcome = "resolved" if report.status == ProblemStatus.RESOLVED else "closed"
    send_push_to_students(
        Student.objects.filter(pk=report.reporter_id, order_status_notifications=True),
        "Update on your report",
        f"Your problem report for order #{report.order.order_number} was {outcome}. Tap to see the details.",
    )


def is_cash_or_card(order):
    return order.payment_method in (PaymentMethod.CASH, PaymentMethod.CARD)
