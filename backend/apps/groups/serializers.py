from django.conf import settings
from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers

from apps.locations.models import DropPoint
from apps.orders.serializers import (
    MAX_DB_ID,
    DropPointSummarySerializer,
    OrderItemInputSerializer,
    validate_drop_off,
    validate_slot_choice,
)
from apps.onboarding.visibility import listed_restaurants
from apps.restaurants.models import Bundle, MenuItem, Restaurant
from apps.restaurants.serializers import resolve_image_url

from .models import GroupStatus


def available_menu_items(restaurant_id):
    return MenuItem.objects.filter(restaurant_id=restaurant_id, is_available=True)


def available_bundles(restaurant_id, now=None):
    """Same visibility rules as the public menu and order placement
    (is_available + optional time window) — a member can only add what a
    solo student could order right now."""
    now = now or timezone.now()
    return (
        Bundle.objects.filter(restaurant_id=restaurant_id, is_available=True)
        .filter(Q(starts_at__isnull=True) | Q(starts_at__lte=now))
        .filter(Q(ends_at__isnull=True) | Q(ends_at__gte=now))
    )


class GroupCreateSerializer(serializers.Serializer):
    """POST /api/groups/ — the host starts a group for one restaurant,
    with a drop-off (same exactly-one-of rules + geofence as an order) and
    an optional delivery slot. `items` optionally seeds the cart with the
    host's own lines (e.g. carried over from their solo cart)."""

    restaurant_id = serializers.IntegerField(min_value=1, max_value=MAX_DB_ID)
    drop_point_id = serializers.IntegerField(required=False, allow_null=True, default=None, min_value=1, max_value=MAX_DB_ID)
    custom_lat = serializers.FloatField(required=False, allow_null=True, default=None)
    custom_lng = serializers.FloatField(required=False, allow_null=True, default=None)
    custom_address = serializers.CharField(required=False, allow_blank=True, allow_null=True, default="", max_length=255)
    delivery_slot_id = serializers.IntegerField(required=False, allow_null=True, default=None, min_value=1, max_value=MAX_DB_ID)
    scheduled_for = serializers.DateTimeField(required=False, allow_null=True, default=None)
    items = OrderItemInputSerializer(many=True, required=False, default=list, max_length=settings.GROUP_MAX_CART_LINES)

    def validate_restaurant_id(self, value):
        try:
            self._restaurant = listed_restaurants().get(pk=value, is_active=True)
        except Restaurant.DoesNotExist:
            raise serializers.ValidationError("Restaurant not found or not currently accepting orders")
        return value

    def validate_drop_point_id(self, value):
        if value is not None and not DropPoint.objects.filter(pk=value).exists():
            raise serializers.ValidationError("Drop point not found")
        return value

    def validate(self, attrs):
        validate_drop_off(attrs)
        validate_slot_choice(attrs, self._restaurant.id)
        attrs["restaurant"] = self._restaurant
        attrs["resolved_items"] = [resolve_cart_line_input(self._restaurant.id, entry) for entry in attrs["items"]]
        return attrs


class GroupUpdateSerializer(serializers.Serializer):
    """PATCH /api/groups/<code>/ (host only) — change the proposed delivery
    slot. Both null = ASAP."""

    delivery_slot_id = serializers.IntegerField(allow_null=True, min_value=1, max_value=MAX_DB_ID)
    scheduled_for = serializers.DateTimeField(allow_null=True)

    def validate(self, attrs):
        return validate_slot_choice(attrs, self.context["group"].restaurant_id)


def resolve_cart_line_input(restaurant_id, entry):
    """Validated OrderItemInputSerializer entry → (sellable, quantity,
    notes) for this restaurant, or ValidationError. Availability is
    checked here for fast feedback, and again — authoritatively — at
    checkout through the normal OrderCreateSerializer."""
    if entry.get("bundle_id") is not None:
        sellable = available_bundles(restaurant_id).filter(pk=entry["bundle_id"]).first()
    else:
        sellable = available_menu_items(restaurant_id).filter(pk=entry["menu_item_id"]).first()
    if sellable is None:
        raise serializers.ValidationError("That item isn't available from this restaurant right now.")
    return sellable, entry["quantity"], (entry.get("notes") or "").strip()[:200]


class CartLineAddSerializer(OrderItemInputSerializer):
    def validate(self, attrs):
        attrs = super().validate(attrs)
        group = self.context["group"]
        attrs["resolved"] = resolve_cart_line_input(group.restaurant_id, attrs)
        return attrs


class CartLineUpdateSerializer(serializers.Serializer):
    """PATCH a member's own line. quantity 0 deletes the line."""

    quantity = serializers.IntegerField(min_value=0, max_value=settings.GROUP_MAX_LINE_QUANTITY, required=False)
    notes = serializers.CharField(required=False, allow_blank=True, max_length=200)


