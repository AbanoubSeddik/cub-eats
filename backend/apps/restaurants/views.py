from rest_framework import status
from rest_framework.generics import ListAPIView, RetrieveAPIView
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.students.models import Student
from apps.students.push import send_push_to_students

from .authentication import DashboardTokenAuthentication
from .models import Deal, Driver, MenuItem, Restaurant
from .permissions import IsDashboardRestaurant
from .serializers import (
    ActiveDealSerializer,
    DashboardDealWriteSerializer,
    DashboardMenuItemWriteSerializer,
    DealSerializer,
    DriverSerializer,
    DriverWriteSerializer,
    MenuItemSerializer,
    RestaurantListSerializer,
    RestaurantMenuSerializer,
    get_active_deal,
)


class RestaurantListView(ListAPIView):
    """GET /api/restaurants/ — all restaurants, for menu browsing. Closed
    restaurants stay in the list (is_active is surfaced in the serializer so
    the frontend can badge/dim them) rather than being hidden outright —
    ordering is blocked server-side at OrderCreateSerializer instead."""

    permission_classes = [AllowAny]
    serializer_class = RestaurantListSerializer
    queryset = Restaurant.objects.all().order_by("-is_active", "name")


class RestaurantMenuView(RetrieveAPIView):
    """GET /api/restaurants/<id>/menu/ — one restaurant's available items.
    Viewable even when closed (see RestaurantListView) so a student can
    still see what a closed restaurant offers; the frontend blocks adding
    to cart and the backend blocks order placement."""

    permission_classes = [AllowAny]
    serializer_class = RestaurantMenuSerializer
    queryset = Restaurant.objects.all().prefetch_related("menu_items")


class DashboardMenuItemsView(APIView):
    """GET/POST /api/dashboard/menu-items/ — the authenticated restaurant's
    own menu items. Unlike RestaurantMenuView's public menu (which filters
    to is_available=True only), this returns *every* item — staff need to
    see and re-enable an unavailable item, not just the ones a student
    currently sees. POST creates a new item scoped to this restaurant; a
    restaurant can never create an item under another restaurant's name
    since `restaurant` isn't a client-supplied field (see save() below)."""

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]

    def get(self, request):
        items = request.user.menu_items.all().order_by("name")
        return Response(MenuItemSerializer(items, many=True, context={"request": request}).data)

    def post(self, request):
        # Real bug, caught live: DRF's base Field.get_value() treats an
        # HTML-style payload (multipart — the only way to attach an image)
        # specially — a boolean field absent from a *non-partial* serializer
        # is read as an unchecked checkbox and defaults to False, not "not
        # provided". A JSON-only create (no image) never hits this, since
        # JSON bodies aren't treated as HTML input; a create WITH a photo
        # would otherwise silently land as unavailable with no error and
        # nothing in the response to suggest why. PATCH is unaffected — it's
        # always partial=True, which this same DRF codepath explicitly
        # exempts. Defaulting here (before validation) keeps "new item ⇒
        # available" true regardless of content type, while still letting
        # an explicit is_available in the payload override it either way.
        data = request.data.copy()
        data.setdefault("is_available", True)
        serializer = DashboardMenuItemWriteSerializer(data=data)
        serializer.is_valid(raise_exception=True)
        item = serializer.save(restaurant=request.user)
        return Response(MenuItemSerializer(item, context={"request": request}).data, status=status.HTTP_201_CREATED)


class DashboardMenuItemDetailView(APIView):
    """PATCH/DELETE /api/dashboard/menu-items/<id>/ — scoped to the
    authenticated restaurant's own items only, same cross-restaurant
    protection pattern as apps/orders/views.py's
    _DashboardOrderActionView.get_scoped_order (404, not a 403, when the
    item exists but belongs to someone else — doesn't confirm/deny whether
    the id exists at all to another restaurant's dashboard).

    Deleting a menu item is safe for order history: OrderItem.menu_item is
    on_delete=SET_NULL (see apps/orders/models.py) precisely because a
    historical order's name/price/qty is already snapshotted at order
    time, not a live reference — deleting the MenuItem here never alters
    or breaks a past order.
    """

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]

    def get_scoped_item(self, request, pk):
        return MenuItem.objects.filter(pk=pk, restaurant=request.user).first()

    def patch(self, request, pk):
        item = self.get_scoped_item(request, pk)
        if item is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        serializer = DashboardMenuItemWriteSerializer(item, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(MenuItemSerializer(item, context={"request": request}).data)

    def delete(self, request, pk):
        item = self.get_scoped_item(request, pk)
        if item is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        item.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class RestaurantActiveDealView(APIView):
    """GET /api/restaurants/<id>/active-deal/ — public, lightweight config-
    style endpoint (same pattern as PaymentConfigView/PushConfigView) so
    CartScreen/CheckoutScreen can show the live discount without fetching
    the whole menu, which they don't otherwise need."""

    permission_classes = [AllowAny]

    def get(self, request, pk):
        try:
            restaurant = Restaurant.objects.get(pk=pk)
        except Restaurant.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)
        deal = get_active_deal(restaurant)
        return Response({"active_deal": ActiveDealSerializer(deal).data if deal else None})


