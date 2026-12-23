import logging
from contextlib import contextmanager
from datetime import date, timedelta

from django.conf import settings
from django.db.models import Q
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from django.db import IntegrityError

from apps.core import privacy
from apps.core.pagination import HistoryPagination
from apps.payments import checkout as payment_checkout
from apps.payments.checkout import CheckoutPaymentError, release_unused_authorization
from apps.payments.throttling import PAYMENT_INTENT_THROTTLES
from apps.restaurants.authentication import DashboardTokenAuthentication, DriverTokenAuthentication
from apps.restaurants.models import Driver
from apps.restaurants.permissions import IsAuthenticatedDriver, IsDashboardRestaurant
from apps.students.authentication import StudentTokenAuthentication
from apps.students.permissions import IsAuthenticatedStudent

from . import reports, services
from .access import orders_visible_to_student
from .models import Order, OrderActor, OrderItem, OrderStatus
from .totals import price_cart
from .serializers import (
    PaymentIntentRequestSerializer,
    DriverLocationSerializer,
    DriverOrderSerializer,
    OrderCreateSerializer,
    OrderDashboardSerializer,
    OrderDetailSerializer,
    DriverUpcomingOrderSerializer,
    OrderAcceptSerializer,
    OrderHistorySerializer,
    OrderRefuseSerializer,
    PrepSettingsSerializer,
    ReadyTimeAdjustSerializer,
)
from .throttling import OrderPlacementThrottle, ReadyTimeAdjustThrottle

logger = logging.getLogger(__name__)


class PlaceOrderView(APIView):
    """POST /api/orders/ — student places an order.

    Requires a verified student session. Payment, re-verified server-side
    before the order may exist (apps.payments.checkout.resolve_payment):
    - cash/card on delivery: an *authorized* (not captured) service-fee
      PaymentIntent, or none when a referral credit covers the fee;
    - "online" (Pay now): an authorized destination-charge PaymentIntent
      for exactly food net + service fee, to this restaurant's connected
      account — only when the restaurant has charges_enabled.
    The payment is captured when the restaurant accepts and released if it
    doesn't (see services.transition_order_status).

    Every failure after the student authorized — invalid cart, payment
    mismatch, credit race, any error creating the order — releases the
    authorization (release_unused_authorization), so a successful
    authorization never leaves money held with no order (the old "charged
    but no order" gap). A replayed/duplicate intent is rejected without
    touching it: it belongs to the order that already used it.
    """

    authentication_classes = [StudentTokenAuthentication]
    permission_classes = [IsAuthenticatedStudent]
    throttle_classes = [OrderPlacementThrottle]

    def post(self, request):
        payment_intent_id = client_payment_intent_id(request)
        with releasing_on_error(payment_intent_id, request.user):
            serializer = OrderCreateSerializer(data=request.data)
            if not serializer.is_valid():
                release_unused_authorization(payment_intent_id, request.user)
                return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
            data = serializer.validated_data
            items = resolve_validated_items(serializer)
            return place_order_with_payment(
                student=request.user, restaurant=serializer._restaurant, data=data, items=items,
            )


def client_payment_intent_id(request):
    """The raw payment_intent_id the client sent (before validation), for
    releasing its authorization on any failure. Only a str is used — the
    release itself only ever touches this student's own open attempt."""
    value = request.data.get("payment_intent_id") if hasattr(request.data, "get") else None
    return value if isinstance(value, str) and len(value) <= 255 else None


@contextmanager
def releasing_on_error(payment_intent_id, student):
    """Any *unexpected* exception between "the student authorized" and "the
    order exists" releases the authorization before propagating (→ 500),
    so a server bug can never leave money held with no order. Expected
    failures are handled explicitly by the callers."""
    try:
        yield
    except Exception:
        logger.exception("Order placement crashed — releasing the payment authorization")
        try:
            release_unused_authorization(payment_intent_id, student)
        except Exception:
            logger.exception("Releasing the authorization after a crash failed too")
        raise


