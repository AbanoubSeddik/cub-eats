from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.orders.serializers import OrderCreateSerializer
from apps.orders.throttling import OrderPlacementThrottle
from apps.orders.totals import price_cart
from apps.orders.views import (
    client_payment_intent_id,
    payment_intent_response,
    place_order_with_payment,
    releasing_on_error,
    resolve_validated_items,
)
from apps.payments import checkout as payment_checkout
from apps.payments.checkout import CheckoutPaymentError, release_unused_authorization
from apps.payments.throttling import PAYMENT_INTENT_THROTTLES
from apps.students.authentication import StudentTokenAuthentication
from apps.students.permissions import IsAuthenticatedStudent

from . import services
from .models import GroupMember, GroupOrder, GroupStatus
from .serializers import (
    CartLineAddSerializer,
    CartLineUpdateSerializer,
    GroupCheckoutSerializer,
    GroupCreateSerializer,
    GroupPaymentIntentSerializer,
    GroupUpdateSerializer,
    group_preview,
    group_state,
)
from .throttling import GroupCartThrottle, GroupCreateThrottle


def _error(exc):
    return Response({"detail": exc.detail}, status=exc.status_code)


class _GroupView(APIView):
    """Student-authenticated; resolves <code> → group (+ the requester's
    membership). Scoping rule, same 404-not-403 posture as the rest of the
    codebase: an unknown code is a 404, and every member-only endpoint
    (cart, lock, checkout, …) is also a 404 for an authenticated
    non-member — only GET (preview) and join are reachable without
    membership, which is exactly what holding the code is for."""

    authentication_classes = [StudentTokenAuthentication]
    permission_classes = [IsAuthenticatedStudent]

    def get_group(self, code):
        return GroupOrder.objects.select_related("restaurant", "drop_point__college").filter(code=code).first()

    def get_member(self, group, student):
        return GroupMember.objects.select_related("student").filter(group=group, student=student).first()

    def member_or_404(self, request, code):
        group = self.get_group(code)
        member = self.get_member(group, request.user) if group else None
        return group, member

    def state_response(self, request, group, member, status_code=status.HTTP_200_OK):
        group.refresh_from_db()
        data = group_state(group, request=request)
        data["is_member"] = True
        data["me"] = {"member_id": member.id, "is_host": member.student_id == group.host_id}
        return Response(data, status=status_code)


class GroupCreateView(_GroupView):
    """POST /api/groups/ — start a group order (the requester is the host)."""

    throttle_classes = [GroupCreateThrottle]

    def post(self, request):
        serializer = GroupCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            group = services.create_group(
                host=request.user,
                restaurant=data["restaurant"],
                drop_point_id=data["drop_point_id"],
                custom_lat=data["custom_lat"],
                custom_lng=data["custom_lng"],
                custom_address=data["custom_address"],
                delivery_slot=data["delivery_slot"],
                scheduled_for=data["scheduled_for"],
                items=data["resolved_items"],
            )
        except services.GroupError as exc:
            return _error(exc)
        return self.state_response(request, group, group.members.get(student=request.user), status.HTTP_201_CREATED)


class GroupDetailView(_GroupView):
    """GET /api/groups/<code>/ — full live state for a member; a minimal
    preview (restaurant, host's display name, headcount, joinable) for an
    authenticated non-member holding the code. PATCH (host only) changes
    the proposed delivery slot."""

    def get(self, request, code):
        group = self.get_group(code)
        if group is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        services.expire_if_idle(group.id)
        group.refresh_from_db()
        member = self.get_member(group, request.user)
        if member is None:
            from django.conf import settings

            joinable = group.status == GroupStatus.OPEN and group.members.count() < settings.GROUP_MAX_MEMBERS
            return Response(group_preview(group, joinable=joinable))
        return self.state_response(request, group, member)

    def patch(self, request, code):
        group, member = self.member_or_404(request, code)
        if member is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        serializer = GroupUpdateSerializer(data=request.data, context={"group": group})
        serializer.is_valid(raise_exception=True)
        try:
            services.update_slot(
                group_id=group.id, member=member,
                delivery_slot=serializer.validated_data["delivery_slot"],
                scheduled_for=serializer.validated_data["scheduled_for"],
            )
        except services.GroupError as exc:
            return _error(exc)
        return self.state_response(request, group, member)


