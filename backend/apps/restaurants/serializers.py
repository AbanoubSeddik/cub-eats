from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers

from apps.core.images import sanitize_image_upload
from apps.students.phones import InvalidPhoneNumber, normalize_alert_phone

from .models import (
    MENU_DESCRIPTION_MAX_LENGTH,
    Bundle,
    BundleItem,
    Deal,
    DeliverySlot,
    DiscountType,
    Driver,
    MenuItem,
    Restaurant,
)


MIN_PRICE = Decimal("0.01")


def _sanitized_image(value):
    """Shared validate_image for the dashboard write serializers (M4): size
    cap, real JPEG/PNG/WebP only, re-encoded without EXIF/GPS under a
    random name — see apps/core/images.py. None/absent passes through."""
    if not value:
        return value
    try:
        return sanitize_image_upload(value)
    except DjangoValidationError as exc:
        raise serializers.ValidationError(exc.messages)


def resolve_image_url(request, image_field, legacy_url):
    """A real uploaded `image` wins over the legacy `image_url` string field
    (see models.py) — both Restaurant and MenuItem, plus OrderHistorySerializer
    in apps/orders, share this so the resolution order can't drift between
    them. `image_field.url` is storage-relative (e.g. "/media/..."); building
    an absolute URI needs `request`, which DRF's generic views supply
    automatically via get_serializer_context() — plain APIView call sites
    (OrderHistoryView) have to pass it through explicitly."""
    if image_field:
        url = image_field.url
        return request.build_absolute_uri(url) if request else url
    return legacy_url or None


class DashboardMenuItemWriteSerializer(serializers.ModelSerializer):
    """Create/update for a restaurant's own menu items (see dashboard
    views below). `name`/`price` are required on create (no model default,
    blank=False) and optional on update since the view always passes
    partial=True for PATCH; `is_available` (has a model default) and
    `image` (blank=True/null=True) are optional either way — DRF's
    ModelSerializer infers all of this automatically, no extra_kwargs
    needed. Accepts either JSON (fields-only) or multipart (image
    included) bodies — DRF's default parsers already support both, so the
    same endpoint/serializer handles a plain availability toggle and a
    full edit-with-new-photo without any special-casing.

    `category`, `description` and `sort_order` (menu structure, see
    CLAUDE.md "Real menus") are optional on create and update; the two
    text fields are trimmed by DRF and the description is length-capped
    here since the model field is a TextField."""

    class Meta:
        model = MenuItem
        fields = ["name", "price", "is_available", "image", "category", "description", "sort_order"]
        extra_kwargs = {
            "price": {"min_value": MIN_PRICE},
            "description": {"max_length": MENU_DESCRIPTION_MAX_LENGTH},
        }

    def validate_image(self, value):
        return _sanitized_image(value)


class MenuItemSerializer(serializers.ModelSerializer):
    image_url = serializers.SerializerMethodField()

    class Meta:
        model = MenuItem
        fields = ["id", "name", "price", "is_available", "image_url", "category", "description", "sort_order"]

    def get_image_url(self, menu_item):
        return resolve_image_url(self.context.get("request"), menu_item.image, menu_item.image_url)


class RestaurantListSerializer(serializers.ModelSerializer):
    image_url = serializers.SerializerMethodField()
    # Whether checkout should offer "Pay now in the app" (Stripe Connect,
    # see Restaurant.accepts_online_payment). A UI hint only — the server
    # re-checks it when creating the PaymentIntent and again at placement.
    # Only the boolean is public; the account id and the other cached
    # flags stay dashboard-only.
    accepts_online_payment = serializers.BooleanField(read_only=True)

    class Meta:
        model = Restaurant
        fields = ["id", "name", "description", "image_url", "is_active", "accepts_online_payment"]

    def get_image_url(self, restaurant):
        return resolve_image_url(self.context.get("request"), restaurant.image, restaurant.image_url)


class RestaurantBySlugSerializer(RestaurantListSerializer):
    """GET /api/restaurants/by-slug/<slug>/ — the share link's lookup.
    Same public fields as the list (no token, nothing beyond what
    /api/restaurants/ already exposes) plus the slug itself; the student
    app then loads the full menu via the existing id-based endpoint, so
    there's still exactly one menu serializer."""

    class Meta(RestaurantListSerializer.Meta):
        fields = RestaurantListSerializer.Meta.fields + ["slug"]


