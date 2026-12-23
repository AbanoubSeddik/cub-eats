from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed

from .models import Driver, Restaurant
from .tokens import hash_token


def restaurant_for_token(raw_token):
    """The Restaurant whose dashboard link this raw token is, or None.
    A unique-index lookup on the SHA-256 of the token — no plaintext token
    is stored and no per-row comparison happens (see tokens.py)."""
    if not raw_token:
        return None
    return Restaurant.objects.filter(dashboard_token_hash=hash_token(raw_token)).first()


def driver_for_token(raw_token):
    """The *active* Driver for this raw token, or None (inactive drivers are
    locked out — see DriverTokenAuthentication)."""
    if not raw_token:
        return None
    return Driver.objects.select_related("restaurant").filter(token_hash=hash_token(raw_token), is_active=True).first()


class DashboardTokenAuthentication(BaseAuthentication):
    """Restaurant dashboard auth via `Authorization: Bearer <dashboard_token>`.

    Deliberately header-based rather than URL-based: headers don't end up in
    Daphne/Django's default request logs the way a path segment would. The
    WebSocket channel (where browsers can't set headers) uses a short-lived
    single-use ticket minted from this token instead (apps/realtime/).
    """

    keyword = "Bearer"

    def authenticate(self, request):
        auth_header = request.META.get("HTTP_AUTHORIZATION", "")
        if not auth_header.startswith(f"{self.keyword} "):
            return None

        token = auth_header[len(self.keyword) + 1 :].strip()
        # Deliberately not filtered by is_active: a closed restaurant must
        # still be able to reach its own dashboard, or self-service
        # reopening (see the toggle-active endpoint) would be impossible —
        # is_active is enforced only where it actually matters
        # (student-facing browsing/ordering). Any malformed token simply
        # hashes to something that matches nothing → clean 401.
        restaurant = restaurant_for_token(token)
        if restaurant is None:
            raise AuthenticationFailed("Invalid dashboard token")

        return (restaurant, None)

    def authenticate_header(self, request):
        # Makes DRF answer a bad/missing token with 401 + WWW-Authenticate
        # instead of 403 (DRF only uses 401 when this returns a value).
        return self.keyword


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
        driver = driver_for_token(token)
        if driver is None:
            raise AuthenticationFailed("Invalid driver token")

        return (driver, None)

    def authenticate_header(self, request):
        return self.keyword
