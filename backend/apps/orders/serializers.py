import decimal
import math

from django.conf import settings
from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers

from apps.locations.geo import haversine_km
from apps.locations.models import DropPoint
from apps.onboarding.visibility import listed_restaurants
from apps.restaurants.models import PREP_MINUTES_MAX, PREP_MINUTES_MIN, Bundle, MenuItem, Restaurant
from apps.restaurants.serializers import resolve_image_url
from apps.restaurants.slots import SlotUnavailableError, resolve_slot_occurrence

from .eta import estimated_delivery_at
from .models import Order, OrderItem, OrderSource, PaymentMethod
from .totals import amount_to_collect, food_net


# Upper bound for every client-supplied primary key (BigAutoField range) —
# an out-of-range id is a clean 400, never a database error.
MAX_DB_ID = 2**63 - 1


def validate_coordinates(lat, lng):
    """Finite and on the globe — FloatField happily parses "NaN"/"Infinity"
    (and NaN slips past the geofence: `NaN > 15` is False, then the save
    500s). Raises ValidationError."""
    for name, value, limit in (("custom_lat", lat, 90), ("custom_lng", lng, 180)):
        if not math.isfinite(value) or not -limit <= value <= limit:
            raise serializers.ValidationError({name: "Invalid coordinate."})


def validate_drop_off(attrs):
    """Exactly-one-of drop_point_id / (custom_lat, custom_lng), rounding
    and the authoritative geofence check — shared by OrderCreateSerializer
    and the group-order create serializer (apps.groups), so a group's
    drop-off is held to exactly the same rules as an order's. Mutates and
    returns `attrs`; raises ValidationError."""
    has_drop_point = attrs.get("drop_point_id") is not None
    has_custom = attrs.get("custom_lat") is not None and attrs.get("custom_lng") is not None
    if has_drop_point == has_custom:  # both set, or neither
        raise serializers.ValidationError(
            "Specify exactly one of drop_point_id or a custom location (custom_lat and custom_lng)."
        )
    if has_custom:
        validate_coordinates(attrs["custom_lat"], attrs["custom_lng"])
        # Round to the model's actual stored precision (6 places) here,
        # once, rather than at every downstream read site — see
        # OrderCreateSerializer's custom_lat comment for why input parsing (FloatField)
        # imposes no precision limit of its own. str() first, not
        # Decimal(float) directly — the latter converts the float's
        # exact (and irrelevantly noisy) binary representation, e.g.
        # Decimal(53.0831456) == Decimal('53.08314559999999...'), which
        # would round differently than the human-readable value the
        # coordinate actually represents.
        quantum = decimal.Decimal("0.000001")
        attrs["custom_lat"] = decimal.Decimal(str(attrs["custom_lat"])).quantize(quantum, rounding=decimal.ROUND_HALF_UP)
        attrs["custom_lng"] = decimal.Decimal(str(attrs["custom_lng"])).quantize(quantum, rounding=decimal.ROUND_HALF_UP)

        # Authoritative geofence check — never trust the client's own
        # distance math (lib/geo.ts), same "server re-verifies, client
        # is only immediate UX feedback" posture as Stripe amount
        # verification elsewhere in this codebase.
        distance_km = haversine_km(
            (attrs["custom_lat"], attrs["custom_lng"]), (settings.CAMPUS_CENTER_LAT, settings.CAMPUS_CENTER_LNG),
        )
        if distance_km > settings.MAX_CUSTOM_LOCATION_DISTANCE_KM:
            raise serializers.ValidationError(
                {"custom_lat": f"That location is {distance_km:.1f} km from campus — must be within "
                                f"{settings.MAX_CUSTOM_LOCATION_DISTANCE_KM:.0f} km."}
            )
    return attrs