class DashboardDealsView(APIView):
    """GET/POST /api/dashboard/deals/ — the authenticated restaurant's own
    deals, past/current/future alike (Manage needs to show a deal's full
    lifecycle, not just what's active right now — see DealSerializer).
    POST creates one, scoped to this restaurant same as menu items.

    Optional (CLAUDE.md: "only if time allows"): pass `announce: true` to
    also broadcast a push about the new deal, reusing the exact same
    send_push_to_students()/promotional_notifications gate as
    RushHourAlertView. Deliberately NOT throttled the way rush-hour alerts
    are — flagged choice: a deal is naturally rate-limited already by the
    one-active-deal-at-a-time rule (see Deal's docstring), so spamming
    "new deal" announcements would require actually creating and deleting
    real deals over and over, a much higher-friction abuse path than
    rush-hour's single-tap nudge.
    """

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]

    def get(self, request):
        deals = request.user.deals.all()
        return Response(DealSerializer(deals, many=True).data)

    def post(self, request):
        serializer = DashboardDealWriteSerializer(data=request.data, context={"restaurant": request.user})
        serializer.is_valid(raise_exception=True)
        deal = serializer.save(restaurant=request.user)

        response_data = DealSerializer(deal).data
        if str(request.data.get("announce", "")).lower() in ("true", "1"):
            students = Student.objects.filter(promotional_notifications=True)
            body = f"{deal.title} — new deal at {request.user.name}!"
            response_data["announced_to"] = send_push_to_students(students, f"{request.user.name}: new deal!", body)

        return Response(response_data, status=status.HTTP_201_CREATED)


class DashboardDealDetailView(APIView):
    """PATCH/DELETE /api/dashboard/deals/<id>/ — same cross-restaurant
    404-not-403 scoping as DashboardMenuItemDetailView. Deleting a deal
    that past orders already reference is safe: Order.deal is
    on_delete=SET_NULL, and deal_title/discount_amount are already
    snapshotted onto the order at placement time (see apps/orders/models.py)."""

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]

    def get_scoped_deal(self, request, pk):
        return Deal.objects.filter(pk=pk, restaurant=request.user).first()

    def patch(self, request, pk):
        deal = self.get_scoped_deal(request, pk)
        if deal is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        serializer = DashboardDealWriteSerializer(
            deal, data=request.data, partial=True, context={"restaurant": request.user},
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(DealSerializer(deal).data)

    def delete(self, request, pk):
        deal = self.get_scoped_deal(request, pk)
        if deal is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        deal.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class DashboardDriversView(APIView):
    """GET/POST /api/dashboard/drivers/ — the authenticated restaurant's own
    driver roster. This is the API the Manage tab's driver section will
    call once its UI lands in a later driver-flow stage — built now, ahead
    of that UI, per the Stage 1 spec ("build the API now even though the
    UI comes later")."""

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]

    def get(self, request):
        drivers = request.user.drivers.all().order_by("name")
        return Response(DriverSerializer(drivers, many=True).data)

    def post(self, request):
        serializer = DriverWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        driver = serializer.save(restaurant=request.user)
        return Response(DriverSerializer(driver).data, status=status.HTTP_201_CREATED)


class DashboardDriverDetailView(APIView):
    """PATCH/DELETE /api/dashboard/drivers/<id>/ — same cross-restaurant
    404-not-403 scoping as menu items/deals. Deleting a driver never
    corrupts order history: Order.driver is on_delete=SET_NULL, same
    reasoning as MenuItem/Deal deletion elsewhere in this file."""

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]

    def get_scoped_driver(self, request, pk):
        return Driver.objects.filter(pk=pk, restaurant=request.user).first()

    def patch(self, request, pk):
        driver = self.get_scoped_driver(request, pk)
        if driver is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        serializer = DriverWriteSerializer(driver, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(DriverSerializer(driver).data)

    def delete(self, request, pk):
        driver = self.get_scoped_driver(request, pk)
        if driver is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        driver.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