def _existing_order_response(student, payment_intent_id):
    """Idempotent double-submit: the same student re-submitting a payment
    that already became their order gets that order back (200), not an
    error — the first request won the race. Anyone else gets a 409."""
    if not payment_intent_id:
        return None
    order = Order.objects.filter(stripe_payment_reference=payment_intent_id).first()
    if order is None:
        return None
    if order.student_id == student.id:
        return Response(OrderDetailSerializer(order).data, status=status.HTTP_200_OK)
    return Response(
        {"detail": "This payment has already been used for an order.", "code": "payment_already_used"},
        status=status.HTTP_409_CONFLICT,
    )


def place_order_with_payment(*, student, restaurant, data, items, group=None, finalize=None):
    """Shared tail of solo and group checkout: price the validated cart,
    resolve + verify payment, create the order. `finalize`, if given, is
    called instead of services.place_order with the full kwargs (group
    checkout wraps place_order to link the group atomically) and may raise
    a GroupError-like exception carrying .detail/.status_code. Returns a
    Response. All input validation has already happened (serializers)."""
    payment_intent_id = data.get("payment_intent_id")
    existing = _existing_order_response(student, payment_intent_id)
    if existing is not None:
        return existing
    pricing = price_cart(restaurant.id, items)
    try:
        payment = payment_checkout.resolve_payment(
            student=student, restaurant=restaurant, payment_method=data["payment_method"],
            payment_intent_id=payment_intent_id, pricing=pricing, group=group,
        )
    except CheckoutPaymentError as exc:
        return Response(exc.response_data(), status=exc.status_code)

    kwargs = dict(
        student=student,
        restaurant_id=restaurant.id,
        drop_point_id=data["drop_point_id"],
        custom_lat=data["custom_lat"],
        custom_lng=data["custom_lng"],
        custom_address=data["custom_address"],
        payment_method=data["payment_method"],
        items=items,
        delivery_slot=data["delivery_slot"],
        scheduled_for=data["scheduled_for"],
        pricing=pricing,
        source=data.get("source") or "",
        **payment.place_order_kwargs(),
    )
    try:
        order = finalize(kwargs) if finalize else services.place_order(**kwargs)
    except services.NoCreditAvailableError:
        release_unused_authorization(payment.payment_intent_id, student)
        return credit_race_response()
    except (services.PaymentAttemptUnavailableError, IntegrityError):
        # Lost a race: a concurrent double submit already claimed this
        # attempt (or won the DB-unique stripe_payment_reference) — the
        # intent belongs to that order, never release it. Same student →
        # idempotent return of their order; otherwise the attempt was
        # released by the abandoned-authorization sweep.
        existing = _existing_order_response(student, payment.payment_intent_id)
        if existing is not None:
            return existing
        return Response(
            {
                "detail": "This payment expired before the order was placed (nothing was charged) — please pay again.",
                "code": "payment_not_open",
            },
            status=status.HTTP_409_CONFLICT,
        )
    except Exception as exc:
        release_unused_authorization(payment.payment_intent_id, student)
        if hasattr(exc, "detail") and hasattr(exc, "status_code"):
            return Response({"detail": exc.detail}, status=exc.status_code)
        raise
    return Response(OrderDetailSerializer(order).data, status=status.HTTP_201_CREATED)


def resolve_validated_items(serializer, contributors=None):
    """(sellable, quantity, notes[, contributor]) tuples for place_order()
    from a validated OrderCreateSerializer. `contributors`, if given, is a
    list parallel to validated_data["items"] of (Student, display_name)
    pairs (group orders only)."""
    entries = serializer.validated_data["items"]
    items = []
    for index, entry in enumerate(entries):
        sellable = (
            serializer._bundles_by_id[entry["bundle_id"]]
            if entry.get("bundle_id") is not None
            else serializer._menu_items_by_id[entry["menu_item_id"]]
        )
        line = (sellable, entry["quantity"], entry["notes"] or None)
        items.append((*line, contributors[index]) if contributors is not None else line)
    return items


def credit_race_response():
    # Genuine race (see NoCreditAvailableError) — the credit this request
    # planned to use was already spent by another request for the same
    # student in the meantime. Ask the client to re-check
    # /payments/config/ and retry rather than silently charging a payment
    # that was never verified.
    return Response(
        {"detail": "That credit was just used elsewhere — refresh and try again.", "code": "credit_race"},
        status=status.HTTP_409_CONFLICT,
    )


