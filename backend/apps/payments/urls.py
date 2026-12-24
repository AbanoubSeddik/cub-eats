from django.urls import path

from . import views

urlpatterns = [
    path("payments/webhook/", views.StripeWebhookView.as_view(), name="stripe-webhook"),
    path("dashboard/payments/", views.DashboardPaymentsStatusView.as_view(), name="dashboard-payments"),
    path("dashboard/payments/refresh/", views.DashboardPaymentsRefreshView.as_view(), name="dashboard-payments-refresh"),
    path("dashboard/payments/onboarding-link/", views.DashboardPaymentsOnboardingLinkView.as_view(), name="dashboard-payments-onboarding"),
    path("dashboard/payments/login-link/", views.DashboardPaymentsLoginLinkView.as_view(), name="dashboard-payments-login"),
]
