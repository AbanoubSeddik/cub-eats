from django.core.exceptions import ValidationError
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed

from .models import Driver, Restaurant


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
            # Deliberately not filtered by is_active: a closed restaurant
            # must still be able to reach its own dashboard, or self-service
            # reopening (see the toggle-active endpoint) would be
            # impossible — is_active is enforced only where it actually
            # matters (student-facing browsing/ordering).
            restaurant = Restaurant.objects.get(dashboard_token=token)
        except (Restaurant.DoesNotExist, ValueError, ValidationError):
            # dashboard_token is a UUIDField: a syntactically-invalid UUID
            # (e.g. a mistyped paste) raises Django's ValidationError, not
            # ValueError — must be caught the same way as "no such token" or
            # it escapes as an unhandled 500 instead of a clean 401.
            raise AuthenticationFailed("Invalid dashboard token")

        return (restaurant, None)


class DriverTokenAuthentication(BaseAuthentication):
    """A driver's own auth via `Authorization: Bearer <driver.token>` — same
    magic-link pattern as DashboardTokenAuthentication above, just for the
    driver's own token instead of the restaurant's. Unlike that one, this
    DOES filter by is_active: a driver removed from the roster should be
    locked out immediately (a closed *restaurant* still needs its own
    dashboard to reopen itself, but a removed driver has no equivalent
    self-service need)."""

    keyword = "Bearer"

    def authenticate(self, request):
        auth_header = request.META.get("HTTP_AUTHORIZATION", "")
        if not auth_header.startswith(f"{self.keyword} "):
            return None

        token = auth_header[len(self.keyword) + 1 :].strip()
        try:
            driver = Driver.objects.select_related("restaurant").get(token=token, is_active=True)
        except (Driver.DoesNotExist, ValueError, ValidationError):
            raise AuthenticationFailed("Invalid driver token")

        return (driver, None)
