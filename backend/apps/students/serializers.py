from rest_framework import serializers


class RequestOtpSerializer(serializers.Serializer):
    phone_number = serializers.CharField(max_length=20)


class VerifyOtpSerializer(serializers.Serializer):
    phone_number = serializers.CharField(max_length=20)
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
    keys = serializers.DictField(child=serializers.CharField())

    def validate_keys(self, value):
        missing = {"p256dh", "auth"} - value.keys()
        if missing:
            raise serializers.ValidationError(f"Missing key(s): {', '.join(sorted(missing))}")
        return value