class OrderDetailView(APIView):
    """GET /api/orders/<id>/ — status polling fallback alongside the
    per-order WebSocket channel (e.g. for a page reload).

    Student token required; only the order's own student or a member of the
    group order it came from can read it (orders.access) — anyone else gets
    404, so sequential ids can't be walked to read other students' drop-off
    addresses/notes."""

    authentication_classes = [StudentTokenAuthentication]
    permission_classes = [IsAuthenticatedStudent]

    def get(self, request, order_id):
        order = orders_visible_to_student(request.user.pk).filter(pk=order_id).first()
        if order is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return Response(OrderDetailSerializer(order).data)


class CancelOrderView(APIView):
    """POST /api/orders/<id>/cancel/ — the student backs out before the
    restaurant has responded. Only valid while status is `placed`; once a
    restaurant has acted (confirmed/refused), cancellation no longer
    applies. Scoped to the requesting student's own order — a 404 (not a
    403) for someone else's order, same not-found-vs-forbidden reasoning as
    the dashboard's cross-restaurant scoping."""

    authentication_classes = [StudentTokenAuthentication]
    permission_classes = [IsAuthenticatedStudent]

    def post(self, request, order_id):
        order = Order.objects.filter(pk=order_id, student=request.user).first()
        if order is None:
            return Response(status=status.HTTP_404_NOT_FOUND)

        if order.status != OrderStatus.PLACED:
            return Response(
                {"detail": "This order can no longer be cancelled — the restaurant has already responded."},
                status=status.HTTP_409_CONFLICT,
            )

        try:
            order = services.transition_order_status(order_id=order.id, to_status=OrderStatus.CANCELLED, actor=OrderActor.STUDENT)
        except services.InvalidTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(OrderDetailSerializer(order).data)


class OrderHistoryView(APIView):
    """GET /api/orders/mine/ — the authenticated student's own past orders,
    most recent first, for the history/reorder screen."""

    authentication_classes = [StudentTokenAuthentication]
    permission_classes = [IsAuthenticatedStudent]

    def get(self, request):
        orders = (
            Order.objects.filter(student=request.user)
            .select_related("restaurant", "drop_point__college")
            .prefetch_related("items")
        )
        # context={"request": request}: unlike RestaurantListView/
        # RestaurantMenuView (DRF generic views, which add this
        # automatically), this is a plain APIView — without it,
        # restaurant_image_url would silently fall back to a relative path
        # for any restaurant using a real upload instead of the legacy URL
        # field.
        # Paginated (L7 — was unbounded): {count, next, previous, results}.
        paginator = HistoryPagination()
        page = paginator.paginate_queryset(orders.order_by("-placed_at"), request, view=self)
        return paginator.get_paginated_response(
            OrderHistorySerializer(page, many=True, context={"request": request}).data
        )


class DashboardQueueView(APIView):
    """GET /api/dashboard/queue/ — initial queue state for the dashboard on
    load/refresh; the WebSocket channel only pushes events after that."""

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]

    def get(self, request):
        orders = Order.objects.filter(
            restaurant=request.user,
            status__in=[OrderStatus.PLACED, OrderStatus.CONFIRMED],
        ).select_related("drop_point__college", "student").prefetch_related("items").order_by("placed_at")
        return Response(OrderDashboardSerializer(orders, many=True).data)


# Every status Queue never shows again once reached — the restaurant's
# order-history tab (unlike DashboardQueueView above) is specifically the
# "what already happened" view. Distinct from services.py's
# REFUNDABLE_TERMINAL_STATUSES (delivered never gets refunded, so that set
# deliberately excludes it) — this one is about display scope, not refunds.
DASHBOARD_HISTORY_STATUSES = [OrderStatus.DELIVERED, OrderStatus.REFUSED, OrderStatus.CANCELLED, OrderStatus.EXPIRED]
DASHBOARD_HISTORY_MAX_QUERY_LENGTH = 100


