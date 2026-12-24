"""Dashboard endpoints for menu import (restaurant token only; every
lookup scoped to request.user — another restaurant's job is a 404).

  GET    /api/dashboard/menu-import/config/       enabled? limits, imports left today
  POST   /api/dashboard/menu-import/              multipart `files` -> 202 job (processing)
  GET    /api/dashboard/menu-import/<id>/         poll; items once ready
  DELETE /api/dashboard/menu-import/<id>/         discard the draft
  POST   /api/dashboard/menu-import/<id>/confirm/ create the reviewed items

Error bodies are always {"code": <machine code>, "detail": <fixed generic
English>}; the dashboard localizes by `code`. Provider error text is never
returned.
"""

from django.conf import settings
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from apps.restaurants.authentication import DashboardTokenAuthentication
from apps.restaurants.permissions import IsDashboardRestaurant
from apps.restaurants.serializers import MenuItemSerializer

from . import claude_client, service
from .models import MenuImportJob
from .serializers import ConfirmSerializer, MenuImportJobSerializer
from .uploads import UploadRejected, limits, prepare_uploads

GENERIC_DETAIL = {
    "not_configured": "Menu import is not configured.",
    "already_running": "An import is already in progress.",
    "daily_limit": "Daily import limit reached.",
    "not_ready": "This import can't be confirmed.",
}


def _error(code, http_status, detail=None):
    return Response({"code": code, "detail": detail or GENERIC_DETAIL.get(code, "Upload rejected.")}, status=http_status)


class MenuImportUploadThrottle(UserRateThrottle):
    """Caps upload *attempts* (each costs server CPU for image decoding),
    separate from the daily Claude-call cap enforced in service. Keyed on
    request.user.pk (Restaurant.is_authenticated is True)."""

    scope = "menu_import_upload"
    rate = "30/hour"


class _DashboardView(APIView):
    authentication_classes = [DashboardTokenAuthentication]
    permission_classes = [IsDashboardRestaurant]


def _job_response(request, job, http_status=status.HTTP_200_OK):
    items = None
    if job.status == MenuImportJob.Status.READY and job.result:
        items = service.annotate_duplicates(job.result.get("items", []), request.user)
    data = MenuImportJobSerializer(job, context={"items": items}).data
    return Response(data, status=http_status)


class MenuImportConfigView(_DashboardView):
    def get(self, request):
        enabled = claude_client.is_configured()
        service.expire_stale_jobs(request.user)
        active = (
            MenuImportJob.objects.filter(restaurant=request.user, status__in=[MenuImportJob.Status.PROCESSING, MenuImportJob.Status.READY])
            .order_by("-created_at")
            .values_list("id", flat=True)
            .first()
        )
        return Response({
            "enabled": enabled,
            **limits(),
            "daily_limit": settings.MENU_IMPORT_DAILY_LIMIT,
            "imports_left_today": service.imports_left_today(request.user) if enabled else 0,
            # Lets the dashboard resume a running/unreviewed import after a reload.
            "active_job_id": active if enabled else None,
        })


class MenuImportCreateView(_DashboardView):
    parser_classes = [MultiPartParser]
    throttle_classes = [MenuImportUploadThrottle]

    def post(self, request):
        if not claude_client.is_configured():
            return _error("not_configured", status.HTTP_503_SERVICE_UNAVAILABLE)
        try:
            source = prepare_uploads(request.FILES.getlist("files"))
        except UploadRejected as exc:
            return _error(exc.code, status.HTTP_400_BAD_REQUEST)
        try:
            job = service.start_import(request.user, source)
        except service.MenuImportRejected as exc:
            return _error(exc.code, exc.status)
        job.refresh_from_db()
        return _job_response(request, job, status.HTTP_202_ACCEPTED)


class MenuImportJobDetailView(_DashboardView):
    def get(self, request, pk):
        service.expire_stale_jobs(request.user)
        job = get_object_or_404(MenuImportJob, pk=pk, restaurant=request.user)
        return _job_response(request, job)

    def delete(self, request, pk):
        job = get_object_or_404(MenuImportJob, pk=pk, restaurant=request.user)
        if job.status in (MenuImportJob.Status.PROCESSING, MenuImportJob.Status.READY):
            job.status = MenuImportJob.Status.DISCARDED
            job.result = None  # drop the draft
            job.save(update_fields=["status", "result"])
        return Response(status=status.HTTP_204_NO_CONTENT)


class MenuImportConfirmView(_DashboardView):
    # JSON only: avoids the QueryDict/ListSerializer multipart quirk
    # documented in CLAUDE.md ("Bundle meals").
    parser_classes = [JSONParser]

    def post(self, request, pk):
        job = get_object_or_404(MenuImportJob, pk=pk, restaurant=request.user)
        if job.status != MenuImportJob.Status.READY:
            return _error("not_ready", status.HTTP_409_CONFLICT)
        payload = ConfirmSerializer(data=request.data)
        if not payload.is_valid():
            return Response({"code": "invalid", "detail": "Invalid items.", "errors": payload.errors}, status=status.HTTP_400_BAD_REQUEST)
        try:
            created, errors = service.confirm_import(
                job, payload.validated_data["items"], make_available=payload.validated_data["make_available"],
            )
        except service.MenuImportRejected as exc:
            return _error(exc.code, exc.status)
        if errors:
            return Response({"code": "invalid_rows", "detail": "Some items are invalid.", "rows": errors}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            {"created": MenuItemSerializer(created, many=True, context={"request": request}).data},
            status=status.HTTP_201_CREATED,
        )
