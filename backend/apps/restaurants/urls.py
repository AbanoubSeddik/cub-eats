from django.urls import path

from .views import DashboardMenuItemDetailView, DashboardMenuItemsView, RestaurantListView, RestaurantMenuView

urlpatterns = [
    path("restaurants/", RestaurantListView.as_view(), name="restaurant-list"),
    path("restaurants/<int:pk>/menu/", RestaurantMenuView.as_view(), name="restaurant-menu"),
    path("dashboard/menu-items/", DashboardMenuItemsView.as_view(), name="dashboard-menu-items"),
    path("dashboard/menu-items/<int:pk>/", DashboardMenuItemDetailView.as_view(), name="dashboard-menu-item-detail"),
]
