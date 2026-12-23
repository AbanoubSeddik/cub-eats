"""Founder side of self-service onboarding, inside Django admin (staff auth +
model permissions, nothing new):

- Restaurant invites → "Create restaurant invite" (the add form). Saving it
  shows the invite link once as an admin message (only its hash is stored),
  same pattern as the dashboard/driver links in apps/restaurants/admin.py.
  The list shows status (pending/used/expired/revoked) with a filter, and a
  "Revoke" action. Invites can't be deleted (audit trail) — revoke instead.
- Restaurant onboardings → which restaurants came from an invite and their
  onboarding progress (menu, photo, alert phone, Stripe, drivers, listed).
  Also shown as a read-only inline on the Restaurant change page.
"""

from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

from .models import InviteStatus, RestaurantInvite, RestaurantOnboarding
from .progress import progress_for
from .services import create_invite, invite_link, revoke_invites


class InviteCreateForm(forms.ModelForm):
    valid_days = forms.IntegerField(min_value=1)  # replaced in __init__ with settings-driven bounds

    class Meta:
        model = RestaurantInvite
        fields = ["prefill_name", "contact_name", "contact_phone", "contact_email", "note"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Built here (not as a class attribute) so the bounds follow settings.
        self.fields["valid_days"] = forms.IntegerField(
            min_value=1,
            max_value=settings.RESTAURANT_INVITE_MAX_DAYS,
            initial=settings.RESTAURANT_INVITE_DEFAULT_DAYS,
            label="Valid for (days)",
            help_text="The link stops working after this many days, or once used.",
        )


class InviteStatusFilter(admin.SimpleListFilter):
    title = "status"
    parameter_name = "status"

    def lookups(self, request, model_admin):
        return InviteStatus.choices

    def queryset(self, request, queryset):
        now = timezone.now()
        value = self.value()
        if value == InviteStatus.USED:
            return queryset.filter(used_at__isnull=False)
        if value == InviteStatus.REVOKED:
            return queryset.filter(used_at__isnull=True, revoked_at__isnull=False)
        if value == InviteStatus.EXPIRED:
            return queryset.filter(used_at__isnull=True, revoked_at__isnull=True, expires_at__lte=now)
        if value == InviteStatus.PENDING:
            return queryset.filter(used_at__isnull=True, revoked_at__isnull=True, expires_at__gt=now)
        return queryset


@admin.action(description="Revoke selected invites (pending ones stop working at once)")
def revoke_selected(modeladmin, request, queryset):
    count = revoke_invites(queryset)
    modeladmin.message_user(request, f"Revoked {count} invite(s).", level=messages.SUCCESS)


@admin.register(RestaurantInvite)
class RestaurantInviteAdmin(admin.ModelAdmin):
    list_display = ("__str__", "prefill_name", "contact_name", "status_label", "created_at", "expires_at", "created_by", "restaurant_link")
    list_filter = (InviteStatusFilter,)
    search_fields = ("prefill_name", "contact_name", "contact_email", "contact_phone")
    actions = [revoke_selected]
    readonly_fields = ("status_label", "created_at", "created_by", "expires_at", "used_at", "revoked_at", "restaurant_link")

    def get_form(self, request, obj=None, **kwargs):
        if obj is None:
            kwargs["form"] = InviteCreateForm
        return super().get_form(request, obj, **kwargs)

    def get_fields(self, request, obj=None):
        if obj is None:
            return ["prefill_name", "contact_name", "contact_phone", "contact_email", "valid_days", "note"]
        return ["status_label", "prefill_name", "contact_name", "contact_phone", "contact_email", "note",
                "created_at", "created_by", "expires_at", "used_at", "revoked_at", "restaurant_link"]

    def get_readonly_fields(self, request, obj=None):
        if obj is None:
            return ()
        # After creation only the internal note is editable; the invite's
        # validity changes only via Revoke.
        return self.readonly_fields + ("prefill_name", "contact_name", "contact_phone", "contact_email")

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        if object_id is None:
            extra_context = {**(extra_context or {}), "title": "Create restaurant invite"}
        return super().changeform_view(request, object_id, form_url, extra_context)

    def save_model(self, request, obj, form, change):
        if change:
            super().save_model(request, obj, form, change)
            return
        fresh = create_invite(
            created_by=request.user,
            valid_days=form.cleaned_data["valid_days"],
            **{field: form.cleaned_data.get(field, "") for field in InviteCreateForm.Meta.fields},
        )
        # Make the admin's redirect/log machinery see the saved row.
        obj.pk = fresh.pk
        obj.token_hash = fresh.token_hash
        obj.expires_at = fresh.expires_at
        obj.created_at = fresh.created_at
        self.message_user(
            request,
            format_html(
                "Invite link (shown once — copy it now and send it to the restaurant; "
                "valid until {}): <code>{}</code>",
                timezone.localtime(fresh.expires_at).strftime("%Y-%m-%d %H:%M"),
                invite_link(fresh.token),
            ),
            level=messages.WARNING,
        )

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description="Status")
    def status_label(self, obj):
        return InviteStatus(obj.status).label if obj.pk else "—"

    @admin.display(description="Restaurant")
    def restaurant_link(self, obj):
        onboarding = getattr(obj, "onboarding", None) if obj.pk else None
        if onboarding is None:
            return "—"
        url = reverse("admin:restaurants_restaurant_change", args=[onboarding.restaurant_id])
        return format_html('<a href="{}">{}</a>', url, onboarding.restaurant.name)


