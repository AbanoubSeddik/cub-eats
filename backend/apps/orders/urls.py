from django.urls import path

from . import views

urlpatterns = [
    path("orders/", views.PlaceOrderView.as_view(), name="order-create"),
    path("orders/mine/", views.OrderHistoryView.as_view(), name="order-history"),
    path("orders/<int:order_id>/", views.OrderDetailView.as_view(), name="order-detail"),
    path("orders/<int:order_id>/cancel/", views.CancelOrderView.as_view(), name="order-cancel"),
    path("orders/<int:order_id>/accept/", views.AcceptOrderView.as_view(), name="order-accept"),
    path("orders/<int:order_id>/refuse/", views.RefuseOrderView.as_view(), name="order-refuse"),
    path("orders/<int:order_id>/out-for-delivery/", views.OutForDeliveryView.as_view(), name="order-out-for-delivery"),
    path("dashboard/queue/", views.DashboardQueueView.as_view(), name="dashboard-queue"),
    path("dashboard/me/", views.DashboardWhoAmIView.as_view(), name="dashboard-whoami"),
    path("dashboard/status/", views.DashboardSetActiveView.as_view(), name="dashboard-set-active"),
    path("dashboard/rush-hour-alert/", views.RushHourAlertView.as_view(), name="dashboard-rush-hour-alert"),
    path("payments/create-intent/", views.CreatePaymentIntentView.as_view(), name="payment-create-intent"),
    path("payments/config/", views.PaymentConfigView.as_view(), name="payment-config"),
]