class DashboardOrderHistoryView(APIView):
    """GET /api/dashboard/orders/ — the restaurant's own full order history:
    every order that's reached a terminal state, most recent first. Kept as
    a separate endpoint from DashboardQueueView rather than a status filter
    on it, since queue is live/WS-driven and this is a plain paginated
    lookup — different enough access patterns to not share a view.

    Filtering, all optional and combinable (AND together):
    - `q`: free-text, OR-matched across order number, student name, student
      phone number, and driver name — one search box covers what the task
      calls out as 4 separate lookups, since a restaurant searching by
      "some order for Alex" doesn't know in advance which field will match.
    - `status`: exact match, restricted to the terminal statuses above (an
      unrecognized value is ignored rather than erroring — a stale/removed
      filter option shouldn't 400 the whole list)."""

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]

    def get(self, request):
        orders = (
            Order.objects.filter(restaurant=request.user, status__in=DASHBOARD_HISTORY_STATUSES)
            .select_related("drop_point__college", "student", "driver")
            .prefetch_related("items")
        )

        # Privacy (M8): a student's phone number is only shown — and only
        # searchable — for orders placed within DASHBOARD_PHONE_VISIBLE_DAYS;
        # older rows get a masked number (apps/core/privacy.py).
        phone_cutoff = privacy.phone_visibility_cutoff()

        q = request.query_params.get("q", "").strip()
        if len(q) > DASHBOARD_HISTORY_MAX_QUERY_LENGTH:
            return Response(
                {"q": f"Search text can be at most {DASHBOARD_HISTORY_MAX_QUERY_LENGTH} characters."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if q:
            orders = orders.filter(
                Q(order_number__icontains=q)
                | Q(student__name__icontains=q)
                | Q(student__phone_number__icontains=q, placed_at__gte=phone_cutoff)
                | Q(driver__name__icontains=q)
            )

        status_filter = request.query_params.get("status", "").strip()
        if status_filter in DASHBOARD_HISTORY_STATUSES:
            orders = orders.filter(status=status_filter)

        # Paginated (L7 — was unbounded): {count, next, previous, results}.
        paginator = HistoryPagination()
        page = paginator.paginate_queryset(orders.order_by("-placed_at", "-id"), request, view=self)
        data = privacy.mask_old_phone_numbers(OrderDashboardSerializer(page, many=True).data, phone_cutoff)
        return paginator.get_paginated_response(data)


# Orders that never actually got fulfilled — never consumed real stock, so
# excluded from the top-items count below. Distinct from
# DASHBOARD_HISTORY_STATUSES above (that's "what happened", this is "what
# to exclude from a stock-planning signal") and from
# services.REFUNDABLE_TERMINAL_STATUSES (refund eligibility, a different
# axis entirely) — three separate status groupings for three separate
# purposes, not the same set reused three ways.
ANALYTICS_EXCLUDED_STATUSES = [OrderStatus.REFUSED, OrderStatus.CANCELLED, OrderStatus.EXPIRED]


class DashboardTopItemsView(APIView):
    """GET /api/dashboard/analytics/top-items/ — the restaurant's own
    most-ordered items over the last `ANALYTICS_TOP_ITEMS_WINDOW_DAYS` days,
    ranked by total quantity — a stock-planning signal ("we sell a lot of
    X, keep more in stock"), not a sales/revenue dashboard. Scoped to this
    one restaurant's own data only, same "restaurant looking at itself"
    boundary as the rest of the Manage tab — founder-facing cross-
    restaurant analytics stays deferred (see CLAUDE.md's Current build
    scope). Deliberately the only metric here for now — more views can be
    added later once this one's proven useful, not a sprawling dashboard
    from day one.

    Counts by the item's own frozen `name` (OrderItem.name), not
    menu_item_id — menu_item is SET_NULL on deletion (see OrderItem's
    docstring: "for analytics — not authoritative"), so grouping by id
    would silently merge every deleted item's history into one meaningless
    bucket, while name survives deletion intact. A bundle line is expanded
    into its real constituent items (bundle_items_snapshot), each
    multiplied by the line's own quantity, rather than counted under the
    bundle's own name — a restaurant restocks chicken, not "Buddy Menus",
    so this is what actually makes the stock-planning framing true.

    Excludes orders that never got fulfilled (refused/cancelled/expired —
    see ANALYTICS_EXCLUDED_STATUSES above) since those never consumed real
    stock; everything else counts, including a still-`placed` order — it's
    genuine pending demand, not yet known to be a no-op."""

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]

    def get(self, request):
        since = timezone.now() - timedelta(days=settings.ANALYTICS_TOP_ITEMS_WINDOW_DAYS)
        lines = (
            OrderItem.objects.filter(order__restaurant=request.user, order__placed_at__gte=since)
            .exclude(order__status__in=ANALYTICS_EXCLUDED_STATUSES)
            .values("name", "quantity", "is_bundle", "bundle_items_snapshot")
        )

        counts: dict[str, int] = {}
        for line in lines:
            if line["is_bundle"]:
                for constituent in line["bundle_items_snapshot"]:
                    counts[constituent["name"]] = counts.get(constituent["name"], 0) + constituent["quantity"] * line["quantity"]
            else:
                counts[line["name"]] = counts.get(line["name"], 0) + line["quantity"]

        # Capped rather than returning the restaurant's entire menu —
        # "most-ordered", not a full catalog dump; 20 is generous enough to
        # never actually bind for a real restaurant's menu size at pilot
        # scale.
        top_items = sorted(counts.items(), key=lambda pair: pair[1], reverse=True)[:20]
        return Response(
            {
                "window_days": settings.ANALYTICS_TOP_ITEMS_WINDOW_DAYS,
                "items": [{"name": name, "quantity": quantity} for name, quantity in top_items],
            }
        )


class DashboardDailyReportView(APIView):
    """GET /api/dashboard/report/daily/?date=YYYY-MM-DD — the restaurant's
    own end-of-day report (orders, money by payment method, per-driver
    cash/card to reconcile at closing, service times). All computation
    lives in reports.build_daily_report — see that module for the scope
    decisions (day = placed_at in Europe/Berlin, money from delivered
    orders only, payment methods data-driven).

    Scoped purely by the token: there is no restaurant id in the URL or
    query at all, so there is nothing to tamper with — one restaurant can
    only ever get its own numbers (same "restaurant looking at itself"
    boundary as Analytics/History).

    `date` is optional (defaults to today in Berlin). Rejected with a 400:
    anything that isn't a real ISO calendar date, and any date after today
    in Berlin — a future day can only ever be an empty report, and an
    explicit error catches a client-side timezone/clock bug instead of
    quietly showing a misleading row of zeros."""

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]

    def get(self, request):
        raw = request.query_params.get("date", "").strip()
        today = reports.today_in_report_timezone()
        if raw:
            try:
                # Strict YYYY-MM-DD: fromisoformat would also accept e.g.
                # "20261223" on Python 3.11+, which no client of ours sends.
                if len(raw) != 10:
                    raise ValueError
                day = date.fromisoformat(raw)
            except ValueError:
                return Response({"detail": "Invalid date — expected YYYY-MM-DD."}, status=status.HTTP_400_BAD_REQUEST)
        else:
            day = today

        if day > today:
            return Response({"detail": "Date is in the future."}, status=status.HTTP_400_BAD_REQUEST)

        return Response(reports.build_daily_report(request.user, day))


