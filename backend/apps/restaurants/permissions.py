from rest_framework.permissions import BasePermission

from .models import Driver, Restaurant


class IsDashboardRestaurant(BasePermission):
    """Passes only when DashboardTokenAuthentication resolved request.user
    to a Restaurant (it isn't a Django auth User, so IsAuthenticated can't
    be used here)."""

    def has_permission(self, request, view):
        return isinstance(request.user, Restaurant)


class IsAuthenticatedDriver(BasePermission):
    """Passes only when DriverTokenAuthentication resolved request.user to
    a Driver — same reasoning as IsDashboardRestaurant above."""

    def has_permission(self, request, view):
        return isinstance(request.user, Driver)