def validate_slot_choice(attrs, restaurant_id):
    """delivery_slot_id + scheduled_for: both null (ASAP) or both set and a
    real, currently-orderable occurrence of one of this restaurant's
    active slots (restaurants.slots.resolve_slot_occurrence). On success
    sets attrs["delivery_slot"] (the DeliverySlot or None) and replaces
    attrs["scheduled_for"] with the server's canonical occurrence datetime
    — the value that gets snapshotted, never the raw client string.
    Shared by order placement and group orders."""
    attrs["delivery_slot"] = None
    if (attrs.get("delivery_slot_id") is None) != (attrs.get("scheduled_for") is None):
        raise serializers.ValidationError(
            {"delivery_slot_id": "Specify both delivery_slot_id and scheduled_for, or neither (ASAP)."}
        )
    if attrs.get("delivery_slot_id") is not None:
        try:
            occurrence = resolve_slot_occurrence(
                restaurant_id=restaurant_id, slot_id=attrs["delivery_slot_id"], scheduled_for=attrs["scheduled_for"],
            )
        except SlotUnavailableError as exc:
            raise serializers.ValidationError({"delivery_slot_id": str(exc)})
        attrs["delivery_slot"] = occurrence.slot
        attrs["scheduled_for"] = occurrence.scheduled_for
    return attrs


class OrderItemInputSerializer(serializers.Serializer):
    # Exactly one of the two must be set — a line is either a plain menu
    # item or a bundle (a bundle is one sellable unit, never a detection
    # layer over its own constituents — see models.OrderItem's docstring),
    # never both and never neither.
    menu_item_id = serializers.IntegerField(required=False, allow_null=True, default=None, min_value=1, max_value=MAX_DB_ID)
    bundle_id = serializers.IntegerField(required=False, allow_null=True, default=None, min_value=1, max_value=MAX_DB_ID)
    # Bounded (security hardening M1): an unbounded quantity 500'd on save
    # (integer out of range) — after the payment had been verified.
    quantity = serializers.IntegerField(min_value=1, max_value=settings.ORDER_MAX_LINE_QUANTITY)
    notes = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, default="", max_length=settings.ORDER_NOTES_MAX_LENGTH,
    )

    def validate(self, attrs):
        if (attrs.get("menu_item_id") is None) == (attrs.get("bundle_id") is None):
            raise serializers.ValidationError("Each line must specify exactly one of menu_item_id or bundle_id.")
        return attrs


class OrderCreateSerializer(serializers.Serializer):
    # No student field: the view resolves the student from the
    # authenticated request (StudentTokenAuthentication) instead of trusting
    # a client-supplied phone number.
    restaurant_id = serializers.IntegerField(min_value=1, max_value=MAX_DB_ID)
    # Exactly one of drop_point_id OR (custom_lat + custom_lng) must be
    # given — see validate() below. custom_address is optional even when a
    # custom location is used (a bare pin-drop with no reverse-geocoded
    # label yet is still a valid, if less friendly, order).
    drop_point_id = serializers.IntegerField(required=False, allow_null=True, default=None, min_value=1, max_value=MAX_DB_ID)
    # FloatField, not DecimalField — real bug caught live, twice. First:
    # Photon routinely returns 7 decimal places (e.g. 53.0831456), and DRF's
    # DecimalField.validate_precision() unconditionally *rejects* (its
    # `rounding` param only affects a later quantize step that never runs
    # once validate_precision has already failed) rather than rounding
    # excess precision. That was "fixed" by widening to max_digits=11,
    # decimal_places=8 — which covered Photon's ~7 decimal places but not
    # a raw Leaflet pin-drop coordinate (Marker.getLatLng(), a genuine IEEE
    # float with 15+ significant digits once stringified, e.g.
    # 53.083145612345678) — that still blew past max_digits=11 and got
    # hard-rejected with "Ensure that there are no more than 11 digits in
    # total.", discovered live *after* the student's Stripe payment had
    # already succeeded (see CheckoutScreen/PaymentStep). Any fixed
    # max_digits ceiling is fragile against whatever coordinate source
    # shows up next, so FloatField — no digit-count validation of any
    # kind — sidesteps the whole class of bug; validate() below converts
    # to Decimal and rounds down to the model's real 6-place storage
    # precision itself, same as before. Finite + in range: see
    # validate_coordinates (NaN used to bypass the geofence).
    custom_lat = serializers.FloatField(required=False, allow_null=True, default=None)
    custom_lng = serializers.FloatField(required=False, allow_null=True, default=None)
    custom_address = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, default="", max_length=settings.ORDER_ADDRESS_MAX_LENGTH,
    )
    payment_method = serializers.ChoiceField(choices=PaymentMethod.choices)
    # Optional: absent/blank when the service fee is fully covered by a
    # referral credit instead of charged via Stripe — see PlaceOrderView,
    # which decides this server-side from the student's own credit balance,
    # never from a client-supplied flag.
    payment_intent_id = serializers.CharField(required=False, allow_blank=True, allow_null=True, default=None, max_length=255)
    items = OrderItemInputSerializer(many=True, allow_empty=False, max_length=settings.ORDER_MAX_LINES)
    # Batched delivery slot (see restaurants.models.DeliverySlot) — both
    # absent/null = ASAP (the default, unchanged behaviour), or both set:
    # the slot id plus the specific occurrence the student picked from
    # GET /api/restaurants/<id>/slots/. Re-validated in validate() below
    # (belongs to this restaurant, active, not past cutoff, today/tomorrow)
    # — never trusted just because the client was offered it a minute ago.
    delivery_slot_id = serializers.IntegerField(required=False, allow_null=True, default=None, min_value=1, max_value=MAX_DB_ID)
    scheduled_for = serializers.DateTimeField(required=False, allow_null=True, default=None)
    # Attribution tag (OrderSource) — see validate_source.
    source = serializers.CharField(required=False, allow_blank=True, allow_null=True, default="", max_length=20)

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
        return attrs

    def validate_items(self, value):
        self._menu_items_by_id, self._bundles_by_id = resolve_sellables(self.initial_data.get("restaurant_id"), value)
        return value

    def validate_source(self, value):
        # Attribution only (e.g. "wa" from the WhatsApp share link, read
        # from sessionStorage at checkout) — an unknown/garbage value is
        # dropped rather than failing an otherwise-valid order.
        return value if value in OrderSource.values else ""


