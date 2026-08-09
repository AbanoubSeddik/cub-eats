from rest_framework import serializers

from apps.locations.models import DropPoint
from apps.restaurants.models import MenuItem, Restaurant

from .models import Order, OrderItem, PaymentMethod


class OrderItemInputSerializer(serializers.Serializer):
    menu_item_id = serializers.IntegerField()
    quantity = serializers.IntegerField(min_value=1)


class OrderCreateSerializer(serializers.Serializer):
    # No student field: the view resolves the student from the
    # authenticated request (StudentTokenAuthentication) instead of trusting
    # a client-supplied phone number.
    restaurant_id = serializers.IntegerField()
    drop_point_id = serializers.IntegerField()
    payment_method = serializers.ChoiceField(choices=PaymentMethod.choices)
    payment_intent_id = serializers.CharField()
    items = OrderItemInputSerializer(many=True, allow_empty=False)

    def validate_restaurant_id(self, value):
        try:
            self._restaurant = Restaurant.objects.get(pk=value, is_active=True)
        except Restaurant.DoesNotExist:
            raise serializers.ValidationError("Restaurant not found or not currently accepting orders")
        return value

    def validate_drop_point_id(self, value):
        if not DropPoint.objects.filter(pk=value).exists():
            raise serializers.ValidationError("Drop point not found")
        return value

    def validate_items(self, value):
        restaurant_id = self.initial_data.get("restaurant_id")
        menu_item_ids = [entry["menu_item_id"] for entry in value]
        available = MenuItem.objects.filter(pk__in=menu_item_ids, restaurant_id=restaurant_id, is_available=True)
        found_by_id = {menu_item.id: menu_item for menu_item in available}

        missing = set(menu_item_ids) - set(found_by_id)
        if missing:
            raise serializers.ValidationError(f"Menu items not available from this restaurant: {sorted(missing)}")

        self._menu_items_by_id = found_by_id
        return value


class OrderRefuseSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class OrderItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderItem
        fields = ["name", "price", "quantity"]


class DropPointSummarySerializer(serializers.ModelSerializer):
    college_name = serializers.CharField(source="college.name")

    class Meta:
        model = DropPoint
        fields = ["id", "college_name", "block_label"]


class OrderDetailSerializer(serializers.ModelSerializer):
    items = OrderItemSerializer(many=True, read_only=True)
    drop_point = DropPointSummarySerializer(read_only=True)

    class Meta:
        model = Order
        fields = [
            "id",
            "order_number",
            "restaurant_id",
            "drop_point",
            "status",
            "payment_method",
            "service_fee_amount",
            "items",
            "placed_at",
            "confirmed_at",
            "out_for_delivery_at",
            "refused_at",
        ]