class ActiveDealSerializer(serializers.ModelSerializer):
    """The subset of Deal fields safe/useful to show a student — no need
    for `restaurant` (already scoped by context) or created_at. Used both
    nested in RestaurantMenuSerializer and standalone by
    RestaurantActiveDealView (CartScreen/CheckoutScreen fetch it directly,
    since they don't otherwise load the full menu)."""

    class Meta:
        model = Deal
        fields = ["id", "title", "discount_type", "discount_value", "ends_at"]


def get_active_deal(restaurant):
    """Shared by RestaurantMenuSerializer and RestaurantActiveDealView so
    "active" (starts_at <= now <= ends_at) can't drift between the two call
    sites. At most one row is ever expected — DashboardDealWriteSerializer
    rejects overlapping windows at creation time (see models.Deal) — but
    .first() is a harmless defensive fallback if that invariant is ever
    violated some other way (e.g. a future admin-side edit)."""
    now = timezone.now()
    return restaurant.deals.filter(starts_at__lte=now, ends_at__gte=now).first()


class RestaurantMenuSerializer(serializers.ModelSerializer):
    image_url = serializers.SerializerMethodField()
    menu_items = serializers.SerializerMethodField()
    bundles = serializers.SerializerMethodField()
    active_deal = serializers.SerializerMethodField()
    accepts_online_payment = serializers.BooleanField(read_only=True)  # see RestaurantListSerializer

    class Meta:
        model = Restaurant
        fields = ["id", "name", "description", "image_url", "is_active", "accepts_online_payment", "menu_items", "bundles", "active_deal"]

    def get_image_url(self, restaurant):
        return resolve_image_url(self.context.get("request"), restaurant.image, restaurant.image_url)

    def get_menu_items(self, restaurant):
        # Menu order as printed (sort_order), then creation order for items
        # that share a position (every hand-made item has sort_order 0).
        available = restaurant.menu_items.filter(is_available=True).order_by("sort_order", "id")
        # context passed through so nested MenuItemSerializer.get_image_url
        # also sees `request` — otherwise every menu item's uploaded image
        # would silently fall back to a relative (broken, cross-origin) URL.
        return MenuItemSerializer(available, many=True, context=self.context).data

    def get_bundles(self, restaurant):
        # Time-window visibility (see models.Bundle's docstring) — a null
        # starts_at/ends_at means no bound on that side, independently of
        # the other; a bundle outside its window disappears from this
        # public endpoint entirely, but stays fully visible/editable in the
        # restaurant's own dashboard data (DashboardBundlesView doesn't use
        # this method at all, so it's unaffected).
        now = timezone.now()
        available = (
            restaurant.bundles.filter(is_available=True)
            .filter(Q(starts_at__isnull=True) | Q(starts_at__lte=now))
            .filter(Q(ends_at__isnull=True) | Q(ends_at__gte=now))
            .prefetch_related("bundle_items__menu_item")
        )
        return BundleSerializer(available, many=True, context=self.context).data

    def get_active_deal(self, restaurant):
        deal = get_active_deal(restaurant)
        return ActiveDealSerializer(deal).data if deal else None


class DealSerializer(serializers.ModelSerializer):
    """Full deal detail for the restaurant's own dashboard — includes
    starts_at, unlike ActiveDealSerializer, since Manage needs to show a
    scheduled-but-not-yet-active deal's start time too."""

    class Meta:
        model = Deal
        fields = ["id", "title", "discount_type", "discount_value", "starts_at", "ends_at"]


