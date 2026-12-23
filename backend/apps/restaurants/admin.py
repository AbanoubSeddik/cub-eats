from django.contrib import admin
from django.utils.html import format_html

from .models import Bundle, BundleItem, Deal, DeliverySlot, Driver, MenuItem, Restaurant


def image_preview(obj):
    """Small readonly thumbnail so an upload's result is visually confirmed
    right in the list/change view — "choose file, save" plus seeing what you
    got, not just a filename."""
    if obj.image:
        return format_html('<img src="{}" style="height: 40px; border-radius: 6px;" />', obj.image.url)
    return "—"


image_preview.short_description = "Preview"


class DeliverySlotInline(admin.TabularInline):
    model = DeliverySlot
    extra = 0


class MenuItemInline(admin.TabularInline):
    model = MenuItem
    extra = 1
    readonly_fields = (image_preview,)


@admin.action(description="Regenerate dashboard token (invalidates the old link)")
def regenerate_dashboard_token(modeladmin, request, queryset):
    for restaurant in queryset:
        restaurant.regenerate_dashboard_token()
    modeladmin.message_user(request, f"Regenerated dashboard token for {queryset.count()} restaurant(s).")


@admin.register(Restaurant)
class RestaurantAdmin(admin.ModelAdmin):
    # alert_phone surfaces in the list so a restaurant with SMS escalation
    # silently disabled (blank) is visible at a glance; it's editable on the
    # change form like any other field (the model's E.164 validator runs
    # there too). See CLAUDE.md's "Missed-order escalation" section.
    list_display = ("name", "slug", "is_active", "alert_phone", "stripe_charges_enabled", image_preview, "dashboard_token")
    list_filter = ("is_active", "stripe_charges_enabled", "stripe_payouts_enabled")
    # The Stripe flags are a cache of the connected account's state,
    # written only by the account.updated webhook / the dashboard's status
    # refresh (apps.payments.connect) — read-only here so a hand edit can't
    # switch "Pay now" on for an account Stripe hasn't enabled.
    # stripe_account_id stays editable on purpose: detaching a broken or
    # wrong account (clear it, restaurant re-onboards) is an ops action.
    readonly_fields = (
        "dashboard_token", image_preview, "stripe_charges_enabled", "stripe_payouts_enabled",
        "stripe_details_submitted", "stripe_status_updated_at",
    )
    # Pre-fills the share-link slug from the name while *creating* a
    # restaurant (Django only prepopulates on add, never on change — which
    # matches the model's "never silently re-slug a renamed restaurant"
    # rule). Leaving it blank also works: Restaurant.save() generates one.
    prepopulated_fields = {"slug": ("name",)}
    search_fields = ("name", "slug")
    inlines = [DeliverySlotInline, MenuItemInline]
    actions = [regenerate_dashboard_token]


@admin.register(MenuItem)
class MenuItemAdmin(admin.ModelAdmin):
    list_display = ("name", "restaurant", "price", "is_available", image_preview)
    list_filter = ("restaurant", "is_available")
    readonly_fields = (image_preview,)


@admin.register(Deal)
class DealAdmin(admin.ModelAdmin):
    list_display = ("title", "restaurant", "discount_type", "discount_value", "starts_at", "ends_at")
    list_filter = ("restaurant", "discount_type")


class BundleItemInline(admin.TabularInline):
    model = BundleItem
    extra = 1


@admin.register(Bundle)
class BundleAdmin(admin.ModelAdmin):
    list_display = ("name", "restaurant", "price", "is_available", image_preview)
    list_filter = ("restaurant", "is_available")
    readonly_fields = (image_preview,)
    inlines = [BundleItemInline]


@admin.action(description="Regenerate driver token (invalidates the old link)")
def regenerate_driver_token(modeladmin, request, queryset):
    for driver in queryset:
        driver.regenerate_token()
    modeladmin.message_user(request, f"Regenerated token for {queryset.count()} driver(s).")


@admin.register(Driver)
class DriverAdmin(admin.ModelAdmin):
    list_display = ("name", "restaurant", "is_active", "token")
    list_filter = ("restaurant", "is_active")
    readonly_fields = ("token",)
    actions = [regenerate_driver_token]


@admin.register(DeliverySlot)
class DeliverySlotAdmin(admin.ModelAdmin):
    list_display = ("time", "restaurant", "cutoff_minutes", "is_active")
    list_filter = ("restaurant", "is_active")