class DashboardWhoAmIView(APIView):
    """GET /api/dashboard/me/ — resolves a dashboard_token to a restaurant
    name, so the dashboard can show "Campus Kebab House" instead of a bare
    token, and so a pasted/linked token can be validated before navigating
    into the queue screen. Also returns is_active so the queue screen's
    open/closed toggle can render its initial state without a second call.

    Also carries the restaurant's public share link (`slug` + ready-built
    `share_url`, see CLAUDE.md's "Restaurant share link") for the Manage
    tab's "Share your ordering link" card — built here from
    settings.STUDENT_APP_BASE_URL so the dashboard never hardcodes the
    student app's origin. `?ref=wa` is a source tag for future
    attribution of orders that arrived via the WhatsApp link (not yet
    persisted on Order — documented as future work)."""

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]

    def get(self, request):
        restaurant = request.user
        return Response(
            {
                "id": restaurant.id,
                "name": restaurant.name,
                "is_active": restaurant.is_active,
                "slug": restaurant.slug,
                "share_url": f"{settings.STUDENT_APP_BASE_URL}/r/{restaurant.slug}?ref=wa",
                # Pre-selected prep time on the accept buttons.
                "default_prep_minutes": restaurant.default_prep_minutes,
            }
        )


class DashboardSetActiveView(APIView):
    """PATCH /api/dashboard/status/ — lets a restaurant self-manage its
    open/closed status from the dashboard, instead of needing Django admin
    for something as routine as closing early. Deliberately reachable even
    while already closed (DashboardTokenAuthentication doesn't filter by
    is_active) so a restaurant can always reopen itself."""

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]

    def patch(self, request):
        is_active = request.data.get("is_active")
        if not isinstance(is_active, bool):
            return Response({"detail": "is_active must be a boolean"}, status=status.HTTP_400_BAD_REQUEST)
        request.user.is_active = is_active
        request.user.save(update_fields=["is_active"])
        return Response({"is_active": request.user.is_active})


