from django.urls import path

from .views import RequestOtpView, StudentProfileView, VerifyOtpView

urlpatterns = [
    path("auth/request-otp/", RequestOtpView.as_view(), name="auth-request-otp"),
    path("auth/verify-otp/", VerifyOtpView.as_view(), name="auth-verify-otp"),
    path("students/me/", StudentProfileView.as_view(), name="student-profile"),
]