def resolve_sellables(restaurant_id, entries):
    """Validated item lines → ({menu_item_id: MenuItem}, {bundle_id: Bundle})
    of what's currently orderable from `restaurant_id`. Shared by order
    placement and "Pay now" PaymentIntent creation (which has to price the
    exact same cart before the order exists). Raises ValidationError if any
    line isn't available."""
    menu_item_ids = [entry["menu_item_id"] for entry in entries if entry.get("menu_item_id") is not None]
    bundle_ids = [entry["bundle_id"] for entry in entries if entry.get("bundle_id") is not None]

    available_items = MenuItem.objects.filter(pk__in=menu_item_ids, restaurant_id=restaurant_id, is_available=True)
    found_items_by_id = {menu_item.id: menu_item for menu_item in available_items}
    missing_items = set(menu_item_ids) - set(found_items_by_id)

    # Same time-window re-check as the public menu endpoint (see
    # apps.restaurants.serializers.RestaurantMenuSerializer.get_bundles)
    # — never trust that a bundle_id reaching this endpoint was actually
    # visible when the client fetched the menu; a stale cart or a
    # crafted request could submit one from outside its window.
    now = timezone.now()
    available_bundles = (
        Bundle.objects.filter(pk__in=bundle_ids, restaurant_id=restaurant_id, is_available=True)
        .filter(Q(starts_at__isnull=True) | Q(starts_at__lte=now))
        .filter(Q(ends_at__isnull=True) | Q(ends_at__gte=now))
        .prefetch_related("bundle_items__menu_item")
    )
    found_bundles_by_id = {bundle.id: bundle for bundle in available_bundles}
    missing_bundles = set(bundle_ids) - set(found_bundles_by_id)

    if missing_items or missing_bundles:
        raise serializers.ValidationError(
            f"Not available from this restaurant — menu items: {sorted(missing_items)}, bundles: {sorted(missing_bundles)}"
        )
    return found_items_by_id, found_bundles_by_id


def sellable_lines(entries, menu_items_by_id, bundles_by_id):
    """(sellable, quantity) pairs for totals.price_cart from validated
    item entries + resolve_sellables' lookup tables."""
    return [
        (bundles_by_id[e["bundle_id"]] if e.get("bundle_id") is not None else menu_items_by_id[e["menu_item_id"]], e["quantity"])
        for e in entries
    ]


