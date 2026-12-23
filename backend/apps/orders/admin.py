from django.contrib import admin

from .models import Order, OrderItem, OrderStatusEvent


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


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("order_number", "restaurant", "student", "status", "payment_method", "refund_status", "scheduled_for", "placed_at")
    # refund_status here is the whole point: a failed auto-refund (Stripe
    # outage, etc.) needs to be findable so it can be issued manually — see
    # apps/orders/services.py's _attempt_refund.
    list_filter = ("status", "refund_status", "restaurant", "payment_method")
    search_fields = ("order_number", "student__phone_number")
    readonly_fields = (
        "order_number", "placed_at", "confirmed_at", "out_for_delivery_at", "delivered_at", "refused_at",
        "cancelled_at", "expired_at", "refund_status", "stripe_refund_reference", "scheduled_for",
        # Written only by services.escalate_unaccepted_orders (idempotency
        # marker) — editing it by hand would re-arm or suppress the SMS.
        "escalation_sms_sent_at",
    )
    inlines = [OrderItemInline, OrderStatusEventInline]
