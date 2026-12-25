import json

from django.conf import settings
from django.utils import timezone as django_timezone
from rest_framework import status
from rest_framework.generics import ListAPIView, RetrieveAPIView
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.students.models import Student
from apps.students.push import send_push_to_students

from .announcements import try_consume_announcement
from .authentication import DashboardTokenAuthentication
from .models import Bundle, Deal, DeliverySlot, DiscountType, Driver, MenuItem, Restaurant
from .permissions import IsDashboardRestaurant
from .serializers import (
    ActiveDealSerializer,
    BundleSerializer,
    DashboardAlertSettingsSerializer,
    DashboardBundleWriteSerializer,
    DashboardDealWriteSerializer,
    DashboardDeliverySlotWriteSerializer,
    DeliverySlotSerializer,
    SlotOccurrenceSerializer,
    DashboardMenuItemWriteSerializer,
    DealSerializer,
    DriverSerializer,
    DriverWithLinkSerializer,
    dashboard_login_url,
    DriverWriteSerializer,
    MenuItemSerializer,
    RestaurantBySlugSerializer,
    RestaurantListSerializer,
    RestaurantMenuSerializer,
    get_active_deal,
)
from .slots import upcoming_slot_occurrences


def _listed():
    """Restaurants students may see: hides self-service restaurants that
    haven't gone live yet (apps/onboarding/visibility.py)."""
    from apps.onboarding.visibility import listed_restaurants

    return listed_restaurants()


def _format_happy_hour_window(starts_at, ends_at):
    """Human-readable local time window for the Happy Hour announcement
    push, e.g. "18:00–20:00" for the normal same-day case, or
    "Aug 21, 18:00 – Aug 22, 20:00" if a deal happens to span midnight —
    Deal itself doesn't require same-day (see its own docstring), so this
    stays correct either way rather than assuming the common case."""
    local_start = django_timezone.localtime(starts_at)
    local_end = django_timezone.localtime(ends_at)
    if local_start.date() == local_end.date():
        return f"{local_start.strftime('%H:%M')}–{local_end.strftime('%H:%M')}"
    return f"{local_start.strftime('%b %d, %H:%M')} – {local_end.strftime('%b %d, %H:%M')}"


def _discount_label(deal):
    if deal.discount_type == DiscountType.PERCENTAGE:
        return f"{deal.discount_value}% off"
    return f"€{deal.discount_value} off"


class RestaurantListView(ListAPIView):
    """GET /api/restaurants/ — all restaurants, for menu browsing. Closed
    restaurants stay in the list (is_active is surfaced in the serializer so
    the frontend can badge/dim them) rather than being hidden outright —
    ordering is blocked server-side at OrderCreateSerializer instead."""

    permission_classes = [AllowAny]
    serializer_class = RestaurantListSerializer

    def get_queryset(self):
        return _listed().order_by("-is_active", "name")


class RestaurantMenuView(RetrieveAPIView):
    """GET /api/restaurants/<id>/menu/ — one restaurant's available items.
    Viewable even when closed (see RestaurantListView) so a student can
    still see what a closed restaurant offers; the frontend blocks adding
    to cart and the backend blocks order placement."""

    permission_classes = [AllowAny]
    serializer_class = RestaurantMenuSerializer

    def get_queryset(self):
        return _listed().prefetch_related("menu_items")


class RestaurantBySlugView(RetrieveAPIView):
    """GET /api/restaurants/by-slug/<slug>/ — resolves the public share
    link (/r/<slug> in the student app, see CLAUDE.md's "Restaurant share
    link") to a restaurant. Same exposure as RestaurantListView /
    RestaurantMenuView above (AllowAny, read-only, public fields only) —
    deliberately not widened: closed restaurants resolve too (is_active is
    in the payload, the student app shows a friendly "closed right now"
    state), unknown slugs are a plain 404. Lookup is case-insensitive in
    effect — slugs are always stored lowercase, and a hand-typed
    "/r/Wok-This-Way" from a WhatsApp message should still land."""

    permission_classes = [AllowAny]
    serializer_class = RestaurantBySlugSerializer
    lookup_field = "slug"

    def get_queryset(self):
        return _listed()

    def get_object(self):
        self.kwargs["slug"] = self.kwargs["slug"].lower()
        return super().get_object()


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
        items = request.user.menu_items.all().order_by("sort_order", "name")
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
        # plain_request_data, NOT request.data.copy(): QueryDict.copy() is a
        # deepcopy, and a deepcopy of a TemporaryUploadedFile (any upload
        # above FILE_UPLOAD_MAX_MEMORY_SIZE, i.e. an ordinary phone photo)
        # raises "cannot pickle 'BufferedRandom'" -> HTTP 500 (M4).
        data = plain_request_data(request.data)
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