class _DashboardOrderActionView(APIView):
    """Shared lookup for the three dashboard action endpoints below: scopes
    the order to the authenticated restaurant so one restaurant can never
    act on another's order."""

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]

    def get_scoped_order(self, request, order_id):
        return Order.objects.filter(pk=order_id, restaurant=request.user).select_related("student").first()


class AcceptOrderView(_DashboardOrderActionView):
    """Body (optional): {"prep_minutes": 5–120}; absent/null = the
    restaurant's default_prep_minutes. Stored as Order.ready_at inside the
    accept transition (see eta.py); capture-on-accept is unchanged."""

    def post(self, request, order_id):
        order = self.get_scoped_order(request, order_id)
        if order is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        body = OrderAcceptSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        try:
            order = services.transition_order_status(
                order_id=order.id, to_status=OrderStatus.CONFIRMED, actor=OrderActor.RESTAURANT,
                prep_minutes=body.validated_data.get("prep_minutes"),
            )
        except services.InvalidTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(OrderDashboardSerializer(order).data)


class RefuseOrderView(_DashboardOrderActionView):
    def post(self, request, order_id):
        order = self.get_scoped_order(request, order_id)
        if order is None:
            return Response(status=status.HTTP_404_NOT_FOUND)

        serializer = OrderRefuseSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        restaurant_reason = serializer.validated_data["reason"].strip()

        # Per CLAUDE.md dashboard spec: the restaurant's reason plus a fixed
        # auto-appended message, both shown back to the student.
        student_message = f"{restaurant_reason} Please place a new order :)".strip()

        try:
            order = services.transition_order_status(
                order_id=order.id, to_status=OrderStatus.REFUSED, actor=OrderActor.RESTAURANT, reason=student_message,
            )
        except services.InvalidTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(OrderDashboardSerializer(order).data)


class OutForDeliveryView(_DashboardOrderActionView):
    def post(self, request, order_id):
        order = self.get_scoped_order(request, order_id)
        if order is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        try:
            order = services.transition_order_status(order_id=order.id, to_status=OrderStatus.OUT_FOR_DELIVERY, actor=OrderActor.RESTAURANT)
        except services.InvalidTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(OrderDashboardSerializer(order).data)


class ReadyTimeAdjustView(_DashboardOrderActionView):
    """POST /api/orders/<id>/ready-time/ — {"action": "delay", "minutes": 10}
    or {"action": "ready_now"}. Restaurant-scoped (another restaurant's
    order → 404), only while confirmed (else 400), per-order cap → 429,
    plus a per-restaurant throttle. See services.adjust_ready_time."""

    throttle_classes = [ReadyTimeAdjustThrottle]

    def post(self, request, order_id):
        body = ReadyTimeAdjustSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        try:
            order = services.adjust_ready_time(
                order_id=order_id, restaurant=request.user, action=body.validated_data["action"],
                delay_minutes=body.validated_data["minutes"],
            )
        except Order.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)
        except services.ReadyTimeAdjustmentError as exc:
            return Response({"detail": str(exc)}, status=exc.status_code)
        return Response(OrderDashboardSerializer(order).data)


class DashboardPrepSettingsView(APIView):
    """GET/PATCH /api/dashboard/prep-settings/ — the restaurant's own
    default prep time (pre-selected on the accept buttons). Always
    request.user, no id in the URL."""

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]

    def get(self, request):
        return Response({"default_prep_minutes": request.user.default_prep_minutes})

    def patch(self, request):
        body = PrepSettingsSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        value = body.validated_data["default_prep_minutes"]
        request.user.default_prep_minutes = value
        request.user.save(update_fields=["default_prep_minutes"])
        return Response({"default_prep_minutes": value})


