"""Founder resolution of problem reports, inside Django admin.

- Changelist: filters for status, category, restaurant, age and "frequent
  reporter" (students with many recent reports are flagged).
- Detail: order lines, payment status, refundable amount, the photo
  (served by a staff-only view — the file has no public URL), refund
  attempts, and a "Resolve this report" page.
- Resolve page: refund (superuser only, bounded by what's refundable,
  Stripe; pay-now/captured orders only), grant service-fee credit, "passed
  to the restaurant", no action, or reject. All require change permission
  on problem reports; refunds additionally need a superuser. Nothing is
  ever refunded automatically.
"""

from datetime import timedelta

from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.db.models import Count, IntegerField, OuterRef, Subquery
from django.db.models.functions import Coalesce
from django.http import FileResponse, Http404, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils import timezone
from django.utils.html import format_html, format_html_join

from . import services
from .images import CONTENT_TYPES
from .models import OrderRating, ProblemRefund, ProblemReport, ProblemReportItem, ProblemStatus, Resolution


def _recent_reports_subquery():
    since = timezone.now() - timedelta(days=settings.FEEDBACK_FLAG_WINDOW_DAYS)
    return Subquery(
        ProblemReport.objects.filter(reporter_id=OuterRef("reporter_id"), created_at__gte=since)
        .order_by().values("reporter_id").annotate(n=Count("id")).values("n")[:1],
        output_field=IntegerField(),
    )


class AgeFilter(admin.SimpleListFilter):
    title = "age"
    parameter_name = "age"

    def lookups(self, request, model_admin):
        return [("24h", "Under 24 hours"), ("1-3d", "1–3 days"), ("3d+", "Over 3 days")]

    def queryset(self, request, queryset):
        now = timezone.now()
        if self.value() == "24h":
            return queryset.filter(created_at__gte=now - timedelta(hours=24))
        if self.value() == "1-3d":
            return queryset.filter(created_at__lt=now - timedelta(hours=24), created_at__gte=now - timedelta(days=3))
        if self.value() == "3d+":
            return queryset.filter(created_at__lt=now - timedelta(days=3))
        return queryset


class FrequentReporterFilter(admin.SimpleListFilter):
    title = "reporter"
    parameter_name = "frequent"

    def lookups(self, request, model_admin):
        return [("yes", f"Flagged (≥{settings.FEEDBACK_FLAG_REPORTS_THRESHOLD} reports / {settings.FEEDBACK_FLAG_WINDOW_DAYS} days)")]

    def queryset(self, request, queryset):
        if self.value() == "yes":
            return queryset.filter(reporter_recent_reports__gte=settings.FEEDBACK_FLAG_REPORTS_THRESHOLD)
        return queryset


class ProblemReportItemInline(admin.TabularInline):
    model = ProblemReportItem
    extra = 0
    can_delete = False
    fields = ("order_item", "quantity")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


class ProblemRefundInline(admin.TabularInline):
    model = ProblemRefund
    extra = 0
    can_delete = False
    fields = ("amount", "status", "stripe_refund_id", "failure_reason", "idempotency_key", "created_by", "created_at")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


class ResolveForm(forms.Form):
    ACTIONS = [
        ("refund", "Refund money to the card (Stripe)"),
        ("credit", "Grant service-fee credit(s)"),
        (Resolution.ASK_RESTAURANT, "Resolved by the restaurant (e.g. cash/card order — they settle the food money)"),
        (Resolution.NO_ACTION, "Resolve — no action needed"),
        ("reject", "Reject the report"),
    ]
    action = forms.ChoiceField(choices=ACTIONS, widget=forms.RadioSelect)
    amount = forms.DecimalField(required=False, min_value=0.01, max_digits=8, decimal_places=2, help_text="EUR, refunds only.")
    credits = forms.IntegerField(required=False, min_value=1, initial=1)
    note = forms.CharField(
        required=False, max_length=1000, widget=forms.Textarea(attrs={"rows": 3}),
        help_text="Shown to the student. Leave empty for the default text (refund/credit); required to reject or "
        "for \"resolved by the restaurant\".",
    )

    def __init__(self, *args, allow_refund=False, max_credits=3, **kwargs):
        super().__init__(*args, **kwargs)
        if not allow_refund:
            self.fields["action"].choices = [c for c in self.ACTIONS if c[0] != "refund"]
        self.fields["credits"].max_value = max_credits
        self.fields["credits"].widget.attrs["max"] = max_credits


