from django.db import connection
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView


class HealthView(APIView):
    """GET /api/health/ — liveness + DB reachability for a load balancer /
    uptime monitor. Public by design (listed in the route-walk allowlist),
    reveals nothing beyond "up"/"down". Exempt from SECURE_SSL_REDIRECT
    (see settings) so plain-HTTP LB health probes don't get a 301."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = []

    def get(self, request):
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
        except Exception:  # noqa: BLE001 — any DB failure is just "down"
            return Response({"status": "down"}, status=503)
        return Response({"status": "ok"})