def plain_request_data(data):
    """A shallow, plain-dict view of request.data: one value per key (the
    last one, exactly what QueryDict[key]/.get() return — no field on these
    serializers is multi-valued), uploaded files passed by reference.

    Two reasons, both real bugs: (1) QueryDict.copy() deep-copies, and
    deep-copying a TemporaryUploadedFile (uploads > 2.5 MB) crashes with
    "cannot pickle 'BufferedRandom'"; (2) a plain dict has no getlist(), so
    DRF stops treating the payload as HTML form input (see
    _parse_bundle_items' docstring for the ListSerializer quirk)."""
    if hasattr(data, "getlist"):
        return {key: data.get(key) for key in data}
    return dict(data)


def _parse_bundle_items(data):
    """Bundle create/update always goes through multipart (an image may be
    attached, same posture as menu items) — a nested list-of-objects field
    like `items` doesn't survive multipart/form-encoding on its own, so the
    frontend JSON-stringifies it into a single form field and this unpacks
    it back into a real list before the serializer ever sees it. A plain
    JSON body (no image) already has `items` as a real list, so this is a
    no-op in that case. Returns None on malformed JSON so the caller can
    respond 400 instead of handing the serializer a raw string.

    Real bug caught live: reassigning the parsed list back into `data` isn't
    enough on its own when `data` is still a QueryDict (multipart's
    request.data) — DRF's nested `items` field is a ListSerializer, and
    ListSerializer.get_value() special-cases any dict-like with a
    `getlist()` method (html.is_html_input) by parsing bracket-notation
    keys ("items[0][menu_item_id]") instead of just reading the value at
    "items", no matter what that value actually is. A QueryDict keeps
    `getlist()` even after mutation, so the assigned list was silently
    ignored and the field validated as missing. Rebuilding a genuine plain
    dict (no `getlist`) sidesteps that special-casing entirely."""
    items = data.get("items")
    if isinstance(items, str):
        try:
            parsed = json.loads(items)
        except (TypeError, ValueError):
            return None
    else:
        parsed = items
    plain = plain_request_data(data)
    plain["items"] = parsed
    return plain


class DashboardBundlesView(APIView):
    """GET/POST /api/dashboard/bundles/ — the authenticated restaurant's own
    bundles (fixed-price combos of their own menu items — see models.Bundle).
    Same shape as DashboardMenuItemsView/DashboardDealsView: GET returns
    every bundle (available or not, staff need to re-enable one), POST
    creates one scoped to this restaurant."""

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]

    def get(self, request):
        bundles = request.user.bundles.all().order_by("name").prefetch_related("bundle_items__menu_item")
        return Response(BundleSerializer(bundles, many=True, context={"request": request}).data)

    def post(self, request):
        data = _parse_bundle_items(request.data)  # builds a plain dict itself — no .copy() (see plain_request_data)
        if data is None:
            return Response({"items": "Invalid items payload."}, status=status.HTTP_400_BAD_REQUEST)
        # Same DRF multipart-checkbox quirk as DashboardMenuItemsView.post —
        # see that method's docstring for the full explanation.
        data.setdefault("is_available", True)
        serializer = DashboardBundleWriteSerializer(data=data, context={"restaurant": request.user})
        serializer.is_valid(raise_exception=True)
        bundle = serializer.save()
        return Response(BundleSerializer(bundle, context={"request": request}).data, status=status.HTTP_201_CREATED)


