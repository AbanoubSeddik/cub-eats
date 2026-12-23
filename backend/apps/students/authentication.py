from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed

from .models import StudentSession


class StudentTokenAuthentication(BaseAuthentication):
    """`Authorization: Bearer <session token>`, issued by VerifyOtpView.
    Same header-based pattern as the restaurant dashboard's
    DashboardTokenAuthentication — different token namespace, so a
    student's token and a restaurant's token can never be confused since
    each view declares exactly one of the two authentication classes.

    Lookup is by SHA-256 hash and rejects expired sessions (security audit
    H4) — see StudentSession.get_active(). A malformed, unknown, expired or
    logged-out token all get the same 401, so the response never reveals
    which. (Malformed UUIDs used to raise Django's ValidationError and
    500 — get_active() catches that by parsing the UUID itself.)

    authenticate_header() makes DRF answer 401 (not 403) for a bad token,
    which is what the student app keys "session ended → back to login" on.
    """

    keyword = "Bearer"

    def authenticate(self, request):
        auth_header = request.META.get("HTTP_AUTHORIZATION", "")
        if not auth_header.startswith(f"{self.keyword} "):
            return None

        token = auth_header[len(self.keyword) + 1 :].strip()
        session = StudentSession.get_active(token)
        if session is None:
            raise AuthenticationFailed("Invalid or expired session. Please log in again.")

        return (session.student, session)

    def authenticate_header(self, request):
        # 401 + WWW-Authenticate (not 403) for a missing/invalid token.
        return self.keyword