class GroupCheckoutSerializer(serializers.Serializer):
    """POST /api/groups/<code>/checkout/ — only what the host chooses at
    payment time. Restaurant, drop-off and items come from the group
    itself, never from the client. Deliberately the same field names as
    the solo order payload (payment_method/payment_intent_id/slot), so
    the student app's checkout step is shared between the two."""

    payment_method = serializers.CharField(max_length=20)
    payment_intent_id = serializers.CharField(required=False, allow_blank=True, allow_null=True, default=None, max_length=255)
    delivery_slot_id = serializers.IntegerField(required=False, allow_null=True, default=None, min_value=1, max_value=MAX_DB_ID)
    scheduled_for = serializers.DateTimeField(required=False, allow_null=True, default=None)
    source = serializers.CharField(required=False, allow_blank=True, allow_null=True, default="", max_length=20)


class GroupPaymentIntentSerializer(serializers.Serializer):
    mode = serializers.ChoiceField(choices=["service_fee", "pay_now"], default="service_fee")


# ---- Read shapes --------------------------------------------------------
#
# Built as plain dicts by group_state() rather than nested ModelSerializers
# — the same state dict is sent both as the REST response and as the WS
# broadcast payload, so it must not depend on who is asking. Viewer-
# specific bits (`me`) are added only by the REST view.
#
# Never includes a phone number: members are shown by display name only
# (GroupMember.display_name), and the host's number reaches the restaurant
# through the resulting Order exactly as for a solo order.


def _line_state(line, now):
    sellable = line.sellable
    if line.bundle_id:
        bundle = line.bundle
        available = bundle.is_available and (bundle.starts_at is None or bundle.starts_at <= now) and (
            bundle.ends_at is None or bundle.ends_at >= now
        )
        constituents = [{"name": bi.menu_item.name, "quantity": bi.quantity} for bi in bundle.bundle_items.all()]
    else:
        available = line.menu_item.is_available
        constituents = []
    return {
        "id": line.id,
        "member_id": line.member_id,
        "kind": "bundle" if line.bundle_id else "menu_item",
        "menu_item_id": line.menu_item_id,
        "bundle_id": line.bundle_id,
        "name": sellable.name,
        "unit_price": str(sellable.price),
        "quantity": line.quantity,
        "line_total": str(sellable.price * line.quantity),
        "notes": line.notes,
        "bundle_items": constituents,
        # False if the restaurant made it unavailable after it was added —
        # the UI flags it and checkout would reject it server-side anyway.
        "available": available,
    }


def group_state(group, *, request=None):
    from decimal import Decimal

    from django.conf import settings

    from .services import expires_at

    now = timezone.now()
    members = list(group.members.select_related("student"))
    lines = list(
        group.cart_items.select_related("menu_item", "bundle").prefetch_related("bundle__bundle_items__menu_item")
    )
    line_states = [_line_state(line, now) for line in lines]
    subtotals = []
    for member in members:
        own = [ls for ls in line_states if ls["member_id"] == member.id]
        subtotals.append({
            "member_id": member.id,
            "display_name": member.display_name,
            "item_count": sum(ls["quantity"] for ls in own),
            "amount": str(sum((Decimal(ls["line_total"]) for ls in own), Decimal("0.00"))),
        })
    host_member = next((m for m in members if m.student_id == group.host_id), None)
    restaurant = group.restaurant
    return {
        "code": group.code,
        "status": group.status,
        "restaurant": {
            "id": restaurant.id,
            "name": restaurant.name,
            "is_active": restaurant.is_active,
            "image_url": resolve_image_url(request, restaurant.image, restaurant.image_url),
        },
        "drop_point": DropPointSummarySerializer(group.drop_point).data if group.drop_point_id else None,
        "custom_lat": str(group.custom_lat) if group.custom_lat is not None else None,
        "custom_lng": str(group.custom_lng) if group.custom_lng is not None else None,
        "custom_address": group.custom_address or None,
        "delivery_slot_id": group.delivery_slot_id,
        "scheduled_for": group.scheduled_for.isoformat() if group.scheduled_for else None,
        "host_member_id": host_member.id if host_member else None,
        "members": [{"id": m.id, "display_name": m.display_name, "is_host": m.student_id == group.host_id} for m in members],
        "max_members": settings.GROUP_MAX_MEMBERS,
        "lines": line_states,
        "subtotals": subtotals,
        "total": str(sum((Decimal(ls["line_total"]) for ls in line_states), Decimal("0.00"))),
        "order_id": group.order_id,
        "expires_at": expires_at(group).isoformat() if group.status in (GroupStatus.OPEN, GroupStatus.LOCKED) else None,
    }


def group_preview(group, *, joinable):
    """What a logged-in non-member holding the code sees before joining:
    enough to decide ("Alex invited you to order from X"), nothing from the
    cart, no phone numbers."""
    host = group.members.select_related("student").filter(student_id=group.host_id).first()
    return {
        "code": group.code,
        "status": group.status,
        "is_member": False,
        "joinable": joinable,
        "restaurant": {"id": group.restaurant_id, "name": group.restaurant.name},
        "host_name": host.display_name if host else None,
        "member_count": group.members.count(),
        "scheduled_for": group.scheduled_for.isoformat() if group.scheduled_for else None,
    }