class DashboardDealWriteSerializer(serializers.ModelSerializer):
    """Create/update for a restaurant's own deals. Same partial=True-on-PATCH
    pattern as DashboardMenuItemWriteSerializer. `restaurant` is passed via
    context (never client-supplied) both for the overlap check below and
    for the view's eventual .save(restaurant=request.user)."""

    class Meta:
        model = Deal
        fields = ["title", "discount_type", "discount_value", "starts_at", "ends_at"]

    def validate_discount_value(self, value):
        if value <= 0:
            raise serializers.ValidationError("Discount value must be greater than zero.")
        return value

    def validate(self, attrs):
        starts_at = attrs.get("starts_at", getattr(self.instance, "starts_at", None))
        ends_at = attrs.get("ends_at", getattr(self.instance, "ends_at", None))
        if starts_at and ends_at and starts_at >= ends_at:
            raise serializers.ValidationError({"ends_at": "End time must be after start time."})

        discount_type = attrs.get("discount_type", getattr(self.instance, "discount_type", None))
        discount_value = attrs.get("discount_value", getattr(self.instance, "discount_value", None))
        if discount_type == DiscountType.PERCENTAGE and discount_value is not None and discount_value > 100:
            raise serializers.ValidationError({"discount_value": "Percentage discount can't exceed 100."})

        # Only one deal active at a time per restaurant (v1 scope, flagged
        # in models.Deal's docstring) — reject an overlapping window at
        # creation/update rather than trying to combine or pick a "best"
        # deal at checkout time.
        if starts_at and ends_at:
            restaurant = self.context["restaurant"]
            overlapping = Deal.objects.filter(restaurant=restaurant, starts_at__lt=ends_at, ends_at__gt=starts_at)
            if self.instance:
                overlapping = overlapping.exclude(pk=self.instance.pk)
            if overlapping.exists():
                raise serializers.ValidationError(
                    "This restaurant already has a deal scheduled during that time window — "
                    "only one deal can be active at a time."
                )
        return attrs


class DriverSerializer(serializers.ModelSerializer):
    """A driver on the restaurant's own roster. No token: only its SHA-256
    is stored, so an existing driver's link can't be shown again — the
    roster offers "regenerate & share" instead (DriverWithLinkSerializer
    below is returned exactly once, on create/regenerate)."""

    class Meta:
        model = Driver
        fields = ["id", "name", "is_active"]


def driver_login_url(raw_token):
    # Token in the URL *fragment*: never sent to any server, so it can't
    # land in access logs; the driver app reads it and strips it from the
    # address bar/history immediately.
    return f"{settings.DRIVER_APP_BASE_URL}/login#t={raw_token}"


def dashboard_login_url(raw_token):
    return f"{settings.DASHBOARD_APP_BASE_URL}/login#t={raw_token}"


class DriverWithLinkSerializer(DriverSerializer):
    """Create/regenerate response: includes the new raw token + magic link,
    the only time either is ever available."""

    token = serializers.SerializerMethodField()
    login_url = serializers.SerializerMethodField()

    class Meta(DriverSerializer.Meta):
        fields = DriverSerializer.Meta.fields + ["token", "login_url"]

    def get_token(self, driver):
        return driver.token

    def get_login_url(self, driver):
        return driver_login_url(driver.token) if driver.token else None


class DriverWriteSerializer(serializers.ModelSerializer):
    """Create/update for a restaurant's own driver roster. `name` required
    on create, optional on update (view always passes partial=True for
    PATCH) — same pattern as DashboardMenuItemWriteSerializer."""

    class Meta:
        model = Driver
        fields = ["name", "is_active"]


class BundleItemSerializer(serializers.ModelSerializer):
    """Read shape for one constituent of a Bundle — resolved from the live
    MenuItem (not a snapshot; a Bundle is a live product definition, unlike
    a past order's frozen OrderItem.bundle_items_snapshot)."""

    menu_item_id = serializers.IntegerField(source="menu_item.id", read_only=True)
    name = serializers.CharField(source="menu_item.name", read_only=True)
    price = serializers.DecimalField(source="menu_item.price", max_digits=6, decimal_places=2, read_only=True)

    class Meta:
        model = BundleItem
        fields = ["menu_item_id", "name", "price", "quantity"]


class BundleSerializer(serializers.ModelSerializer):
    """Public + dashboard read shape — the bundle's own constituent items
    nested, same "context passed through for nested image resolution"
    pattern as RestaurantMenuSerializer.get_menu_items.

    starts_at/ends_at included here (unlike Deal, which splits into a
    public ActiveDealSerializer without starts_at and a dashboard-only
    DealSerializer with it) since Bundle never had that public/dashboard
    split to begin with, and the two timestamps aren't sensitive — same
    "harmless to expose" posture as Deal's own public ends_at. The
    dashboard's BundleRow status label reads them straight from this same
    response."""

    image_url = serializers.SerializerMethodField()
    items = BundleItemSerializer(source="bundle_items", many=True, read_only=True)

    class Meta:
        model = Bundle
        fields = ["id", "name", "price", "is_available", "starts_at", "ends_at", "image_url", "items"]

    def get_image_url(self, bundle):
        return resolve_image_url(self.context.get("request"), bundle.image, bundle.image_url)


