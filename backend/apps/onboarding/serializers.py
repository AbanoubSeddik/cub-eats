from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from PIL import Image
from rest_framework import serializers

from apps.restaurants.models import Restaurant
from apps.restaurants.serializers import resolve_image_url
from apps.students.phones import InvalidPhoneNumber, normalize_alert_phone

from .services import name_is_taken

ALLOWED_IMAGE_FORMATS = {"JPEG", "PNG", "WEBP"}


def validate_restaurant_image(image):
    """Restaurant photo upload rules for the wizard. Runs whatever validators
    the model's `Restaurant.image` field declares (so a project-wide upload
    rule added there applies here automatically), plus a size cap and a
    format allowlist. DRF's ImageField has already made Pillow open the
    file, so a non-image is rejected before this."""
    try:
        Restaurant._meta.get_field("image").run_validators(image)
    except DjangoValidationError as exc:
        raise serializers.ValidationError(exc.messages)
    if image.size > settings.ONBOARDING_MAX_IMAGE_BYTES:
        raise serializers.ValidationError(
            f"Photo is too large (max {settings.ONBOARDING_MAX_IMAGE_BYTES // (1024 * 1024)} MB)."
        )
    try:
        image.seek(0)
        with Image.open(image) as img:
            fmt = img.format
    except Exception:
        raise serializers.ValidationError("Upload a JPEG, PNG or WebP photo.")
    finally:
        image.seek(0)
    if fmt not in ALLOWED_IMAGE_FORMATS:
        raise serializers.ValidationError("Upload a JPEG, PNG or WebP photo.")
    return image


def clean_alert_phone(value):
    """Same rules as the Manage tab's alert phone (DashboardAlertSettingsSerializer):
    inner spaces forgiven, then the toll-fraud-safe normalization (DE
    mobile only by default, international format, canonical E.164).
    Blank = SMS escalation off."""
    value = "".join((value or "").split())
    if not value:
        return ""
    try:
        return normalize_alert_phone(value)
    except InvalidPhoneNumber as exc:
        raise serializers.ValidationError(str(exc))


class RestaurantProfileFieldsMixin(serializers.Serializer):
    name = serializers.CharField(max_length=150, trim_whitespace=True)
    description = serializers.CharField(max_length=200, required=False, allow_blank=True, trim_whitespace=True)
    image = serializers.ImageField(required=False, allow_null=True)

    def validate_image(self, value):
        return validate_restaurant_image(value) if value else value


class InviteCheckSerializer(serializers.Serializer):
    invite = serializers.CharField(max_length=100)


class RedeemInviteSerializer(RestaurantProfileFieldsMixin):
    invite = serializers.CharField(max_length=100)
    is_active = serializers.BooleanField(required=False, default=True)
    alert_phone = serializers.CharField(max_length=40, required=False, allow_blank=True)

    def validate_name(self, value):
        # Checked again under the invite lock in services.redeem_invite();
        # this early check just gives the field error without touching the
        # invite. Names are public (student restaurant list), so no oracle.
        if name_is_taken(value):
            raise serializers.ValidationError("A restaurant with this name already exists.")
        return value

    def validate_alert_phone(self, value):
        return clean_alert_phone(value)


class ProfileUpdateSerializer(RestaurantProfileFieldsMixin):
    """PATCH /api/onboarding/me/profile/ — revisit wizard step 1 after the
    invite has been redeemed (name, description, photo). Open/closed and the
    alert phone keep their existing endpoints."""

    def validate_name(self, value):
        if name_is_taken(value, exclude_pk=self.instance.pk):
            raise serializers.ValidationError("A restaurant with this name already exists.")
        return value

    def update(self, instance, validated_data):
        fields = []
        for key in ("name", "description"):
            if key in validated_data:
                setattr(instance, key, validated_data[key])
                fields.append(key)
        if "image" in validated_data:
            instance.image = validated_data["image"] or None
            fields.append("image")
        if fields:
            instance.save(update_fields=fields)
        return instance


def restaurant_summary(restaurant, request):
    return {
        "id": restaurant.id,
        "name": restaurant.name,
        "slug": restaurant.slug,
        "description": restaurant.description,
        "is_active": restaurant.is_active,
        "image_url": resolve_image_url(request, restaurant.image, restaurant.image_url),
        "alert_phone": restaurant.alert_phone,
    }