class DashboardBundleDetailView(APIView):
    """PATCH/DELETE /api/dashboard/bundles/<id>/ — same cross-restaurant
    404-not-403 scoping as DashboardMenuItemDetailView/DashboardDealDetailView.
    Deleting a bundle is safe for order history: OrderItem.bundle is
    on_delete=SET_NULL, and is_bundle/bundle_items_snapshot are already
    frozen onto the order at placement time (see apps/orders/models.py)."""

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]

    def get_scoped_bundle(self, request, pk):
        return Bundle.objects.filter(pk=pk, restaurant=request.user).first()

    def patch(self, request, pk):
        bundle = self.get_scoped_bundle(request, pk)
        if bundle is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        data = _parse_bundle_items(request.data)  # builds a plain dict itself — no .copy() (see plain_request_data)
        if data is None:
            return Response({"items": "Invalid items payload."}, status=status.HTTP_400_BAD_REQUEST)
        serializer = DashboardBundleWriteSerializer(bundle, data=data, partial=True, context={"restaurant": request.user})
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(BundleSerializer(bundle, context={"request": request}).data)

    def delete(self, request, pk):
        bundle = self.get_scoped_bundle(request, pk)
        if bundle is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        bundle.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class RestaurantActiveDealView(APIView):
    """GET /api/restaurants/<id>/active-deal/ — public, lightweight config-
    style endpoint (same pattern as PaymentConfigView/PushConfigView) so
    CartScreen/CheckoutScreen can show the live discount without fetching
    the whole menu, which they don't otherwise need."""

    permission_classes = [AllowAny]

    def get(self, request, pk):
        try:
            restaurant = _listed().get(pk=pk)
        except Restaurant.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)
        deal = get_active_deal(restaurant)
        return Response({"active_deal": ActiveDealSerializer(deal).data if deal else None})


