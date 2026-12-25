from django.contrib import admin, messages
from django.utils.html import format_html

from apps.onboarding.admin import RestaurantOnboardingInline, onboarding_source

from .serializers import dashboard_login_url, driver_login_url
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


def _show_link_once(modeladmin, request, label, login_url):
    """Only token hashes are stored, so a new magic link can be shown exactly
    once — right here, as an admin message. Copy it straight away; it is not
    retrievable later (regenerate again if lost). The message passes through
    Django's message storage for one request, then is gone."""
    modeladmin.message_user(
        request,
        format_html("New login link for {} (shown once — copy it now): <code>{}</code>", label, login_url),
        level=messages.WARNING,
    )


@admin.action(description="Regenerate dashboard link (invalidates the old link, logs out open dashboards)")
def regenerate_dashboard_token(modeladmin, request, queryset):
    for restaurant in queryset:
        raw = restaurant.regenerate_dashboard_token()
        _show_link_once(modeladmin, request, restaurant.name, dashboard_login_url(raw))


@admin.register(Restaurant)
class RestaurantAdmin(admin.ModelAdmin):
    # alert_phone surfaces in the list so a restaurant with SMS escalation
    # silently disabled (blank) is visible at a glance; it's editable on the
    # change form like any other field (the model's E.164 validator runs
    # there too). See CLAUDE.md's "Missed-order escalation" section.
    list_display = ("name", "slug", "is_active", "alert_phone", "stripe_charges_enabled", image_preview, onboarding_source)
    list_filter = ("is_active", "stripe_charges_enabled", "stripe_payouts_enabled")
    # The Stripe flags are a cache of the connected account's state,
    # written only by the account.updated webhook / the dashboard's status
    # refresh (apps.payments.connect) — read-only here so a hand edit can't
    # switch "Pay now" on for an account Stripe hasn't enabled.
    # stripe_account_id stays editable on purpose: detaching a broken or
    # wrong account (clear it, restaurant re-onboards) is an ops action.
    readonly_fields = (
        image_preview, "stripe_charges_enabled", "stripe_payouts_enabled",
        "stripe_details_submitted", "stripe_status_updated_at",
    )
    # Pre-fills the share-link slug from the name while *creating* a
    # restaurant (Django only prepopulates on add, never on change — which
    # matches the model's "never silently re-slug a renamed restaurant"
    # rule). Leaving it blank also works: Restaurant.save() generates one.
    prepopulated_fields = {"slug": ("name",)}
    search_fields = ("name", "slug")
    # RestaurantOnboardingInline: read-only "created via invite" + progress
    # block (only rendered for self-service restaurants, apps/onboarding).
    inlines = [RestaurantOnboardingInline, DeliverySlotInline, MenuItemInline]
    actions = [regenerate_dashboard_token]

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if not change and obj.dashboard_token:
            # Restaurant onboarding: the one moment the new dashboard link
            # exists in plaintext.
            _show_link_once(self, request, obj.name, dashboard_login_url(obj.dashboard_token))


@admin.register(MenuItem)
class MenuItemAdmin(admin.ModelAdmin):
    list_display = ("name", "restaurant", "category", "price", "is_available", image_preview)
    list_filter = ("restaurant", "is_available", "category")
    search_fields = ("name", "category")
    readonly_fields = (image_preview, "import_source")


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


@admin.action(description="Regenerate driver link (invalidates the old link, logs the driver out)")
def regenerate_driver_token(modeladmin, request, queryset):
    for driver in queryset:
        raw = driver.regenerate_token()
        _show_link_once(modeladmin, request, str(driver), driver_login_url(raw))


@admin.register(Driver)
class DriverAdmin(admin.ModelAdmin):
    list_display = ("name", "restaurant", "is_active")
    list_filter = ("restaurant", "is_active")
    actions = [regenerate_driver_token]

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if not change and obj.token:
            _show_link_once(self, request, str(obj), driver_login_url(obj.token))


@admin.register(DeliverySlot)
class DeliverySlotAdmin(admin.ModelAdmin):
    list_display = ("time", "restaurant", "cutoff_minutes", "is_active")
    list_filter = ("restaurant", "is_active")
