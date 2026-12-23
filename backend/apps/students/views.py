from django.conf import settings
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from . import otp_client
from .authentication import StudentTokenAuthentication
from .models import PushSubscription, Student, StudentSession
from .otp_client import OtpError
from .permissions import IsAuthenticatedStudent
from .serializers import (
    PushSubscriptionInputSerializer,
    RequestOtpSerializer,
    StudentProfileUpdateSerializer,
    VerifyOtpSerializer,
)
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
                # Null for a brand-new student, or an existing one who
                # never set one — the student-app shows a name step right
                # after this response if it's still empty (see OtpLogin).
                "name": student.name,
                "referral_applied": created and bool(referral_code) and referral_error is None,
                "referral_error": referral_error,
            },
            status=status.HTTP_201_CREATED,
        )


class StudentProfileView(APIView):
    """GET /api/students/me/ — the student's own name, referral code,
    credit balance, and notification preferences (see Settings screen).
    PATCH updates only name and/or notification preferences — the other
    fields here (phone number, referral code, credits) still aren't
    student-editable, so this stays a scoped partial-update rather than a
    general one that would need to reject edits to those. Used two ways:
    the signup name step (see VerifyOtpView + the student-app's OtpLogin)
    and a later edit from ProfileScreen both PATCH just `name`; Settings
    PATCHes just the notification fields — same request, whichever fields
    are actually present in the body."""

    authentication_classes = [StudentTokenAuthentication]
    permission_classes = [IsAuthenticatedStudent]

    def get(self, request):
        return Response(self._serialize(request.user))

    def patch(self, request):
        serializer = StudentProfileUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        fields = list(serializer.validated_data.keys())
        for field, value in serializer.validated_data.items():
            setattr(request.user, field, value)
        if fields:
            request.user.save(update_fields=fields)
        return Response(self._serialize(request.user))

    @staticmethod
    def _serialize(student):
        return {
            "phone_number": student.phone_number,
            "name": student.name,
            "referral_code": student.referral_code,
            "free_service_fee_credits": student.free_service_fee_credits,
            "order_status_notifications": student.order_status_notifications,
            "promotional_notifications": student.promotional_notifications,
        }


class PushConfigView(APIView):
    """GET /api/push/config/ — the VAPID public key, same config-endpoint
    pattern as PaymentConfigView. Public (AllowAny): a VAPID public key
    isn't sensitive — it's designed to be handed to the browser as
    pushManager.subscribe()'s applicationServerKey — and no per-student
    state is involved, unlike PaymentConfigView's credit balance."""

    permission_classes = [AllowAny]

    def get(self, request):
        return Response({"public_key": settings.VAPID_PUBLIC_KEY})


class PushSubscriptionView(APIView):
    """POST /api/push/subscribe/ — registers (or refreshes) the calling
    student's browser Push subscription. update_or_create keyed on
    `endpoint` (globally unique — a push endpoint URL is issued per
    browser+origin by the push service, see PushSubscription.endpoint)
    rather than per-student, so a subscription that migrates to a
    different logged-in student on the same browser correctly reassigns
    instead of creating a duplicate row pointing at the same endpoint."""

    authentication_classes = [StudentTokenAuthentication]
    permission_classes = [IsAuthenticatedStudent]

    def post(self, request):
        serializer = PushSubscriptionInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        PushSubscription.objects.update_or_create(
            endpoint=data["endpoint"],
            defaults={
                "student": request.user,
                "p256dh": data["keys"]["p256dh"],
                "auth": data["keys"]["auth"],
            },
        )
        return Response(status=status.HTTP_201_CREATED)


class StudentStatsView(APIView):
    """GET /api/students/me/stats/?year=2026 | ?period=all — the requesting
    student's own delivered-order stats (Stats screen, reachable from
    Profile). Defaults to the current local year when neither param is
    given. Scoped strictly to request.user — there's no student id in the
    URL to tamper with. The computation itself lives in
    apps/orders/stats.py (compute_student_stats), deliberately shaped so a
    future year-end "CUB Eats Wrapped" can call it with year=<that year>
    and reuse the exact same numbers — see CLAUDE.md's "Student stats"."""

    authentication_classes = [StudentTokenAuthentication]
    permission_classes = [IsAuthenticatedStudent]

    # Sanity bounds only — the service didn't exist before 2026, and an
    # absurd year is a client bug worth a clear 400, not an empty 200.
    MIN_YEAR = 2020
    MAX_YEAR = 2100

    def get(self, request):
        # Imported here, not at module top: apps.orders.models imports
        # apps.students.models, so a module-level import from this app's
        # views would be the one place the two apps' import order matters.
        from django.utils import timezone

        from apps.orders.stats import compute_student_stats

        period = request.query_params.get("period")
        raw_year = request.query_params.get("year")
        if period == "all":
            if raw_year:
                return Response({"detail": "Pass either year or period=all, not both."}, status=status.HTTP_400_BAD_REQUEST)
            year = None
        elif period not in (None, "", "year"):
            return Response({"detail": "period must be 'all' or 'year'."}, status=status.HTTP_400_BAD_REQUEST)
        elif raw_year:
            try:
                year = int(raw_year)
            except ValueError:
                return Response({"detail": "year must be a number, e.g. 2026."}, status=status.HTTP_400_BAD_REQUEST)
            if not self.MIN_YEAR <= year <= self.MAX_YEAR:
                return Response({"detail": "year is out of range."}, status=status.HTTP_400_BAD_REQUEST)
        else:
            year = timezone.localdate().year

        return Response(compute_student_stats(request.user, year=year))