def _yes_no(value):
    return "✔" if value else "✘"


class ProgressColumnsMixin:
    """Onboarding progress columns, computed by progress.progress_for (the
    same function behind GET /api/onboarding/me/)."""

    def _progress(self, obj):
        cache = getattr(self, "_progress_cache", None)
        if cache is None:
            cache = self._progress_cache = {}
        if obj.restaurant_id not in cache:
            cache[obj.restaurant_id] = progress_for(obj.restaurant)
        return cache[obj.restaurant_id]

    @admin.display(description="Menu")
    def has_menu(self, obj):
        return _yes_no(self._progress(obj)["has_menu"])

    @admin.display(description="Photo")
    def has_photo(self, obj):
        return _yes_no(self._progress(obj)["has_photo"])

    @admin.display(description="Alert phone")
    def has_alert_phone(self, obj):
        return _yes_no(self._progress(obj)["has_alert_phone"])

    @admin.display(description="Drivers")
    def has_drivers(self, obj):
        return _yes_no(self._progress(obj)["has_drivers"])

    @admin.display(description="Stripe")
    def stripe(self, obj):
        return {"not_started": "Not started", "incomplete": "Incomplete", "enabled": "Enabled"}[self._progress(obj)["stripe"]]

    @admin.display(description="Visible to students")
    def listed(self, obj):
        return _yes_no(self._progress(obj)["listed"])


@admin.register(RestaurantOnboarding)
class RestaurantOnboardingAdmin(ProgressColumnsMixin, admin.ModelAdmin):
    list_display = ("restaurant", "source", "invite", "created_at", "has_menu", "has_photo", "has_alert_phone",
                    "stripe", "has_drivers", "listed", "wizard_completed_at")
    list_filter = ("source", ("listed_at", admin.EmptyFieldListFilter), ("wizard_completed_at", admin.EmptyFieldListFilter))
    list_select_related = ("restaurant", "invite")
    search_fields = ("restaurant__name",)
    readonly_fields = ("restaurant", "source", "invite", "created_at", "listed_at", "wizard_completed_at",
                       "has_menu", "has_photo", "has_alert_phone", "stripe", "has_drivers", "listed")
    fields = readonly_fields

    def get_queryset(self, request):
        self._progress_cache = {}
        return super().get_queryset(request)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class RestaurantOnboardingInline(ProgressColumnsMixin, admin.StackedInline):
    """Read-only "Created via invite" block on the Restaurant change page."""

    model = RestaurantOnboarding
    extra = 0
    max_num = 0
    can_delete = False
    verbose_name = "self-service onboarding"
    verbose_name_plural = "self-service onboarding"
    fields = ("source", "invite", "created_at", "listed_at", "wizard_completed_at",
              "has_menu", "has_photo", "has_alert_phone", "stripe", "has_drivers", "listed")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


@admin.display(description="Source")
def onboarding_source(restaurant):
    """List column for RestaurantAdmin: "Invite" for self-service restaurants."""
    onboarding = getattr(restaurant, "onboarding", None)
    return "Invite" if onboarding is not None else "Admin"
