from django.core.exceptions import ValidationError
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed

from .models import StudentSession


class StudentTokenAuthentication(BaseAuthentication):
    """`Authorization: Bearer <session token>`, issued by VerifyOtpView.
    Same header-based pattern as the restaurant dashboard's
    DashboardTokenAuthentication — different token namespace, so a
    student's token and a restaurant's token can never be confused since
    each view declares exactly one of the two authentication classes."""

    keyword = "Bearer"

    def authenticate(self, request):
        auth_header = request.META.get("HTTP_AUTHORIZATION", "")
        if not auth_header.startswith(f"{self.keyword} "):
            return None

        token = auth_header[len(self.keyword) + 1 :].strip()
        try:
            session = StudentSession.objects.select_related("student").get(token=token)
        except (StudentSession.DoesNotExist, ValueError, ValidationError):
            # token is a UUIDField: a syntactically-invalid UUID raises
            # Django's ValidationError, not ValueError — same fix as
            # DashboardTokenAuthentication, see the comment there.
            raise AuthenticationFailed("Invalid session token")

        return (session.student, session)

    def authenticate_header(self, request):
        # 401 + WWW-Authenticate (not 403) for a missing/invalid token.
        return self.keyword
