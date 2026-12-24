from django.contrib import admin, messages

from . import services
from .models import Order, OrderItem, OrderReadyTimeEvent, OrderStatusEvent


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0


class OrderStatusEventInline(admin.TabularInline):
    model = OrderStatusEvent
    extra = 0
    readonly_fields = ("from_status", "to_status", "actor", "reason", "created_at")
    can_delete = False

    def has_add_permission(self, request, obj=None):
        # Events are only ever written via services.transition_order_status
        return False


class OrderReadyTimeEventInline(admin.TabularInline):
    """Prep time & estimated arrival audit (accept + every adjustment)."""

    model = OrderReadyTimeEvent
    extra = 0
    readonly_fields = (
        "kind", "actor", "prep_minutes", "delay_minutes", "previous_ready_at", "ready_at", "student_notified", "created_at",
    )
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


# Money-moving actions are permission-gated (an action without
# `permissions` is offered to — and runnable by — any staff user who can
# merely *view* the changelist): retry capture needs change permission on
# orders, a refund needs a superuser (has_refund_permission below).
@admin.action(description="Retry capturing the online payment (confirmed orders only)", permissions=["change"])
def retry_capture(modeladmin, request, queryset):
    for order in queryset:
        try:
            services.retry_capture(order)
        except services.PaymentActionError as exc:
            modeladmin.message_user(request, f"#{order.order_number}: {exc}", messages.WARNING)
        else:
            modeladmin.message_user(request, f"#{order.order_number}: payment {order.get_payment_status_display()}")


@admin.action(description="Refund the captured online payment in full (reverses the restaurant transfer)", permissions=["refund"])
def refund_online_payment(modeladmin, request, queryset):
    for order in queryset:
        try:
            services.refund_captured_payment(order)
        except services.PaymentActionError as exc:
            modeladmin.message_user(request, f"#{order.order_number}: {exc}", messages.WARNING)
        else:
            modeladmin.message_user(request, f"#{order.order_number}: refund {order.get_refund_status_display()}")


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = (
        "order_number", "restaurant", "student", "status", "payment_method", "payment_status", "refund_status",
        "source", "scheduled_for", "placed_at",
    )
    # refund_status/payment_status here are the whole point: a failed
    # auto-refund, a failed capture (restaurant must collect at the door)
    # or a failed authorization release needs to be findable for manual
    # follow-up — see apps/orders/services.py's _attempt_* functions.
    list_filter = ("status", "payment_status", "refund_status", "payment_method", "source", "restaurant")
    search_fields = ("order_number", "student__phone_number", "stripe_payment_reference")
    readonly_fields = (
        "order_number", "placed_at", "confirmed_at", "out_for_delivery_at", "delivered_at", "refused_at",
        "cancelled_at", "expired_at", "refund_status", "stripe_refund_reference", "scheduled_for",
        # Written only by services.escalate_unaccepted_orders (idempotency
        # marker) — editing it by hand would re-arm or suppress the SMS.
        "escalation_sms_sent_at",
        # Payment snapshot + lifecycle: written only by place_order, the
        # state machine's post-commit Stripe calls and the webhook. Use the
        # actions above, never hand edits.
        "payment_method", "stripe_payment_reference", "payment_status", "online_amount", "application_fee_amount",
        "stripe_connected_account_id", "payment_captured_at", "payment_failure_reason", "source",
        "referral_credit_used",
        # Written only by the accept transition and services.adjust_ready_time.
        "ready_at",
    )
    inlines = [OrderItemInline, OrderStatusEventInline, OrderReadyTimeEventInline]
    actions = [retry_capture, refund_online_payment]

    def has_refund_permission(self, request):
        return request.user.is_active and request.user.is_superuser
