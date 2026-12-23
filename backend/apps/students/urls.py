from django.urls import path

from .views import PushConfigView, PushSubscriptionView, RequestOtpView, StudentProfileView, StudentStatsView, VerifyOtpView

urlpatterns = [
    path("auth/request-otp/", RequestOtpView.as_view(), name="auth-request-otp"),
    path("auth/verify-otp/", VerifyOtpView.as_view(), name="auth-verify-otp"),
    path("students/me/", StudentProfileView.as_view(), name="student-profile"),
    path("students/me/stats/", StudentStatsView.as_view(), name="student-stats"),
    path("push/config/", PushConfigView.as_view(), name="push-config"),
    path("push/subscribe/", PushSubscriptionView.as_view(), name="push-subscribe"),
]
