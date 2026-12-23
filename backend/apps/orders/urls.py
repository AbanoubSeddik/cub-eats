from django.urls import path

from . import views

urlpatterns = [
    path("orders/", views.PlaceOrderView.as_view(), name="order-create"),
    path("orders/mine/", views.OrderHistoryView.as_view(), name="order-history"),
    path("orders/<int:order_id>/", views.OrderDetailView.as_view(), name="order-detail"),
    path("orders/<int:order_id>/cancel/", views.CancelOrderView.as_view(), name="order-cancel"),
    path("orders/<int:order_id>/accept/", views.AcceptOrderView.as_view(), name="order-accept"),
    path("orders/<int:order_id>/refuse/", views.RefuseOrderView.as_view(), name="order-refuse"),
    path("orders/<int:order_id>/ready-time/", views.ReadyTimeAdjustView.as_view(), name="order-ready-time"),
    path("orders/<int:order_id>/out-for-delivery/", views.OutForDeliveryView.as_view(), name="order-out-for-delivery"),
    path("orders/<int:order_id>/assign/", views.AssignOrderToDriverView.as_view(), name="order-assign-driver"),
    path("orders/<int:order_id>/unassign/", views.UnassignOrderFromDriverView.as_view(), name="order-unassign-driver"),
    path("dashboard/queue/", views.DashboardQueueView.as_view(), name="dashboard-queue"),
    path("dashboard/orders/", views.DashboardOrderHistoryView.as_view(), name="dashboard-order-history"),
    path("dashboard/analytics/top-items/", views.DashboardTopItemsView.as_view(), name="dashboard-analytics-top-items"),
    path("dashboard/report/daily/", views.DashboardDailyReportView.as_view(), name="dashboard-report-daily"),
    path("dashboard/me/", views.DashboardWhoAmIView.as_view(), name="dashboard-whoami"),
    path("dashboard/prep-settings/", views.DashboardPrepSettingsView.as_view(), name="dashboard-prep-settings"),
    path("dashboard/status/", views.DashboardSetActiveView.as_view(), name="dashboard-set-active"),
    path("dashboard/drivers/<int:driver_id>/dispatch/", views.BatchDispatchView.as_view(), name="driver-batch-dispatch"),
    path("driver/me/", views.DriverWhoAmIView.as_view(), name="driver-whoami"),
    path("driver/orders/", views.DriverMyOrdersView.as_view(), name="driver-my-orders"),
    path("driver/upcoming/", views.DriverUpcomingOrdersView.as_view(), name="driver-upcoming"),
    path("driver/orders/<int:order_id>/delivered/", views.DriverMarkDeliveredView.as_view(), name="driver-mark-delivered"),
    path("driver/location/", views.DriverLocationView.as_view(), name="driver-location"),
    path("payments/create-intent/", views.CreatePaymentIntentView.as_view(), name="payment-create-intent"),
    path("payments/config/", views.PaymentConfigView.as_view(), name="payment-config"),
]
