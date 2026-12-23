from django.urls import path

from .views import (
    DashboardBundleDetailView,
    DashboardBundlesView,
    DashboardDealDetailView,
    DashboardDealsView,
    DashboardDeliverySlotDetailView,
    DashboardDeliverySlotsView,
    DashboardDriverDetailView,
    DashboardDriversView,
    DashboardMenuItemDetailView,
    DashboardMenuItemsView,
    RestaurantActiveDealView,
    RestaurantListView,
    RestaurantMenuView,
    RestaurantSlotsView,
)

urlpatterns = [
    path("restaurants/", RestaurantListView.as_view(), name="restaurant-list"),
    path("restaurants/<int:pk>/menu/", RestaurantMenuView.as_view(), name="restaurant-menu"),
    path("restaurants/<int:pk>/active-deal/", RestaurantActiveDealView.as_view(), name="restaurant-active-deal"),
    path("dashboard/menu-items/", DashboardMenuItemsView.as_view(), name="dashboard-menu-items"),
    path("dashboard/menu-items/<int:pk>/", DashboardMenuItemDetailView.as_view(), name="dashboard-menu-item-detail"),
    path("dashboard/bundles/", DashboardBundlesView.as_view(), name="dashboard-bundles"),
    path("dashboard/bundles/<int:pk>/", DashboardBundleDetailView.as_view(), name="dashboard-bundle-detail"),
    path("dashboard/deals/", DashboardDealsView.as_view(), name="dashboard-deals"),
    path("dashboard/deals/<int:pk>/", DashboardDealDetailView.as_view(), name="dashboard-deal-detail"),
    path("restaurants/<int:pk>/slots/", RestaurantSlotsView.as_view(), name="restaurant-slots"),
    path("dashboard/slots/", DashboardDeliverySlotsView.as_view(), name="dashboard-slots"),
    path("dashboard/slots/<int:pk>/", DashboardDeliverySlotDetailView.as_view(), name="dashboard-slot-detail"),
    path("dashboard/drivers/", DashboardDriversView.as_view(), name="dashboard-drivers"),
    path("dashboard/drivers/<int:pk>/", DashboardDriverDetailView.as_view(), name="dashboard-driver-detail"),
]