class PaymentIntentRequestSerializer(serializers.Serializer):
    """POST /api/payments/create-intent/ input. mode "service_fee" (cash/
    card on delivery: only the platform fee is authorized) needs just the
    restaurant; mode "pay_now" also needs the cart, which is priced
    server-side (never a client-supplied amount)."""

    mode = serializers.ChoiceField(choices=["service_fee", "pay_now"], default="service_fee")
    restaurant_id = serializers.IntegerField(min_value=1, max_value=MAX_DB_ID)
    items = OrderItemInputSerializer(many=True, required=False, max_length=settings.ORDER_MAX_LINES)

    def validate_restaurant_id(self, value):
        try:
            self._restaurant = listed_restaurants().get(pk=value, is_active=True)
        except Restaurant.DoesNotExist:
            raise serializers.ValidationError("Restaurant not found or not currently accepting orders")
        return value

    def validate(self, attrs):
        if attrs["mode"] == "pay_now":
            if not attrs.get("items"):
                raise serializers.ValidationError({"items": "The cart is required to pay now."})
            items_by_id, bundles_by_id = resolve_sellables(self._restaurant.id, attrs["items"])
            attrs["lines"] = sellable_lines(attrs["items"], items_by_id, bundles_by_id)
        attrs["restaurant"] = self._restaurant
        return attrs


class OrderAcceptSerializer(serializers.Serializer):
    """POST /api/orders/<id>/accept/ body — optional prep time. Absent or
    null = the restaurant's default_prep_minutes. A non-integer (true,
    "abc", 12.5) or out-of-range value is a 400, never a silent default."""

    prep_minutes = serializers.IntegerField(
        required=False, allow_null=True, min_value=PREP_MINUTES_MIN, max_value=PREP_MINUTES_MAX,
    )


class PrepSettingsSerializer(serializers.Serializer):
    """PATCH /api/dashboard/prep-settings/ body."""

    default_prep_minutes = serializers.IntegerField(min_value=PREP_MINUTES_MIN, max_value=PREP_MINUTES_MAX)


class ReadyTimeAdjustSerializer(serializers.Serializer):
    """POST /api/orders/<id>/ready-time/ body."""

    action = serializers.ChoiceField(choices=["delay", "ready_now"])
    minutes = serializers.IntegerField(required=False, default=10, min_value=1, max_value=60)


class EstimatedDeliveryMixin(serializers.Serializer):
    """`estimated_delivery_at` — derived on read (apps/orders/eta.py), next
    to the stored `ready_at`. Only mixed into serializers whose views are
    already scoped to the order's student/group members, its restaurant or
    its driver."""

    estimated_delivery_at = serializers.SerializerMethodField()

    def get_estimated_delivery_at(self, order):
        estimate = estimated_delivery_at(order)
        return serializers.DateTimeField().to_representation(estimate) if estimate else None


class OrderRefuseSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True, default="", max_length=500)


class OrderItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderItem
        fields = ["name", "price", "quantity", "notes", "is_bundle", "bundle_items_snapshot"]


class OrderItemWithContributorSerializer(OrderItemSerializer):
    """Adds the group-order contributor name ("for Alex") — restaurant and
    driver views only. Deliberately NOT on the base OrderItemSerializer:
    that one also backs the public, unauthenticated GET /api/orders/<id>/
    (sequential, enumerable ids), and students' names don't belong there —
    same reasoning as OrderDashboardSerializer's phone-number exposure."""

    class Meta(OrderItemSerializer.Meta):
        fields = OrderItemSerializer.Meta.fields + ["contributor_name"]


def group_summary(order):
    """{member_count, host_name} if this order came from a group order
    (apps.groups.GroupOrder.order is a OneToOne back to Order), else None.
    Reverse one-to-one access raises RelatedObjectDoesNotExist (an
    AttributeError subclass) when absent, hence getattr's default;
    apps.groups isn't imported here (it depends on this app, not the other
    way round)."""
    group = getattr(order, "group_order", None)
    if group is None:
        return None
    return {"member_count": group.members.count(), "host_name": order.student.name}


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


