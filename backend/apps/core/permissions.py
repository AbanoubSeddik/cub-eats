from rest_framework.permissions import BasePermission


class DenyByDefault(BasePermission):
    """REST_FRAMEWORK["DEFAULT_PERMISSION_CLASSES"] — rejects every
    request to any view that didn't declare its own permission_classes.

    Deliberately stricter than IsAuthenticated: this project has three
    unrelated principal types (Student / Restaurant / Driver, each with its
    own token authentication class), so "somebody is authenticated" is
    never the right policy on its own. Every view must say *who* may call
    it — IsAuthenticatedStudent / IsDashboardRestaurant /
    IsAuthenticatedDriver, or an explicit AllowAny for the intentionally
    public endpoints (which are also enumerated in
    apps/core/tests/test_route_walk.py's PUBLIC_ROUTES, so a newly added
    route fails the suite until it's consciously classified)."""

    message = "This endpoint has no access policy configured."

    def has_permission(self, request, view):
        return False
