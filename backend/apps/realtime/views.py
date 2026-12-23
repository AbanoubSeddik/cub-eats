"""POST endpoints that mint WebSocket tickets (see tickets.py).

Each is authenticated with the caller's normal bearer token (header, never
URL) and returns {"ticket", "expires_in"}. Clients must fetch a fresh
ticket for every connect *and every reconnect* — a ticket works once.

- POST /api/ws-tickets/restaurant/      dashboard token  → /ws/restaurant/?ticket=
- POST /api/ws-tickets/driver/          driver token     → /ws/driver/?ticket=
- POST /api/ws-tickets/orders/<id>/     student token    → /ws/orders/<id>/?ticket=
- POST /api/ws-tickets/groups/<code>/   student token    → /ws/groups/?ticket=

Order/group tickets are only issued to the order's student or a current
group member (404 otherwise, the same as the REST endpoints), so an order
id or group code alone never gets anyone a live feed.
"""

from rest_framework import status
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

from apps.groups.models import GroupMember
from apps.orders.access import student_can_view_order
from apps.restaurants.authentication import DashboardTokenAuthentication, DriverTokenAuthentication
from apps.restaurants.permissions import IsAuthenticatedDriver, IsDashboardRestaurant
from apps.students.authentication import StudentTokenAuthentication
from apps.students.permissions import IsAuthenticatedStudent

from . import principals
from .tickets import issue_ticket, max_age


class TicketThrottle(SimpleRateThrottle):
    """Caps ticket minting per principal (each ticket costs a cache entry).
    Keyed on the principal's *type* and pk — Restaurant 1, Driver 1 and
    Student 1 are different callers, which DRF's stock UserRateThrottle
    (pk only) would conflate."""

    scope = "ws_ticket"

    def get_cache_key(self, request, view):
        user = request.user
        return self.cache_format % {"scope": self.scope, "ident": f"{type(user).__name__}:{user.pk}"}


def _ticket_response(ticket):
    return Response({"ticket": ticket, "expires_in": max_age()}, status=status.HTTP_201_CREATED)


def _session_id(request):
    # StudentTokenAuthentication returns (student, session).
    return getattr(request.auth, "pk", None)


class RestaurantTicketView(APIView):
    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]
    throttle_classes = [TicketThrottle]

    def post(self, request):
        restaurant = request.user
        return _ticket_response(issue_ticket("restaurant", restaurant.pk, credential=principals.restaurant_credential(restaurant)))


class DriverTicketView(APIView):
    authentication_classes = [DriverTokenAuthentication]
    permission_classes = [IsAuthenticatedDriver]
    throttle_classes = [TicketThrottle]

    def post(self, request):
        driver = request.user
        return _ticket_response(issue_ticket("driver", driver.pk, credential=principals.driver_credential(driver)))


class OrderTicketView(APIView):
    authentication_classes = [StudentTokenAuthentication]
    permission_classes = [IsAuthenticatedStudent]
    throttle_classes = [TicketThrottle]

    def post(self, request, order_id):
        session_id = _session_id(request)
        if session_id is None or not student_can_view_order(request.user.pk, order_id):
            return Response(status=status.HTTP_404_NOT_FOUND)
        return _ticket_response(issue_ticket("order", request.user.pk, resource=order_id, credential=session_id))


class GroupTicketView(APIView):
    authentication_classes = [StudentTokenAuthentication]
    permission_classes = [IsAuthenticatedStudent]
    throttle_classes = [TicketThrottle]

    def post(self, request, code):
        session_id = _session_id(request)
        member = GroupMember.objects.filter(group__code=code, student=request.user).only("group_id").first()
        if session_id is None or member is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        return _ticket_response(issue_ticket("group", request.user.pk, resource=member.group_id, credential=session_id))
