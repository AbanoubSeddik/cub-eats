from django.utils import timezone
from rest_framework import serializers

from .models import Deal, DiscountType, Driver, MenuItem, Restaurant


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
    full edit-with-new-photo without any special-casing."""

    class Meta:
        model = MenuItem
        fields = ["name", "price", "is_available", "image"]


class MenuItemSerializer(serializers.ModelSerializer):
    image_url = serializers.SerializerMethodField()

    class Meta:
        model = MenuItem
        fields = ["id", "name", "price", "is_available", "image_url"]

    def get_image_url(self, menu_item):
        return resolve_image_url(self.context.get("request"), menu_item.image, menu_item.image_url)


class RestaurantListSerializer(serializers.ModelSerializer):
    image_url = serializers.SerializerMethodField()

    class Meta:
        model = Restaurant
        fields = ["id", "name", "image_url", "is_active"]

    def get_image_url(self, restaurant):
        return resolve_image_url(self.context.get("request"), restaurant.image, restaurant.image_url)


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
    active_deal = serializers.SerializerMethodField()

    class Meta:
        model = Restaurant
        fields = ["id", "name", "image_url", "is_active", "menu_items", "active_deal"]

    def get_image_url(self, restaurant):
        return resolve_image_url(self.context.get("request"), restaurant.image, restaurant.image_url)

    def get_menu_items(self, restaurant):
        available = restaurant.menu_items.filter(is_available=True)
        # context passed through so nested MenuItemSerializer.get_image_url
        # also sees `request` — otherwise every menu item's uploaded image
        # would silently fall back to a relative (broken, cross-origin) URL.
        return MenuItemSerializer(available, many=True, context=self.context).data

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
    """Full driver detail for the restaurant's own dashboard — includes the
    driver's magic-link token so staff can copy it to hand to the driver.
    Same "treat as a secret, only ever shown to the owning restaurant"
    posture as Restaurant.dashboard_token, which Django admin already
    exposes the same way (a readonly field visible for copying, never
    logged)."""

    class Meta:
        model = Driver
        fields = ["id", "name", "token", "is_active"]


class DriverWriteSerializer(serializers.ModelSerializer):
    """Create/update for a restaurant's own driver roster. `name` required
    on create, optional on update (view always passes partial=True for
    PATCH) — same pattern as DashboardMenuItemWriteSerializer."""

    class Meta:
        model = Driver
        fields = ["name", "is_active"]
