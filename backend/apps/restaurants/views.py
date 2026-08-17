from rest_framework.generics import ListAPIView, RetrieveAPIView
from rest_framework.permissions import AllowAny

from .models import Restaurant
from .serializers import RestaurantListSerializer, RestaurantMenuSerializer


class RestaurantListView(ListAPIView):
    """GET /api/restaurants/ — all restaurants, for menu browsing. Closed
    restaurants stay in the list (is_active is surfaced in the serializer so
    the frontend can badge/dim them) rather than being hidden outright —
    ordering is blocked server-side at OrderCreateSerializer instead."""

    permission_classes = [AllowAny]
    serializer_class = RestaurantListSerializer
    queryset = Restaurant.objects.all().order_by("-is_active", "name")


class RestaurantMenuView(RetrieveAPIView):
    """GET /api/restaurants/<id>/menu/ — one restaurant's available items.
    Viewable even when closed (see RestaurantListView) so a student can
    still see what a closed restaurant offers; the frontend blocks adding
    to cart and the backend blocks order placement."""

    permission_classes = [AllowAny]
    serializer_class = RestaurantMenuSerializer
    queryset = Restaurant.objects.all().prefetch_related("menu_items")
