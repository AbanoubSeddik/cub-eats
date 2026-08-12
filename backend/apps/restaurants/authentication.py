from django.core.exceptions import ValidationError
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed

from .models import Restaurant


class DashboardTokenAuthentication(BaseAuthentication):
    """Restaurant dashboard auth via `Authorization: Bearer <dashboard_token>`.

    Deliberately header-based rather than URL-based (unlike the WebSocket
    channel, which has no choice — browsers can't set custom headers on a WS
    handshake): headers don't end up in Daphne/Django's default request
    logs the way a path segment would.
    """

    keyword = "Bearer"

    def authenticate(self, request):
        auth_header = request.META.get("HTTP_AUTHORIZATION", "")
        if not auth_header.startswith(f"{self.keyword} "):
            return None

        token = auth_header[len(self.keyword) + 1 :].strip()
        try:
            restaurant = Restaurant.objects.get(dashboard_token=token, is_active=True)
        except (Restaurant.DoesNotExist, ValueError, ValidationError):
            # dashboard_token is a UUIDField: a syntactically-invalid UUID
            # (e.g. a mistyped paste) raises Django's ValidationError, not
            # ValueError — must be caught the same way as "no such token" or
            # it escapes as an unhandled 500 instead of a clean 401.
            raise AuthenticationFailed("Invalid dashboard token")

        return (restaurant, None)
