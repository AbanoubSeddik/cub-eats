from django.urls import path

from .views import PushConfigView, PushSubscriptionView, RequestOtpView, StudentProfileView, VerifyOtpView

urlpatterns = [
    path("auth/request-otp/", RequestOtpView.as_view(), name="auth-request-otp"),
    path("auth/verify-otp/", VerifyOtpView.as_view(), name="auth-verify-otp"),
    path("students/me/", StudentProfileView.as_view(), name="student-profile"),
    path("push/config/", PushConfigView.as_view(), name="push-config"),
    path("push/subscribe/", PushSubscriptionView.as_view(), name="push-subscribe"),
]
