"""Student + restaurant endpoints for ratings and problem reports.

Every view declares its own authentication/permission classes (deny by
default regardless of the global DRF defaults). Student views resolve the
order through orders.access.orders_visible_to_student — the payer or a
member of the group order — so anyone else gets 404, never 403.
"""

from django.conf import settings
from rest_framework import status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.orders.access import orders_visible_to_student
from apps.restaurants.authentication import DashboardTokenAuthentication
from apps.restaurants.permissions import IsDashboardRestaurant
from apps.students.authentication import StudentTokenAuthentication
from apps.students.permissions import IsAuthenticatedStudent

from . import analytics, services
from .images import PhotoValidationError, sanitize_photo
from .models import RATING_TAGS, OrderRating, ProblemReport, ProblemStatus
from .serializers import RatingInputSerializer, ReportInputSerializer, rating_data, report_data, report_summary
from .throttling import FeedbackReadThrottle, ProblemReportThrottle, RatingThrottle


def _error(exc: services.FeedbackError):
    return Response({"detail": exc.message, "code": exc.code}, status=exc.status)


class _StudentOrderView(APIView):
    authentication_classes = [StudentTokenAuthentication]
    permission_classes = [IsAuthenticatedStudent]

    def get_order(self, request, order_id):
        return orders_visible_to_student(request.user.pk).filter(pk=order_id).first()


class OrderFeedbackView(_StudentOrderView):
    """GET /api/orders/<id>/feedback/ — everything the tracking screen needs:
    can I rate / my rating, can I report (which categories) / my reports,
    and the order lines (ids) for the "missing items" picker."""

    throttle_classes = [FeedbackReadThrottle]

    def get(self, request, order_id):
        order = self.get_order(request, order_id)
        if order is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        student = request.user
        rating = OrderRating.objects.filter(order=order, student=student).first()
        mine = ProblemReport.objects.filter(order=order, reporter=student).prefetch_related("items__order_item")
        blocker = services.report_blocker(order, student)
        other_open = ProblemReport.objects.filter(order=order, status=ProblemStatus.OPEN).exclude(reporter=student).exists()
        return Response(
            {
                "order_id": order.id,
                "order_status": order.status,
                "is_payer": order.student_id == student.pk,
                "rating": rating_data(rating),
                "can_rate": rating is None and services.rating_window_open(order),
                "tags": {value: [{"key": k, "label": v} for k, v in tags.items()] for value, tags in RATING_TAGS.items()},
                "report": {
                    "can_report": blocker is None,
                    "blocked_reason": blocker[1] if blocker else "",
                    "blocked_code": blocker[0] if blocker else "",
                    "allowed_categories": services.allowed_categories(order) if blocker is None else [],
                    "other_member_report_open": other_open,
                },
                "reports": [report_data(r) for r in mine],
                "lines": [{"id": item.id, "name": item.name, "quantity": item.quantity} for item in order.items.all()],
                "photo_max_bytes": settings.FEEDBACK_PHOTO_MAX_BYTES,
            }
        )


class OrderRatingView(_StudentOrderView):
    """PUT /api/orders/<id>/rating/ — create or (within 24 h) edit my rating."""

    throttle_classes = [RatingThrottle]

    def put(self, request, order_id):
        order = self.get_order(request, order_id)
        if order is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        serializer = RatingInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            rating, created = services.rate_order(
                student=request.user, order=order, value=data["value"], tags=data["tags"], comment=data["comment"],
            )
        except services.FeedbackError as exc:
            return _error(exc)
        return Response(rating_data(rating), status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class ProblemReportCreateView(_StudentOrderView):
    """POST /api/orders/<id>/problem-reports/ — multipart (optional photo)."""

    throttle_classes = [ProblemReportThrottle]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def post(self, request, order_id):
        order = self.get_order(request, order_id)
        if order is None:
            return Response(status=status.HTTP_404_NOT_FOUND)
        # Refuse oversized bodies before DRF parses (and spools) them.
        try:
            length = int(request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:
            length = 0
        if length > settings.FEEDBACK_PHOTO_MAX_BYTES + 64 * 1024:
            return Response({"photo": ["The photo is too large (max 5 MB)."]}, status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)
        serializer = ReportInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        photo = None
        if data.get("photo") is not None:
            try:
                photo = sanitize_photo(data["photo"])
            except PhotoValidationError as exc:
                return Response({"photo": [str(exc)]}, status=status.HTTP_400_BAD_REQUEST)
        lines = [services.ReportLine(line["order_item_id"], line["quantity"]) for line in data["items"]]
        try:
            report = services.file_report(
                student=request.user, order=order, category=data["category"], description=data["description"],
                lines=lines, photo=photo,
            )
        except services.FeedbackError as exc:
            return _error(exc)
        return Response(report_data(report), status=status.HTTP_201_CREATED)


class MyFeedbackView(APIView):
    """GET /api/feedback/mine/ — compact rating/report state per order, for
    the history list (one request instead of one per order)."""

    authentication_classes = [StudentTokenAuthentication]
    permission_classes = [IsAuthenticatedStudent]
    throttle_classes = [FeedbackReadThrottle]

    def get(self, request):
        result = {}
        for rating in OrderRating.objects.filter(student=request.user).only("order_id", "value", "tags"):
            result.setdefault(str(rating.order_id), {"rating": None, "report": None})["rating"] = {
                "value": rating.value, "tags": rating.tags,
            }
        for report in ProblemReport.objects.filter(reporter=request.user).order_by("created_at"):
            result.setdefault(str(report.order_id), {"rating": None, "report": None})["report"] = report_summary(report)
        return Response(result)


class DashboardOrderFeedbackView(APIView):
    """GET /api/dashboard/feedback/?order_ids=1,2,3 — rating (👍/👎 + tags)
    and reported-problem category per order for the History tab. Only this
    restaurant's orders (others are silently absent); no comments,
    descriptions or photos."""

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]
    MAX_IDS = 200

    def get(self, request):
        raw = request.query_params.get("order_ids", "")
        try:
            ids = [int(part) for part in raw.split(",") if part.strip()]
        except ValueError:
            return Response({"detail": "order_ids must be comma-separated integers."}, status=status.HTTP_400_BAD_REQUEST)
        if len(ids) > self.MAX_IDS or any(not 1 <= i <= 2**63 - 1 for i in ids):
            return Response({"detail": f"At most {self.MAX_IDS} order ids."}, status=status.HTTP_400_BAD_REQUEST)
        data = analytics.order_feedback_for_restaurant(request.user, ids)
        return Response({str(pk): value for pk, value in data.items()})


class DashboardFeedbackAnalyticsView(APIView):
    """GET /api/dashboard/analytics/feedback/ — % 👍 and top complaints."""

    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]

    def get(self, request):
        return Response(analytics.restaurant_feedback_summary(request.user))