class GroupJoinView(_GroupView):
    """POST /api/groups/<code>/join/ — idempotent."""

    throttle_classes = [GroupCartThrottle]

    def post(self, request, code):
        group = self.get_group(code)
        if group is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        try:
            member = services.join_group(group_id=group.id, student=request.user)
        except services.GroupError as exc:
            return _error(exc)
        return self.state_response(request, group, member)


class GroupLeaveView(_GroupView):
    def post(self, request, code):
        group, member = self.member_or_404(request, code)
        if member is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        try:
            services.leave_group(group_id=group.id, member=member)
        except services.GroupError as exc:
            return _error(exc)
        return Response(status=status.HTTP_204_NO_CONTENT)


class GroupItemsView(_GroupView):
    """POST /api/groups/<code>/items/ — add a line to the shared cart,
    owned by (tagged with) the requesting member."""

    throttle_classes = [GroupCartThrottle]

    def post(self, request, code):
        group, member = self.member_or_404(request, code)
        if member is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        serializer = CartLineAddSerializer(data=request.data, context={"group": group})
        serializer.is_valid(raise_exception=True)
        sellable, quantity, notes = serializer.validated_data["resolved"]
        try:
            services.add_line(group_id=group.id, member=member, sellable=sellable, quantity=quantity, notes=notes)
        except services.GroupError as exc:
            return _error(exc)
        return self.state_response(request, group, member, status.HTTP_201_CREATED)


class GroupItemDetailView(_GroupView):
    """PATCH (own line: quantity/notes) / DELETE (own line, or any line for
    the host) /api/groups/<code>/items/<id>/."""

    throttle_classes = [GroupCartThrottle]

    def patch(self, request, code, line_id):
        group, member = self.member_or_404(request, code)
        if member is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        serializer = CartLineUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            services.update_line(group_id=group.id, member=member, line_id=line_id, **serializer.validated_data)
        except services.GroupError as exc:
            return _error(exc)
        return self.state_response(request, group, member)

    def delete(self, request, code, line_id):
        group, member = self.member_or_404(request, code)
        if member is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        try:
            services.remove_line(group_id=group.id, member=member, line_id=line_id)
        except services.GroupError as exc:
            return _error(exc)
        return self.state_response(request, group, member)


def _host_action(action):
    class View(_GroupView):
        def post(self, request, code):
            group, member = self.member_or_404(request, code)
            if member is None:
                return Response(status=status.HTTP_404_NOT_FOUND)
            try:
                action(group_id=group.id, member=member)
            except services.GroupError as exc:
                return _error(exc)
            return self.state_response(request, group, member)

    View.__name__ = f"Group{action.__name__.title().replace('_', '')}View"
    return View


GroupLockView = _host_action(services.lock_group)
GroupUnlockView = _host_action(services.unlock_group)
GroupCancelView = _host_action(services.cancel_group)


