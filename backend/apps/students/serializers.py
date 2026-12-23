from rest_framework import serializers

from .phones import MAX_RAW_PHONE_LENGTH, InvalidPhoneNumber, normalize_otp_phone
from .push_endpoints import InvalidPushEndpoint, validate_push_endpoint


class OtpPhoneNumberField(serializers.CharField):
    """Accepts any human formatting of a phone number and yields canonical
    E.164 (see apps/students/phones.py) — or a 400 for anything invalid,
    outside OTP_ALLOWED_COUNTRY_CODES, or not SMS-capable (premium-rate
    etc.). Security audit H2: both OTP endpoints and the
    Student.get_or_create() key must only ever see the normalized form, so
    format variants can neither dodge the throttle nor create duplicate
    Student rows for one human."""

    def __init__(self, **kwargs):
        kwargs.setdefault("max_length", MAX_RAW_PHONE_LENGTH)
        super().__init__(**kwargs)

    def to_internal_value(self, data):
        raw = super().to_internal_value(data)
        try:
            return normalize_otp_phone(raw)
        except InvalidPhoneNumber as exc:
            raise serializers.ValidationError(str(exc))


class RequestOtpSerializer(serializers.Serializer):
    phone_number = OtpPhoneNumberField()


class VerifyOtpSerializer(serializers.Serializer):
    phone_number = OtpPhoneNumberField()
    code = serializers.CharField(max_length=10)
    # Only meaningful on first-ever login for this phone number — see
    # VerifyOtpView. Optional and never blocks verification either way.
    referral_code = serializers.CharField(max_length=12, required=False, allow_blank=True, allow_null=True, default="")


class StudentProfileUpdateSerializer(serializers.Serializer):
    """PATCH /api/students/me/ — every field optional (partial update): the
    caller only ever sends the one thing that actually changed (a name
    during signup's name step or a later ProfileScreen edit, or a single
    notification-preference toggle from Settings), never the whole
    profile, so this never risks clobbering an untouched field with a
    stale client-side value.

    name: CharField defaults (trim_whitespace=True, allow_blank=False)
    already reject a blank or whitespace-only name with no extra code —
    both the signup name step and a later profile edit go through this
    same validation."""

    name = serializers.CharField(max_length=100, required=False)
    order_status_notifications = serializers.BooleanField(required=False)
    promotional_notifications = serializers.BooleanField(required=False)


class PushSubscriptionInputSerializer(serializers.Serializer):
    """Mirrors exactly what the browser's PushSubscription.toJSON() returns
    — endpoint + a nested keys.{p256dh,auth} — so the frontend can forward
    the object it gets from pushManager.subscribe() with no reshaping."""

    endpoint = serializers.URLField(max_length=500)
    keys = serializers.DictField(child=serializers.CharField(max_length=255))

    def validate_endpoint(self, value):
        # Security audit H1 (SSRF): push.py POSTs to whatever endpoint is
        # stored, so an arbitrary URL here let any logged-in student make
        # our server send requests to internal hosts (proven against
        # http://127.0.0.1). Only real browser push services are accepted —
        # see push_endpoints.py for the exact rules.
        try:
            validate_push_endpoint(value)
        except InvalidPushEndpoint as exc:
            raise serializers.ValidationError(str(exc))
        return value

    def validate_keys(self, value):
        missing = {"p256dh", "auth"} - value.keys()
        if missing:
            raise serializers.ValidationError(f"Missing key(s): {', '.join(sorted(missing))}")
        return value
