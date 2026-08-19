from rest_framework import serializers


class RequestOtpSerializer(serializers.Serializer):
    phone_number = serializers.CharField(max_length=20)


class VerifyOtpSerializer(serializers.Serializer):
    phone_number = serializers.CharField(max_length=20)
    code = serializers.CharField(max_length=10)
    # Only meaningful on first-ever login for this phone number — see
    # VerifyOtpView. Optional and never blocks verification either way.
    referral_code = serializers.CharField(max_length=12, required=False, allow_blank=True, allow_null=True, default="")


class NotificationPreferencesSerializer(serializers.Serializer):
    """Both fields optional (partial update) — the Settings screen PATCHes
    only the category the student actually touched, so toggling one never
    risks clobbering the other with a stale client-side value."""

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