class OrderDetailSerializer(EstimatedDeliveryMixin, serializers.ModelSerializer):
    items = OrderItemSerializer(many=True, read_only=True)
    drop_point = DropPointSummarySerializer(read_only=True)
    # Just a boolean on this public endpoint — enough for the tracking
    # screen's "Group order" tag; who was in the group stays off it.
    is_group_order = serializers.SerializerMethodField()

    def get_is_group_order(self, order):
        return getattr(order, "group_order", None) is not None

    class Meta:
        model = Order
        fields = [
            "id",
            "order_number",
            "restaurant_id",
            "drop_point",
            "custom_lat",
            "custom_lng",
            "custom_address",
            "status",
            "payment_method",
            "service_fee_amount",
            "refund_status",
            # What was authorized/charged online and where it stands (see
            # models.PaymentStatus) — the tracking screen says "no money was
            # taken" for a released authorization. Amounts only, no Stripe
            # ids, on this public endpoint.
            "payment_status",
            "online_amount",
            "decline_message",
            "deal_title",
            "discount_amount",
            "items",
            "scheduled_for",
            "is_group_order",
            # Prep time & estimated arrival (see eta.py) — this serializer
            # only backs owner/group-member-scoped views (orders.access) and,
            # via OrderDashboardSerializer, the restaurant's own.
            "ready_at",
            "estimated_delivery_at",
            "placed_at",
            "confirmed_at",
            "out_for_delivery_at",
            "delivered_at",
            "refused_at",
            "cancelled_at",
            "expired_at",
        ]


class OrderHistoryItemSerializer(serializers.ModelSerializer):
    # The raw FK columns (not a traversal into the related MenuItem/Bundle),
    # so these are always present even when SET_NULL has cleared the
    # relation — the reorder flow uses menu_item_id to look up the item in
    # the restaurant's *current* menu, since name/price/quantity here are
    # the historical snapshot, not live data. bundle_id is exposed for the
    # same reason, though reorder doesn't currently re-resolve bundle lines
    # (see hooks/useReorder.ts) — a bundle line is skipped there today, same
    # "no longer available" treatment as a deleted menu item, rather than
    # silently flattening it into its constituent items.
    menu_item_id = serializers.IntegerField(allow_null=True)
    bundle_id = serializers.IntegerField(allow_null=True)

    class Meta:
        model = OrderItem
        fields = ["menu_item_id", "bundle_id", "name", "price", "quantity", "notes", "is_bundle", "bundle_items_snapshot"]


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
            "custom_address",
            "status",
            "payment_method",
            "service_fee_amount",
            "deal_title",
            "discount_amount",
            "items",
            "scheduled_for",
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
    # Plain CharField with a dotted source is safe here even though
    # Student.name is nullable — unlike driver_name below, `student` itself
    # is never null (every order has one), so the dotted lookup only ever
    # bottoms out at None, not an AttributeError on a None parent; DRF
    # serializes that as a plain JSON null, same as any other nullable
    # field. Null for a student who hasn't set one yet (existing students
    # from before this field existed, or one who skipped/hasn't reached the
    # signup name step) — see Student.name's docstring.
    student_name = serializers.CharField(source="student.name", read_only=True)
    # SerializerMethodField rather than source="driver.name" — a plain
    # CharField with a dotted source raises AttributeError serializing an
    # unassigned order (driver is None), it doesn't just come back null.
    driver_id = serializers.IntegerField(read_only=True)
    driver_name = serializers.SerializerMethodField()

    items = OrderItemWithContributorSerializer(many=True, read_only=True)
    group = serializers.SerializerMethodField()
    # Food net (what the restaurant is owed, after the deal) and what the
    # driver must collect at the door — 0.00 for a "Paid in app" order,
    # the food net again if its capture failed (see totals.amount_to_collect).
    food_net = serializers.SerializerMethodField()
    amount_to_collect = serializers.SerializerMethodField()

    def get_driver_name(self, order):
        return order.driver.name if order.driver_id else None

    def get_group(self, order):
        return group_summary(order)

    def get_food_net(self, order):
        return str(food_net(order))

    def get_amount_to_collect(self, order):
        return str(amount_to_collect(order))

    class Meta(OrderDetailSerializer.Meta):
        fields = OrderDetailSerializer.Meta.fields + [
            "student_phone_number", "student_name", "driver_id", "driver_name", "group", "food_net", "amount_to_collect",
            "source",
        ]