class GroupCheckoutView(_GroupView):
    """POST /api/groups/<code>/checkout/ — the host places ONE order
    containing every member's lines, each snapshotted with its
    contributor's name, paying either the service fee (cash/card on
    delivery — friends settle up via the per-person subtotals) or the full
    order online ("Pay now", only if the restaurant has charges_enabled).

    Re-validation is deliberately not bespoke: the locked cart is turned
    into an ordinary order payload and run through the very same
    OrderCreateSerializer a solo order uses, then the same
    orders.views.place_order_with_payment (payment verification against
    the group's own PaymentAttempt — an intent started for this group's
    locked cart — authorization release on any failure, replay
    protection). Same OrderPlacementThrottle bucket as PlaceOrderView.

    The old "fee charged, order rejected" gap is closed: nothing is
    captured until the restaurant accepts, and any rejection here releases
    the authorization."""

    throttle_classes = [OrderPlacementThrottle]

    def post(self, request, code):
        payment_intent_id = client_payment_intent_id(request)
        with releasing_on_error(payment_intent_id, request.user):
            return self._checkout(request, code, payment_intent_id)

    def _checkout(self, request, code, payment_intent_id):
        group, member = self.member_or_404(request, code)
        if member is None:
            return Response(status=status.HTTP_404_NOT_FOUND)

        def fail(response):
            release_unused_authorization(payment_intent_id, request.user)
            return response

        if group.host_id != request.user.id:
            return Response({"detail": "Only the host can check out."}, status=status.HTTP_403_FORBIDDEN)
        if group.status != GroupStatus.LOCKED:
            detail = "Lock the cart before checking out." if group.status == GroupStatus.OPEN else "This group order has ended."
            return fail(Response({"detail": detail}, status=status.HTTP_409_CONFLICT))

        lines = services.cart_lines_for_checkout(group)
        if not lines:
            return fail(Response({"detail": "The cart is empty."}, status=status.HTTP_400_BAD_REQUEST))

        checkout = GroupCheckoutSerializer(data=request.data)
        if not checkout.is_valid():
            return fail(Response(checkout.errors, status=status.HTTP_400_BAD_REQUEST))
        choice = checkout.validated_data

        serializer = OrderCreateSerializer(data=order_payload(group, lines, choice))
        if not serializer.is_valid():
            return fail(Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST))
        data = serializer.validated_data

        contributors = [(line.member.student, line.member.display_name) for line in lines]
        expected_line_ids = [line.id for line in lines]

        def finalize(place_order_kwargs):
            return services.finalize_checkout(
                group_id=group.id, host=request.user, expected_line_ids=expected_line_ids,
                place_order_kwargs=place_order_kwargs,
            )

        return place_order_with_payment(
            student=request.user, restaurant=group.restaurant, data=data,
            items=resolve_validated_items(serializer, contributors), group=group, finalize=finalize,
        )


def order_payload(group, lines, choice):
    payload = {
        "restaurant_id": group.restaurant_id,
        "payment_method": choice.get("payment_method", "cash"),
        "payment_intent_id": choice.get("payment_intent_id"),
        "delivery_slot_id": choice.get("delivery_slot_id"),
        "scheduled_for": choice.get("scheduled_for"),
        "source": choice.get("source") or "",
        "items": [
            {"bundle_id": line.bundle_id, "quantity": line.quantity, "notes": line.notes}
            if line.bundle_id
            else {"menu_item_id": line.menu_item_id, "quantity": line.quantity, "notes": line.notes}
            for line in lines
        ],
    }
    if group.drop_point_id:
        payload["drop_point_id"] = group.drop_point_id
    else:
        payload.update(custom_lat=float(group.custom_lat), custom_lng=float(group.custom_lng), custom_address=group.custom_address)
    return payload


class GroupPaymentIntentView(_GroupView):
    """POST /api/groups/<code>/payment-intent/ — host only, cart locked.
    Body: {"mode": "service_fee"|"pay_now"}. Pay now is priced from the
    group's own locked cart (validated exactly like checkout will), never
    from client-supplied items; the intent is recorded against this group
    so only this group's checkout can use it. Throttled like the solo
    endpoint (per student + per IP)."""

    throttle_classes = PAYMENT_INTENT_THROTTLES

    def post(self, request, code):
        group, member = self.member_or_404(request, code)
        if member is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        if group.host_id != request.user.id:
            return Response({"detail": "Only the host can pay."}, status=status.HTTP_403_FORBIDDEN)
        if group.status != GroupStatus.LOCKED:
            return Response({"detail": "Lock the cart before paying."}, status=status.HTTP_409_CONFLICT)
        lines = services.cart_lines_for_checkout(group)
        if not lines:
            return Response({"detail": "The cart is empty."}, status=status.HTTP_400_BAD_REQUEST)

        mode_serializer = GroupPaymentIntentSerializer(data=request.data)
        mode_serializer.is_valid(raise_exception=True)
        mode = mode_serializer.validated_data["mode"]

        pricing = priced_lines = None
        if mode == "pay_now":
            serializer = OrderCreateSerializer(data=order_payload(group, lines, {"payment_method": "online"}))
            serializer.is_valid(raise_exception=True)
            priced_lines = resolve_validated_items(serializer)
            pricing = price_cart(group.restaurant_id, priced_lines)
        try:
            intent, attempt = payment_checkout.start_payment(
                student=request.user, restaurant=group.restaurant, mode=mode, pricing=pricing, group=group,
                lines=priced_lines,
            )
        except CheckoutPaymentError as exc:
            return Response(exc.response_data(), status=exc.status_code)
        return Response(payment_intent_response(intent, attempt, pricing))
