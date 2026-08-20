from rest_framework import serializers

from apps.locations.models import DropPoint
from apps.restaurants.models import MenuItem, Restaurant
from apps.restaurants.serializers import resolve_image_url

from .models import Order, OrderItem, PaymentMethod


class OrderItemInputSerializer(serializers.Serializer):
    menu_item_id = serializers.IntegerField()
    quantity = serializers.IntegerField(min_value=1)
    notes = serializers.CharField(required=False, allow_blank=True, allow_null=True, default="")


class OrderCreateSerializer(serializers.Serializer):
    # No student field: the view resolves the student from the
    # authenticated request (StudentTokenAuthentication) instead of trusting
    # a client-supplied phone number.
    restaurant_id = serializers.IntegerField()
    drop_point_id = serializers.IntegerField()
    payment_method = serializers.ChoiceField(choices=PaymentMethod.choices)
    # Optional: absent/blank when the service fee is fully covered by a
    # referral credit instead of charged via Stripe — see PlaceOrderView,
    # which decides this server-side from the student's own credit balance,
    # never from a client-supplied flag.
    payment_intent_id = serializers.CharField(required=False, allow_blank=True, allow_null=True, default=None)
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


class RushHourAlertSerializer(serializers.Serializer):
    # Optional — a restaurant can send just the default nudge with no
    # customization at all (see RushHourAlertView).
    message = serializers.CharField(required=False, allow_blank=True, max_length=200, default="")


class OrderItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderItem
        fields = ["name", "price", "quantity", "notes"]


class DropPointSummarySerializer(serializers.ModelSerializer):
    college_name = serializers.CharField(source="college.name")

    class Meta:
        model = DropPoint
        # lat/lng added for Driver flow Stage 4 — the student tracking
        # screen's live map needs the drop-off point's real coordinates to
        # plot its fixed marker. Harmless to include everywhere this
        # serializer is already used (order history, the dashboard) — these
        # are static, already-public campus coordinates (the same ones the
        # location picker shows), not sensitive.
        fields = ["id", "college_name", "block_label", "lat", "lng"]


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
            "refund_status",
            "deal_title",
            "discount_amount",
            "items",
            "placed_at",
            "confirmed_at",
            "out_for_delivery_at",
            "delivered_at",
            "refused_at",
            "cancelled_at",
            "expired_at",
        ]


class OrderHistoryItemSerializer(serializers.ModelSerializer):
    # The raw FK column (not a traversal into the related MenuItem), so this
    # is always present even when SET_NULL has cleared the relation — the
    # reorder flow uses it to look up the item in the restaurant's *current*
    # menu, since name/price/quantity here are the historical snapshot, not
    # live data.
    menu_item_id = serializers.IntegerField(allow_null=True)

    class Meta:
        model = OrderItem
        fields = ["menu_item_id", "name", "price", "quantity", "notes"]


class OrderHistorySerializer(serializers.ModelSerializer):
    """GET /api/orders/mine/ — a student's own past orders, for the
    history/reorder screen. Includes restaurant identity (name/image/
    is_active) since the history list needs to render and offer reorder
    without a second round-trip per order."""

    items = OrderHistoryItemSerializer(many=True, read_only=True)
    drop_point = DropPointSummarySerializer(read_only=True)
    restaurant_name = serializers.CharField(source="restaurant.name", read_only=True)
    restaurant_image_url = serializers.SerializerMethodField()
    restaurant_is_active = serializers.BooleanField(source="restaurant.is_active", read_only=True)

    def get_restaurant_image_url(self, order):
        return resolve_image_url(self.context.get("request"), order.restaurant.image, order.restaurant.image_url)

    class Meta:
        model = Order
        fields = [
            "id",
            "order_number",
            "restaurant_id",
            "restaurant_name",
            "restaurant_image_url",
            "restaurant_is_active",
            "drop_point",
            "status",
            "payment_method",
            "service_fee_amount",
            "deal_title",
            "discount_amount",
            "items",
            "placed_at",
        ]


class OrderDashboardSerializer(OrderDetailSerializer):
    """Adds the student's phone number for restaurant staff to call on
    arrival — the same "driver calls the student" step from the original
    WhatsApp flow (see CLAUDE.md background). Deliberately a separate
    serializer from OrderDetailSerializer rather than adding the field
    there: OrderDetailView (GET /api/orders/<id>/) is AllowAny with no
    ownership check, used for the student's own polling fallback — adding
    the phone number to that shared serializer would leak it to anyone who
    guesses a (sequential, easily-enumerable) order id. Only the
    dashboard-token-authenticated views below use this one."""

    student_phone_number = serializers.CharField(source="student.phone_number", read_only=True)
    # SerializerMethodField rather than source="driver.name" — a plain
    # CharField with a dotted source raises AttributeError serializing an
    # unassigned order (driver is None), it doesn't just come back null.
    driver_id = serializers.IntegerField(read_only=True)
    driver_name = serializers.SerializerMethodField()

    def get_driver_name(self, order):
        return order.driver.name if order.driver_id else None

    class Meta(OrderDetailSerializer.Meta):
        fields = OrderDetailSerializer.Meta.fields + ["student_phone_number", "driver_id", "driver_name"]


class DriverDropPointSerializer(serializers.ModelSerializer):
    """Same DropPoint fields as DropPointSummarySerializer, plus the
    college's id/name/primary_color — the driver app groups, color-codes,
    and sorts by college+block (see CLAUDE.md's Driver flow Stage 3), and
    reuses College.primary_color rather than inventing a new palette.
    secondary_color exists on the model (Nordmetall has one) but isn't
    surfaced here: every other existing usage site (the location picker,
    the campus map markers) only ever renders primary_color too — matched
    that real precedent instead of inventing a two-tone treatment nothing
    else in the app has."""

    college_id = serializers.IntegerField(source="college.id")
    college_name = serializers.CharField(source="college.name")
    college_primary_color = serializers.CharField(source="college.primary_color")

    class Meta:
        model = DropPoint
        fields = ["id", "college_id", "college_name", "college_primary_color", "block_label"]


class DriverOrderSerializer(serializers.ModelSerializer):
    """A driver's own view of one of their currently out_for_delivery
    orders. Deliberately separate from OrderDashboardSerializer (the
    restaurant's view) — a driver doesn't need deal/discount/driver-
    assignment fields, and the student's phone number is exposed here
    scoped to only the driver actually assigned to the order (see
    DriverMyOrdersView/DriverMarkDeliveredView's driver=request.user
    filtering), same not-leaked-beyond-who-needs-it posture as
    OrderDashboardSerializer's own phone exposure to restaurants."""

    items = OrderItemSerializer(many=True, read_only=True)
    drop_point = DriverDropPointSerializer(read_only=True)
    student_phone_number = serializers.CharField(source="student.phone_number", read_only=True)

    class Meta:
        model = Order
        fields = ["id", "order_number", "status", "payment_method", "drop_point", "items", "student_phone_number"]


class DriverLocationSerializer(serializers.Serializer):
    """POST /api/driver/location/ input — plain Serializer, not tied to
    the Driver model directly, since this is deliberately lightweight (see
    DriverLocationView): just enough validation to reject garbage before
    services.update_driver_location() decides whether it's even worth
    storing."""

    lat = serializers.DecimalField(max_digits=9, decimal_places=6)
    lng = serializers.DecimalField(max_digits=9, decimal_places=6)
