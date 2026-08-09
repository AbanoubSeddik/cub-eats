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
    list_display = ("order_number", "restaurant", "student", "status", "payment_method", "placed_at")
    list_filter = ("status", "restaurant", "payment_method")
    search_fields = ("order_number", "student__phone_number")
    readonly_fields = ("order_number", "placed_at", "confirmed_at", "out_for_delivery_at", "refused_at")
    inlines = [OrderItemInline, OrderStatusEventInline]
