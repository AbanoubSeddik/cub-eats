from django.conf import settings
from django.utils.cache import patch_cache_control, patch_vary_headers
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Audience
from .services import flags_for, principal_of

# ?app= value each frontend sends → audience.
APP_AUDIENCE = {
    "student": Audience.STUDENTS,
    "dashboard": Audience.RESTAURANTS,
    "driver": Audience.DRIVERS,
}


def _soft_principal(request, audience):
    """The caller's principal for percentage rollout, or None.

    Never fails the request: a missing, expired or wrong-type token just
    means "anonymous" (flags gate no security, and a 401 here would make
    the student app log out over a cosmetic request). Only the token type
    that matches ?app= is tried.
    """
    header = request.META.get("HTTP_AUTHORIZATION", "")
    if not header.startswith("Bearer "):
        return None
    raw = header[len("Bearer "):].strip()
    if not raw:
        return None
    if audience == Audience.STUDENTS:
        from apps.students.models import StudentSession

        session = StudentSession.get_active(raw)
        return session.student if session else None
    if audience == Audience.RESTAURANTS:
        from apps.restaurants.authentication import restaurant_for_token

        return restaurant_for_token(raw)
    if audience == Audience.DRIVERS:
        from apps.restaurants.authentication import driver_for_token

        return driver_for_token(raw)
    return None


class FeatureFlagsView(APIView):
    """GET /api/features/?app=student|dashboard|driver

    Public on purpose (route-walk PUBLIC_ROUTES): returns only on/off
    booleans for UI features, never personal data, and flags gate no
    security — server-side checks stay authoritative. An optional bearer
    token only makes percentage rollouts stable per user.

    Cache-friendly: anonymous answers are `public`, personalised ones
    `private`; both short-lived and `Vary: Authorization`.
    """

    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        audience = APP_AUDIENCE.get(request.query_params.get("app", ""))
        principal = _soft_principal(request, audience)
        principal_audience, identity = principal_of(principal)
        if principal_audience != audience:
            identity = None
        ttl = settings.FEATURE_FLAG_CLIENT_TTL_SECONDS
        response = Response(
            {
                "audience": audience or Audience.ALL,
                "flags": flags_for(audience, identity),
                "refresh_seconds": ttl,
            }
        )
        if identity is None:
            patch_cache_control(response, public=True, max_age=min(ttl, 60))
        else:
            patch_cache_control(response, private=True, max_age=min(ttl, 60))
        patch_vary_headers(response, ["Authorization"])
        return response
