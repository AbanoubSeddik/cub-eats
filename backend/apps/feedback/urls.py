from django.urls import path

from . import views

urlpatterns = [
    path("orders/<int:order_id>/feedback/", views.OrderFeedbackView.as_view(), name="order-feedback"),
    path("orders/<int:order_id>/rating/", views.OrderRatingView.as_view(), name="order-rating"),
    path("orders/<int:order_id>/problem-reports/", views.ProblemReportCreateView.as_view(), name="order-problem-report"),
    path("feedback/mine/", views.MyFeedbackView.as_view(), name="feedback-mine"),
    path("dashboard/feedback/", views.DashboardOrderFeedbackView.as_view(), name="dashboard-order-feedback"),
    path("dashboard/analytics/feedback/", views.DashboardFeedbackAnalyticsView.as_view(), name="dashboard-analytics-feedback"),
]