@admin.register(ProblemReport)
class ProblemReportAdmin(admin.ModelAdmin):
    change_form_template = "admin/feedback/problemreport/change_form.html"
    list_display = (
        "id", "order_link", "restaurant", "category", "status", "resolution", "age", "reporter", "reporter_flag",
        "payment", "has_photo",
    )
    list_filter = ("status", "category", AgeFilter, "order__restaurant", FrequentReporterFilter, "resolution")
    search_fields = ("order__order_number", "reporter__phone_number", "reporter__name")
    list_select_related = ("order__restaurant", "reporter")
    inlines = [ProblemReportItemInline, ProblemRefundInline]
    fields = (
        "order_link", "status", "resolution", "category", "description", "photo_preview", "reporter", "reporter_flag",
        "order_summary", "resolution_note", "credits_granted", "resolved_at", "resolved_by", "created_at",
    )
    readonly_fields = fields

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(reporter_recent_reports=Coalesce(_recent_reports_subquery(), 0))

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False  # audit trail; reject instead

    # --- columns ---
    @admin.display(description="Order")
    def order_link(self, obj):
        url = reverse("admin:orders_order_change", args=[obj.order_id])
        return format_html('<a href="{}">#{}</a>', url, obj.order.order_number)

    @admin.display(description="Restaurant", ordering="order__restaurant__name")
    def restaurant(self, obj):
        return obj.order.restaurant.name

    @admin.display(description="Age", ordering="created_at")
    def age(self, obj):
        delta = timezone.now() - obj.created_at
        hours = int(delta.total_seconds() // 3600)
        return f"{hours} h" if hours < 48 else f"{hours // 24} d"

    @admin.display(description="Reports (recent)", ordering="reporter_recent_reports")
    def reporter_flag(self, obj):
        n = getattr(obj, "reporter_recent_reports", None)
        if n is None:
            n = ProblemReport.objects.filter(
                reporter_id=obj.reporter_id,
                created_at__gte=timezone.now() - timedelta(days=settings.FEEDBACK_FLAG_WINDOW_DAYS),
            ).count()
        if n >= settings.FEEDBACK_FLAG_REPORTS_THRESHOLD:
            return format_html('<strong style="color:#ba2121">⚑ {} in {} d</strong>', n, settings.FEEDBACK_FLAG_WINDOW_DAYS)
        return n

    @admin.display(description="Payment")
    def payment(self, obj):
        return f"{obj.order.get_payment_method_display()} · {obj.order.get_payment_status_display()}"

    @admin.display(description="Photo", boolean=True)
    def has_photo(self, obj):
        return bool(obj.photo)

    @admin.display(description="Photo")
    def photo_preview(self, obj):
        if not obj.photo:
            return "—"
        url = reverse("admin:feedback_problemreport_photo", args=[obj.pk])
        return format_html('<a href="{}" target="_blank" rel="noopener"><img src="{}" style="max-width:320px;max-height:320px"></a>', url, url)

    @admin.display(description="Order details")
    def order_summary(self, obj):
        order = obj.order
        lines = format_html_join(
            "", "<tr><td>{}×</td><td>{}</td><td>€{}</td><td>{}</td></tr>",
            ((i.quantity, i.name, i.price, i.contributor_name) for i in order.items.all()),
        )
        refundable = services.refundable_amount(order)
        if services.can_refund_online(order):
            refund_line = format_html("€{} of €{} captured online can still be refunded.", refundable, order.online_amount)
        else:
            refund_line = "Nothing was captured online — the platform can't refund this order (grant a credit or ask the restaurant)."
        return format_html(
            '<table><thead><tr><th>Qty</th><th>Item</th><th>Price</th><th>For</th></tr></thead><tbody>{}</tbody></table>'
            "<p>Status: <b>{}</b> · Delivered: {} · Payment: <b>{}</b> / {} · Order refund: {} · Discount: €{}</p>"
            "<p><b>{}</b></p>",
            lines, order.get_status_display(), order.delivered_at or "—", order.get_payment_method_display(),
            order.get_payment_status_display(), order.get_refund_status_display(), order.discount_amount, refund_line,
        )

    # --- custom views ---
    def get_urls(self):
        return [
            path("<int:report_id>/resolve/", self.admin_site.admin_view(self.resolve_view), name="feedback_problemreport_resolve"),
            path("<int:report_id>/photo/", self.admin_site.admin_view(self.photo_view), name="feedback_problemreport_photo"),
            *super().get_urls(),
        ]

    def photo_view(self, request, report_id):
        report = get_object_or_404(ProblemReport, pk=report_id)
        if not self.has_view_permission(request, report):
            raise PermissionDenied
        if not report.photo:
            raise Http404
        ext = report.photo.name.rsplit(".", 1)[-1].lower()
        content_type = CONTENT_TYPES.get(ext)
        if content_type is None:
            raise Http404
        response = FileResponse(report.photo.open("rb"), content_type=content_type)
        response["Content-Disposition"] = "inline"
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "private, no-store"
        response["Content-Security-Policy"] = "default-src 'none'; sandbox"
        return response

    def resolve_view(self, request, report_id):
        report = get_object_or_404(ProblemReport.objects.select_related("order", "reporter"), pk=report_id)
        if not self.has_change_permission(request, report):
            raise PermissionDenied
        change_url = reverse("admin:feedback_problemreport_change", args=[report.pk])
        if report.status != ProblemStatus.OPEN:
            self.message_user(request, "This report is already closed.", messages.WARNING)
            return HttpResponseRedirect(change_url)

        order = report.order
        can_refund = services.can_refund_online(order)
        is_superuser = request.user.is_active and request.user.is_superuser
        allow_refund = can_refund and is_superuser
        refundable = services.refundable_amount(order)
        form = ResolveForm(
            request.POST or None, allow_refund=allow_refund, max_credits=settings.FEEDBACK_MAX_CREDITS_PER_REPORT,
            initial={"amount": refundable if refundable else None},
        )
        if request.method == "POST" and form.is_valid():
            data = form.cleaned_data
            action, note = data["action"], data["note"].strip()
            try:
                if action == "refund":
                    if data["amount"] is None:
                        raise services.ResolutionError("Enter the amount to refund.")
                    refund = services.refund_report(report_id=report.pk, amount=data["amount"], user=request.user, note=note)
                    if refund.status == "failed":
                        self.message_user(
                            request, f"Stripe refund of €{refund.amount} FAILED ({refund.failure_reason}). "
                            "The report is still open — retry or choose another resolution.", messages.ERROR,
                        )
                        return HttpResponseRedirect(change_url)
                    self.message_user(request, f"Refunded €{refund.amount} (Stripe {refund.stripe_refund_id}).", messages.SUCCESS)
                elif action == "credit":
                    if not data["credits"]:
                        raise services.ResolutionError("Enter how many credits to grant.")
                    services.grant_credit(report_id=report.pk, credits=data["credits"], user=request.user, note=note)
                    self.message_user(request, f"Granted {data['credits']} credit(s) to the student.", messages.SUCCESS)
                elif action == "reject":
                    services.reject_report(report_id=report.pk, user=request.user, note=note)
                    self.message_user(request, "Report rejected.", messages.SUCCESS)
                else:
                    services.close_without_refund(report_id=report.pk, resolution=action, user=request.user, note=note)
                    self.message_user(request, "Report resolved.", messages.SUCCESS)
            except services.ResolutionError as exc:
                form.add_error(None, str(exc))
            else:
                return HttpResponseRedirect(change_url)

        context = {
            **self.admin_site.each_context(request),
            "title": f"Resolve report #{report.pk} — order #{order.order_number}",
            "opts": self.opts,
            "report": report,
            "order": order,
            "form": form,
            "can_refund": can_refund,
            "is_superuser": is_superuser,
            "refundable": refundable,
            "is_cash_or_card": services.is_cash_or_card(order),
            "change_url": change_url,
            "summary": self.order_summary(report),
        }
        return TemplateResponse(request, "admin/feedback/problemreport/resolve.html", context)


@admin.register(OrderRating)
class OrderRatingAdmin(admin.ModelAdmin):
    list_display = ("order", "restaurant", "value", "tags", "student", "payer", "created_at")
    list_filter = ("value", "order__restaurant")
    search_fields = ("order__order_number", "student__phone_number")
    list_select_related = ("order__restaurant", "student")
    readonly_fields = ("order", "student", "value", "tags", "comment", "created_at", "updated_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    @admin.display(description="Restaurant")
    def restaurant(self, obj):
        return obj.order.restaurant.name

    @admin.display(description="Payer's rating", boolean=True)
    def payer(self, obj):
        return obj.student_id == obj.order.student_id
