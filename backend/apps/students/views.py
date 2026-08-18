from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from . import otp_client
from .authentication import StudentTokenAuthentication
from .models import Student, StudentSession
from .otp_client import OtpError
from .permissions import IsAuthenticatedStudent
from .serializers import RequestOtpSerializer, VerifyOtpSerializer
from .services import apply_referral_code
from .throttling import PhoneNumberOtpThrottle


class RequestOtpView(APIView):
    """POST /api/auth/request-otp/ — triggers Twilio Verify to text a code
    to phone_number. Doesn't require an existing Student: a new number is
    registered on first successful verify, not here."""

    permission_classes = [AllowAny]
    throttle_classes = [PhoneNumberOtpThrottle]

    def post(self, request):
        serializer = RequestOtpSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        phone_number = serializer.validated_data["phone_number"]

        try:
            otp_client.send_verification(phone_number)
        except OtpError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)

        return Response({"status": "sent"})


class VerifyOtpView(APIView):
    """POST /api/auth/verify-otp/ — checks the code via Twilio Verify; on
    success, gets or creates the Student and issues a new session token.

    UX decision, flagged rather than assumed: a referral code (if any) is
    applied here, on first-ever login for a phone number, not as a
    separate self-service action reachable any time. Phone+OTP is the
    entire auth system (see CLAUDE.md) — there's no other natural
    "signup" moment to hang this on, and applying it only when `created`
    is True means a returning student's login is completely unaffected
    even if a referral_code happens to be present in the request.
    """

    permission_classes = [AllowAny]

    def post(self, request):
        serializer = VerifyOtpSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        phone_number = serializer.validated_data["phone_number"]
        code = serializer.validated_data["code"]
        referral_code = serializer.validated_data["referral_code"]

        try:
            approved = otp_client.check_verification(phone_number, code)
        except OtpError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)

        if not approved:
            return Response({"detail": "Invalid or expired code"}, status=status.HTTP_400_BAD_REQUEST)

        student, created = Student.objects.get_or_create(phone_number=phone_number)

        referral_error = None
        if created and referral_code:
            referral_error = apply_referral_code(student, referral_code)

        session = StudentSession.objects.create(student=student)

        return Response(
            {
                "token": str(session.token),
                "student_id": student.id,
                "phone_number": student.phone_number,
                "referral_applied": created and bool(referral_code) and referral_error is None,
                "referral_error": referral_error,
            },
            status=status.HTTP_201_CREATED,
        )


class StudentProfileView(APIView):
    """GET /api/students/me/ — backs the new minimal profile screen: the
    student's own referral code (to share) and current credit balance."""

    authentication_classes = [StudentTokenAuthentication]
    permission_classes = [IsAuthenticatedStudent]

    def get(self, request):
        return Response(
            {
                "phone_number": request.user.phone_number,
                "referral_code": request.user.referral_code,
                "free_service_fee_credits": request.user.free_service_fee_credits,
            }
        )
