from rest_framework.generics import ListAPIView, RetrieveAPIView
from rest_framework.permissions import AllowAny

from .models import Restaurant
from .serializers import RestaurantListSerializer, RestaurantMenuSerializer


class RestaurantListView(ListAPIView):
    """GET /api/restaurants/ — active restaurants, for menu browsing."""

    permission_classes = [AllowAny]
    serializer_class = RestaurantListSerializer
    queryset = Restaurant.objects.filter(is_active=True)


class RestaurantMenuView(RetrieveAPIView):
    """GET /api/restaurants/<id>/menu/ — one restaurant's available items."""

    permission_classes = [AllowAny]
    serializer_class = RestaurantMenuSerializer
    queryset = Restaurant.objects.filter(is_active=True).prefetch_related("menu_items")