class AssignOrderToDriverView(APIView):
    """POST /api/dashboard/orders/<order_id>/assign/ — body: {"driver_id": <int>}.
    Sets Order.driver without changing status (see services.assign_order_to_driver
    for the actual validation/logic — this view is just the HTTP wrapper)."""

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]

    def post(self, request, order_id):
        driver_id = request.data.get("driver_id")
        if not driver_id:
            return Response({"detail": "driver_id is required"}, status=status.HTTP_400_BAD_REQUEST)
        try:
            order = services.assign_order_to_driver(order_id=order_id, driver_id=driver_id, restaurant=request.user)
        except (Order.DoesNotExist, Driver.DoesNotExist):
            return Response(status=status.HTTP_404_NOT_FOUND)
        except services.InvalidTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(OrderDashboardSerializer(order).data)


class UnassignOrderFromDriverView(APIView):
    """POST /api/dashboard/orders/<order_id>/unassign/ — the "drag back out
    of a driver's zone" case, before dispatch. Idempotent."""

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]

    def post(self, request, order_id):
        try:
            order = services.unassign_order_from_driver(order_id=order_id, restaurant=request.user)
        except Order.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return Response(OrderDashboardSerializer(order).data)


class BatchDispatchView(APIView):
    """POST /api/dashboard/drivers/<driver_id>/dispatch/ — transitions every
    one of that driver's currently-assigned confirmed orders to
    out_for_delivery in one atomic operation (see services.batch_dispatch).
    """

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]

    def post(self, request, driver_id):
        try:
            orders = services.batch_dispatch(driver_id=driver_id, restaurant=request.user)
        except Driver.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return Response(OrderDashboardSerializer(orders, many=True).data)


class DriverWhoAmIView(APIView):
    """GET /api/driver/me/ — resolves a driver token to a name, so the
    driver app can show "Logged in as X" and validate a pasted/linked
    token before entering the orders screen. Same purpose as the
    restaurant dashboard's DashboardWhoAmIView."""

    authentication_classes = [DriverTokenAuthentication]
    permission_classes = [IsAuthenticatedDriver]

    def get(self, request):
        return Response({"id": request.user.id, "name": request.user.name})


class DriverMyOrdersView(APIView):
    """GET /api/driver/orders/ — a driver's own currently out_for_delivery
    orders, authenticated via their own token (DriverTokenAuthentication),
    not the restaurant's dashboard token. Uses DriverOrderSerializer, not
    OrderDashboardSerializer — the driver app doesn't need deal/discount/
    driver-assignment fields, and this keeps the phone-number exposure
    scoped to its own dedicated serializer (see that class's docstring)."""

    authentication_classes = [DriverTokenAuthentication]
    permission_classes = [IsAuthenticatedDriver]

    def get(self, request):
        orders = (
            Order.objects.filter(driver=request.user, status=OrderStatus.OUT_FOR_DELIVERY)
            .select_related("drop_point__college", "student")
            .prefetch_related("items")
            .order_by("out_for_delivery_at")
        )
        return Response(DriverOrderSerializer(orders, many=True).data)


class DriverUpcomingOrdersView(APIView):
    """GET /api/driver/upcoming/ — this driver's assigned-but-not-yet-
    dispatched (confirmed) orders with their ready times, soonest first,
    so they know when to come. Own orders only."""

    authentication_classes = [DriverTokenAuthentication]
    permission_classes = [IsAuthenticatedDriver]

    def get(self, request):
        orders = (
            Order.objects.filter(driver=request.user, status=OrderStatus.CONFIRMED)
            .select_related("drop_point__college")
            .prefetch_related("items")
            .order_by("ready_at", "confirmed_at")
        )
        return Response(DriverUpcomingOrderSerializer(orders, many=True).data)


class DriverMarkDeliveredView(APIView):
    """POST /api/driver/orders/<order_id>/delivered/ — scoped to the
    authenticated driver's own assigned order, same 404-not-403 pattern as
    the restaurant dashboard's cross-restaurant scoping."""

    authentication_classes = [DriverTokenAuthentication]
    permission_classes = [IsAuthenticatedDriver]

    def post(self, request, order_id):
        order = Order.objects.filter(pk=order_id, driver=request.user).first()
        if order is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        try:
            order = services.transition_order_status(order_id=order.id, to_status=OrderStatus.DELIVERED, actor=OrderActor.DRIVER)
        except services.InvalidTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(DriverOrderSerializer(order).data)