class BundleItemWriteSerializer(serializers.Serializer):
    menu_item_id = serializers.IntegerField()
    quantity = serializers.IntegerField(min_value=1)


class DashboardBundleWriteSerializer(serializers.ModelSerializer):
    """Create/update for a restaurant's own bundles. Same partial=True-on-
    PATCH pattern as DashboardMenuItemWriteSerializer/DashboardDealWriteSerializer.
    `items` (the constituent picker) is required on create and optional on
    update — when given on update it fully *replaces* the bundle's existing
    constituent set rather than merging, matching how the dashboard form
    always submits the picker's complete current state, not a diff.

    Cross-restaurant `menu_item_id`s are rejected in validate_items, same
    "never trust the client, never leak another restaurant's item ids"
    posture as OrderCreateSerializer.validate_items.

    starts_at/ends_at declared explicitly (not left to ModelSerializer's
    auto-generated field) so both can be required=False + allow_null=True
    — a plain auto-generated DateTimeField would reject an explicit null,
    and this endpoint always goes through multipart (see the dashboard
    view), where "clear this field" can only ever arrive as an empty
    string, never a real null — see to_internal_value below."""

    items = BundleItemWriteSerializer(many=True)
    starts_at = serializers.DateTimeField(required=False, allow_null=True)
    ends_at = serializers.DateTimeField(required=False, allow_null=True)

    class Meta:
        model = Bundle
        fields = ["name", "price", "is_available", "starts_at", "ends_at", "image", "items"]
        extra_kwargs = {"price": {"min_value": MIN_PRICE}}

    def validate_image(self, value):
        return _sanitized_image(value)

    def to_internal_value(self, data):
        # An empty string from the dashboard's datetime-local input means
        # "no limit on this side" (clear it), not a malformed timestamp —
        # DRF's DateTimeField has no allow_blank and would otherwise reject
        # "" outright. A key genuinely absent from `data` still means
        # "leave unchanged" under partial=True, same as every other field
        # here — only an explicit "" is normalized to None.
        data = dict(data)
        for field in ("starts_at", "ends_at"):
            if data.get(field) == "":
                data[field] = None
        return super().to_internal_value(data)

    def validate(self, attrs):
        # Same "fall back to the existing instance value when a field is
        # absent under partial=True" pattern as
        # DashboardDealWriteSerializer.validate — the difference here is
        # the window is optional as a *pair* (see models.Bundle's
        # docstring): either both starts_at and ends_at end up set, or
        # neither does, mirroring Deal's own both-required shape rather
        # than inventing an open-ended-on-one-side case Deal never had.
        starts_at = attrs["starts_at"] if "starts_at" in attrs else getattr(self.instance, "starts_at", None)
        ends_at = attrs["ends_at"] if "ends_at" in attrs else getattr(self.instance, "ends_at", None)
        if bool(starts_at) != bool(ends_at):
            raise serializers.ValidationError("Set both a start and end time for the visibility window, or leave both empty.")
        if starts_at and ends_at and starts_at >= ends_at:
            raise serializers.ValidationError({"ends_at": "End time must be after start time."})
        return attrs

    def validate_items(self, value):
        if not value:
            raise serializers.ValidationError("A bundle needs at least one item.")
        restaurant = self.context["restaurant"]
        menu_item_ids = [entry["menu_item_id"] for entry in value]
        available = MenuItem.objects.filter(pk__in=menu_item_ids, restaurant=restaurant)
        found_by_id = {item.id: item for item in available}
        missing = set(menu_item_ids) - set(found_by_id)
        if missing:
            raise serializers.ValidationError(f"Menu items not found on this restaurant: {sorted(missing)}")
        self._menu_items_by_id = found_by_id
        return value

    def create(self, validated_data):
        items_data = validated_data.pop("items")
        bundle = Bundle.objects.create(restaurant=self.context["restaurant"], **validated_data)
        self._save_items(bundle, items_data)
        return bundle

    def update(self, instance, validated_data):
        items_data = validated_data.pop("items", None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        if items_data is not None:
            instance.bundle_items.all().delete()
            self._save_items(instance, items_data)
        return instance

    def _save_items(self, bundle, items_data):
        BundleItem.objects.bulk_create(
            [
                BundleItem(bundle=bundle, menu_item=self._menu_items_by_id[entry["menu_item_id"]], quantity=entry["quantity"])
                for entry in items_data
            ]
        )


class DashboardAlertSettingsSerializer(serializers.ModelSerializer):
    """The restaurant's own missed-order escalation settings (see
    CLAUDE.md's "Missed-order escalation" section). Only alert_phone is
    writable; the model's E.164 validator runs here too. An empty string
    is a valid value and means "SMS escalation off"."""

    class Meta:
        model = Restaurant
        fields = ["alert_phone"]

    def to_internal_value(self, data):
        # Forgive inner spaces from a pasted number ("+49 151 2345 6789")
        # — the stored form is strict E.164. Normalized here, *before*
        # field validation, because DRF runs the model's E.164 validator
        # ahead of any validate_alert_phone() hook.
        value = data.get("alert_phone") if hasattr(data, "get") else None
        if isinstance(value, str):
            # Plain dict via .get() per key, never {**data}: a multipart
            # QueryDict would copy its internal per-key *lists* that way
            # (same family as the ListSerializer/QueryDict quirk in
            # CLAUDE.md's Bundle meals section).
            data = {key: data.get(key) for key in data}
            data["alert_phone"] = "".join(value.split())
            # Security audit L3: format alone isn't enough — escalation
            # SMS to a premium-rate or foreign number is toll fraud billed
            # to us. Same normalization + country allowlist + mobile-only
            # rule as student OTP (apps/students/phones.py), canonical E.164
            # stored. Blank still means "SMS escalation off".
            if data["alert_phone"]:
                try:
                    data["alert_phone"] = normalize_alert_phone(data["alert_phone"])
                except InvalidPhoneNumber as exc:
                    raise serializers.ValidationError({"alert_phone": [str(exc)]})
        return super().to_internal_value(data)


class DeliverySlotSerializer(serializers.ModelSerializer):
    """Dashboard read shape for a restaurant's own recurring slots. `time`
    is rendered as "HH:MM" (local wall-clock, see models.DeliverySlot)."""

    time = serializers.TimeField(format="%H:%M")

    class Meta:
        model = DeliverySlot
        fields = ["id", "time", "cutoff_minutes", "is_active"]


class DashboardDeliverySlotWriteSerializer(serializers.ModelSerializer):
    """Create/update for a restaurant's own slots (always partial on PATCH).
    The (restaurant, time) uniqueness is checked here with a readable
    message rather than surfacing as an IntegrityError 500 — `restaurant`
    isn't a client field (comes from context), so DRF's automatic
    UniqueTogetherValidator can't see it."""

    time = serializers.TimeField(input_formats=["%H:%M", "%H:%M:%S"])
    # Upper bound is a sanity cap (12h), not a business rule — a cutoff
    # longer than the slot horizon would just mean "never orderable".
    cutoff_minutes = serializers.IntegerField(min_value=0, max_value=720, required=False)

    class Meta:
        model = DeliverySlot
        fields = ["time", "cutoff_minutes", "is_active"]

    def validate_time(self, value):
        value = value.replace(second=0, microsecond=0)
        duplicates = DeliverySlot.objects.filter(restaurant=self.context["restaurant"], time=value)
        if self.instance is not None:
            duplicates = duplicates.exclude(pk=self.instance.pk)
        if duplicates.exists():
            raise serializers.ValidationError("You already have a delivery slot at that time.")
        return value


class SlotOccurrenceSerializer(serializers.Serializer):
    """Public, student-facing: one concrete orderable occurrence of a slot
    (see slots.upcoming_slot_occurrences). The student app echoes
    slot_id + scheduled_for back at checkout, where both are re-validated."""

    slot_id = serializers.IntegerField(source="slot.id")
    scheduled_for = serializers.DateTimeField()
    cutoff_at = serializers.DateTimeField()
