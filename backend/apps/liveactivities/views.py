"""Student endpoints for the iOS Live Activity (see CLAUDE.md "iOS Live
Activity & widget"). Same visibility rule as order detail
(apps/orders/access.py): the order's student or a member of its group
order; anyone else 404, no/invalid token 401."""

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.orders.access import orders_visible_to_student
from apps.students.authentication import StudentTokenAuthentication
from apps.students.permissions import IsAuthenticatedStudent

from . import apns, content, services
from .serializers import LiveActivityTokenSerializer
from .throttling import LiveActivityTokenThrottle


def _visible_order(request, order_id):
    return (
        orders_visible_to_student(request.user.pk)
        .select_related("restaurant", "drop_point__college", "driver")
        .filter(pk=order_id)
        .first()
    )


class LiveActivitySnapshotView(APIView):
    """GET /api/live-activities/orders/<id>/ — the attributes and current
    content-state the app hands to ActivityKit (the exact JSON the APNs
    sender would push), plus whether the activity should still be running."""

    authentication_classes = [StudentTokenAuthentication]
    permission_classes = [IsAuthenticatedStudent]

    def get(self, request, order_id):
        order = _visible_order(request, order_id)
        if order is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return Response(
            {
                "attributes": content.attributes(order),
                "content_state": content.content_state(order),
                "active": not content.is_ending(order),
                "restaurant_id": order.restaurant_id,
                "push_updates": apns.disabled_reason() is None,
            }
        )


class LiveActivityTokenView(APIView):
    """POST /api/live-activities/orders/<id>/token/ ``{"token": "<hex>"}`` —
    register (or rotate) this device's activity push token. DELETE drops
    it. 204 either way; 400 for a bad token or an order that has ended."""

    authentication_classes = [StudentTokenAuthentication]
    permission_classes = [IsAuthenticatedStudent]
    throttle_classes = [LiveActivityTokenThrottle]

    def post(self, request, order_id):
        order = _visible_order(request, order_id)
        if order is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        serializer = LiveActivityTokenSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if content.is_ending(order):
            return Response({"detail": "This order is no longer active."}, status=status.HTTP_400_BAD_REQUEST)
        services.register_token(order=order, student=request.user, token=serializer.validated_data["token"])
        return Response(status=status.HTTP_204_NO_CONTENT)

    def delete(self, request, order_id):
        order = _visible_order(request, order_id)
        if order is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        services.unregister_token(order=order, student=request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)
