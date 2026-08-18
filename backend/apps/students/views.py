from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from . import otp_client
from .models import Student, StudentSession
from .otp_client import OtpError
from .serializers import RequestOtpSerializer, VerifyOtpSerializer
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
    success, gets or creates the Student and issues a new session token."""

    permission_classes = [AllowAny]

    def post(self, request):
        serializer = VerifyOtpSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        phone_number = serializer.validated_data["phone_number"]
        code = serializer.validated_data["code"]

        try:
            approved = otp_client.check_verification(phone_number, code)
        except OtpError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)

        if not approved:
            return Response({"detail": "Invalid or expired code"}, status=status.HTTP_400_BAD_REQUEST)

        student, _ = Student.objects.get_or_create(phone_number=phone_number)
        session = StudentSession.objects.create(student=student)

        return Response(
            {"token": str(session.token), "student_id": student.id, "phone_number": student.phone_number},
            status=status.HTTP_201_CREATED,
        )