class DashboardDealsView(APIView):
    """GET/POST /api/dashboard/deals/ — the authenticated restaurant's own
    Happy Hour offers, past/current/future alike (Manage needs to show a
    deal's full lifecycle, not just what's active right now — see
    DealSerializer). POST creates one, scoped to this restaurant same as
    menu items.

    "Happy Hour" is this feature's real, user-facing name — what the
    founder actually meant from the start by "rush hour alert" (a
    misunderstanding: the request was always for a scheduled discount
    window with an announcement, not an immediate no-discount nudge). The
    underlying model stays `Deal` (already exactly the right shape:
    starts_at/ends_at + discount_type/value + this announce mechanism) —
    this is a naming/framing consolidation, not a parallel system. The
    now-retired RushHourAlertView/RushHourAlertThrottle are gone entirely,
    not kept alongside this.

    Optional: pass `announce: true` to also broadcast a push about the new
    Happy Hour, gated on promotional_notifications same as every other
    promotional push in this app. Limited to DEAL_ANNOUNCEMENTS_PER_DAY
    announcement pushes per restaurant per rolling 24h (security audit M7
    — the earlier "the one-active-deal rule already rate-limits it" theory
    didn't hold: non-overlapping deals can be created back to back). Over
    the limit the deal still saves; the push is skipped and the response
    carries `announcement_skipped: true` + `announcement_skipped_reason`.
    See apps/restaurants/announcements.py.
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
            # The founder's actual framing, not generic "new deal!" copy —
            # this specific wording is the point of the feature.
            window = _format_happy_hour_window(deal.starts_at, deal.ends_at)
            body = f"Between {window}: {_discount_label(deal)}!"
            if try_consume_announcement(request.user.pk):
                response_data["announced_to"] = send_push_to_students(students, f"{request.user.name}: Happy Hour!", body)
            else:
                response_data["announced_to"] = 0
                response_data["announcement_skipped"] = True
                response_data["announcement_limit_per_day"] = settings.DEAL_ANNOUNCEMENTS_PER_DAY
                response_data["announcement_skipped_reason"] = (
                    f"Deal saved, but not announced: at most {settings.DEAL_ANNOUNCEMENTS_PER_DAY} "
                    "Happy Hour announcements per 24 hours."
                )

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
        # The new driver's raw token/link is returned this once only.
        return Response(DriverWithLinkSerializer(driver).data, status=status.HTTP_201_CREATED)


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


class DashboardDriverRegenerateLinkView(APIView):
    """POST /api/dashboard/drivers/<id>/regenerate-link/ — issue a new magic
    link for one of the restaurant's own drivers (lost phone, link shared
    too widely, or simply "share again" — the old link can't be shown any
    more since only its hash is stored). The old link stops working at once
    and the driver's open app is disconnected (WS close 4401). Same
    404-not-403 scoping as the other driver endpoints."""

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]

    def post(self, request, pk):
        driver = Driver.objects.filter(pk=pk, restaurant=request.user).first()
        if driver is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        driver.regenerate_token()
        return Response(DriverWithLinkSerializer(driver).data)


class DashboardRegenerateLinkView(APIView):
    """POST /api/dashboard/regenerate-link/ — the restaurant replaces its own
    dashboard link (previously only possible via Django admin). The token
    used for this very request stops working immediately; every other
    device/tab is disconnected (WS close 4401) and must use the new link.
    Returns the new token (so the calling tab can keep working) and its
    login link — shown once, never retrievable again."""

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]

    def post(self, request):
        raw = request.user.regenerate_dashboard_token()
        return Response({"token": raw, "login_url": dashboard_login_url(raw)})


class DashboardAlertSettingsView(APIView):
    """GET/PATCH /api/dashboard/alert-settings/ — missed-order escalation
    settings for the authenticated restaurant (see CLAUDE.md's
    "Missed-order escalation" section).

    Scoping is structural, not a lookup: there is no id in the URL, the
    view only ever reads/writes request.user (the Restaurant resolved from
    the dashboard token), so one restaurant cannot address another's
    alert phone at all.

    GET also returns the two (read-only, server-configured) thresholds and
    the server's current time, which the dashboard's alarm needs: it
    decides "overdue" client-side from each order's placed_at, and
    server_time lets it correct for a skewed tablet clock rather than
    alarming early/late."""

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]

    def _payload(self, restaurant):
        return {
            "alert_phone": restaurant.alert_phone,
            "escalation_alarm_seconds": settings.ESCALATION_ALARM_SECONDS,
            "escalation_sms_seconds": settings.ESCALATION_SMS_SECONDS,
            "server_time": django_timezone.now().isoformat(),
        }

    def get(self, request):
        return Response(self._payload(request.user))

    def patch(self, request):
        serializer = DashboardAlertSettingsSerializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(self._payload(request.user))


class RestaurantSlotsView(APIView):
    """GET /api/restaurants/<id>/slots/ — public: the restaurant's currently
    orderable delivery-slot occurrences (today/tomorrow, cutoff not yet
    passed), soonest first. Empty list when the restaurant has no active
    slots — the student app then just doesn't show a time picker (ASAP
    only, exactly the pre-slots behaviour)."""

    permission_classes = [AllowAny]

    def get(self, request, pk):
        if not _listed().filter(pk=pk).exists():
            return Response(status=status.HTTP_404_NOT_FOUND)
        return Response(SlotOccurrenceSerializer(upcoming_slot_occurrences(pk), many=True).data)


class DashboardDeliverySlotsView(APIView):
    """GET/POST /api/dashboard/slots/ — the authenticated restaurant's own
    recurring slots (active and inactive alike — staff need to re-enable
    one). Same shape/scoping as DashboardDriversView."""

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]

    def get(self, request):
        return Response(DeliverySlotSerializer(request.user.delivery_slots.all(), many=True).data)

    def post(self, request):
        serializer = DashboardDeliverySlotWriteSerializer(data=request.data, context={"restaurant": request.user})
        serializer.is_valid(raise_exception=True)
        slot = serializer.save(restaurant=request.user)
        return Response(DeliverySlotSerializer(slot).data, status=status.HTTP_201_CREATED)


class DashboardDeliverySlotDetailView(APIView):
    """PATCH/DELETE /api/dashboard/slots/<id>/ — 404-not-403 cross-restaurant
    scoping, same as every other Manage-tab resource. Editing or deleting a
    slot never moves an already-placed order: Order.scheduled_for is a
    snapshot and Order.delivery_slot is SET_NULL."""

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]

    def get_scoped_slot(self, request, pk):
        return DeliverySlot.objects.filter(pk=pk, restaurant=request.user).first()

    def patch(self, request, pk):
        slot = self.get_scoped_slot(request, pk)
        if slot is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        serializer = DashboardDeliverySlotWriteSerializer(slot, data=request.data, partial=True, context={"restaurant": request.user})
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(DeliverySlotSerializer(slot).data)

    def delete(self, request, pk):
        slot = self.get_scoped_slot(request, pk)
        if slot is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        slot.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
