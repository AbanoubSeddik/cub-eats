from rest_framework.permissions import BasePermission

from .models import Restaurant


class IsDashboardRestaurant(BasePermission):
    """Passes only when DashboardTokenAuthentication resolved request.user
    to a Restaurant (it isn't a Django auth User, so IsAuthenticated can't
    be used here)."""

    def has_permission(self, request, view):
        return isinstance(request.user, Restaurant)
