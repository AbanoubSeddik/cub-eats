from rest_framework import serializers

from .models import MenuItem, Restaurant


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


class RestaurantMenuSerializer(serializers.ModelSerializer):
    image_url = serializers.SerializerMethodField()
    menu_items = serializers.SerializerMethodField()

    class Meta:
        model = Restaurant
        fields = ["id", "name", "image_url", "is_active", "menu_items"]

    def get_image_url(self, restaurant):
        return resolve_image_url(self.context.get("request"), restaurant.image, restaurant.image_url)

    def get_menu_items(self, restaurant):
        available = restaurant.menu_items.filter(is_available=True)
        # context passed through so nested MenuItemSerializer.get_image_url
        # also sees `request` — otherwise every menu item's uploaded image
        # would silently fall back to a relative (broken, cross-origin) URL.
        return MenuItemSerializer(available, many=True, context=self.context).data