class DriverDropPointSerializer(serializers.ModelSerializer):
    """Same DropPoint fields as DropPointSummarySerializer, plus the
    college's id/name/primary_color — the driver app groups, color-codes,
    and sorts by college+block (see CLAUDE.md's Driver flow Stage 3), and
    reuses College.primary_color rather than inventing a new palette.
    secondary_color exists on the model (Nordmetall has one) but isn't
    surfaced here: every other existing usage site (the location picker,
    the campus map markers) only ever renders primary_color too — matched
    that real precedent instead of inventing a two-tone treatment nothing
    else in the app has.

    lat/lng added for the "Open in Google Maps" order-card button — same
    reasoning as DropPointSummarySerializer's own lat/lng addition for
    Driver flow Stage 4: these are static, already-public campus
    coordinates, harmless to include."""

    college_id = serializers.IntegerField(source="college.id")
    college_name = serializers.CharField(source="college.name")
    college_primary_color = serializers.CharField(source="college.primary_color")

    class Meta:
        model = DropPoint
        fields = ["id", "college_id", "college_name", "college_primary_color", "block_label", "lat", "lng"]


class DriverOrderSerializer(EstimatedDeliveryMixin, serializers.ModelSerializer):
    """A driver's own view of one of their currently out_for_delivery
    orders. Deliberately separate from OrderDashboardSerializer (the
    restaurant's view) — a driver doesn't need deal/discount/driver-
    assignment fields, and the student's phone number is exposed here
    scoped to only the driver actually assigned to the order (see
    DriverMyOrdersView/DriverMarkDeliveredView's driver=request.user
    filtering), same not-leaked-beyond-who-needs-it posture as
    OrderDashboardSerializer's own phone exposure to restaurants."""

    items = OrderItemWithContributorSerializer(many=True, read_only=True)
    drop_point = DriverDropPointSerializer(read_only=True)
    group = serializers.SerializerMethodField()
    student_phone_number = serializers.CharField(source="student.phone_number", read_only=True)
    # Null for a student who hasn't set one yet — see Student.name's
    # docstring. Same dotted-source safety as OrderDashboardSerializer's
    # own student_name field above (student itself is never null).
    student_name = serializers.CharField(source="student.name", read_only=True)
    # The driver must know whether to collect money at all: 0.00 = paid in
    # the app, don't ask for money (see totals.amount_to_collect).
    amount_to_collect = serializers.SerializerMethodField()

    def get_group(self, order):
        return group_summary(order)

    def get_amount_to_collect(self, order):
        return str(amount_to_collect(order))

    class Meta:
        model = Order
        fields = [
            "id", "order_number", "status", "payment_method", "payment_status", "amount_to_collect", "drop_point",
            "custom_lat", "custom_lng", "custom_address", "items",
            "student_phone_number", "student_name", "scheduled_for", "group", "ready_at", "estimated_delivery_at",
        ]


class DriverUpcomingOrderSerializer(serializers.ModelSerializer):
    """GET /api/driver/upcoming/ — confirmed orders already assigned to this
    driver but not dispatched yet, so the driver knows when to come to the
    restaurant. Deliberately minimal (no phone, no address, no items): until
    dispatch the driver only needs "which order, ready when, going roughly
    where"."""

    drop_point = DriverDropPointSerializer(read_only=True)
    item_count = serializers.SerializerMethodField()

    def get_item_count(self, order):
        return sum(item.quantity for item in order.items.all())

    class Meta:
        model = Order
        fields = ["id", "order_number", "ready_at", "scheduled_for", "drop_point", "custom_address", "item_count"]


class DriverLocationSerializer(serializers.Serializer):
    """POST /api/driver/location/ input — plain Serializer, not tied to
    the Driver model directly, since this is deliberately lightweight (see
    DriverLocationView): just enough validation to reject garbage before
    services.update_driver_location() decides whether it's even worth
    storing."""

    lat = serializers.DecimalField(max_digits=9, decimal_places=6)
    lng = serializers.DecimalField(max_digits=9, decimal_places=6)