class DriverLocationView(APIView):
    """POST /api/driver/location/ — a driver's own current position,
    called frequently (every few seconds) while their app is open in the
    foreground and they have at least one active out_for_delivery order
    (see CLAUDE.md's Driver flow Stage 4 — foreground-only by design, no
    background GPS). Lightweight on purpose: minimal validation, no audit
    trail, only the latest position is kept.

    services.update_driver_location() silently no-ops (stores nothing,
    broadcasts nothing) if the driver has no active out_for_delivery order
    right now — both to respect driver privacy off-duty and to avoid
    pointless broadcast traffic. The response's `stored` flag reflects
    that, for a caller that wants to know (the driver app itself doesn't
    currently branch on it — it already gates sending on having an active
    order client-side too — but a 200 either way keeps this endpoint from
    needing special-cased error handling for what's actually the normal
    steady state right after a driver's last delivery).
    """

    authentication_classes = [DriverTokenAuthentication]
    permission_classes = [IsAuthenticatedDriver]

    def post(self, request):
        serializer = DriverLocationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        stored = services.update_driver_location(
            driver=request.user,
            lat=serializer.validated_data["lat"],
            lng=serializer.validated_data["lng"],
        )
        return Response({"stored": stored})


class CreatePaymentIntentView(APIView):
    """POST /api/payments/create-intent/ — starts the online part of a solo
    checkout. Body: {"mode": "service_fee"|"pay_now", "restaurant_id",
    "items" (pay_now only)}. The amount is always computed here, never
    taken from the client: the service fee, or food net (live prices +
    active deal, totals.price_cart) + service fee for Pay now. Creates a
    manual-capture PaymentIntent (authorized by Stripe.js, captured when the
    restaurant accepts). The client secret goes to the client only, never
    into logs. Student auth: the intent is recorded against this student
    and only they can place an order with it."""

    authentication_classes = [StudentTokenAuthentication]
    permission_classes = [IsAuthenticatedStudent]
    throttle_classes = PAYMENT_INTENT_THROTTLES

    def post(self, request):
        serializer = PaymentIntentRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        lines = data.get("lines") if data["mode"] == "pay_now" else None
        pricing = price_cart(data["restaurant"].id, lines) if lines is not None else None
        try:
            intent, attempt = payment_checkout.start_payment(
                student=request.user, restaurant=data["restaurant"], mode=data["mode"], pricing=pricing, lines=lines,
            )
        except CheckoutPaymentError as exc:
            return Response(exc.response_data(), status=exc.status_code)
        return Response(payment_intent_response(intent, attempt, pricing))


def payment_intent_response(intent, attempt, pricing):
    return {
        "payment_intent_id": intent.id,
        "client_secret": intent.client_secret,
        "amount": attempt.amount_cents,
        "service_fee": attempt.service_fee_cents,
        "food_net": pricing.net_cents if pricing is not None else None,
        "currency": attempt.currency,
        "publishable_key": settings.STRIPE_PUBLISHABLE_KEY,
    }


class PaymentConfigView(APIView):
    """GET /api/payments/config/ — the fee amount/currency, no Stripe call.
    Lets the cart/checkout screens show the fee (and whether a referral
    credit will cover it) before checkout without creating a throwaway
    PaymentIntent just to read a number back.

    Now requires student auth (was AllowAny) — reading a *student's own*
    credit balance needs to know which student. Not a behavior change in
    practice: RequireAuth already gates the whole app before either of this
    endpoint's two callers (CartScreen, CheckoutScreen) is ever reachable.
    """

    authentication_classes = [StudentTokenAuthentication]
    permission_classes = [IsAuthenticatedStudent]

    def get(self, request):
        has_credit = request.user.free_service_fee_credits > 0
        return Response(
            {
                "amount": settings.SERVICE_FEE_CENTS,
                "currency": settings.SERVICE_FEE_CURRENCY,
                "credit_available": has_credit,
                "amount_due": 0 if has_credit else settings.SERVICE_FEE_CENTS,
            }
        )
