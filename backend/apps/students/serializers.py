from rest_framework import serializers


class RequestOtpSerializer(serializers.Serializer):
    phone_number = serializers.CharField(max_length=20)


class VerifyOtpSerializer(serializers.Serializer):
    phone_number = serializers.CharField(max_length=20)
    code = serializers.CharField(max_length=10)
    # Only meaningful on first-ever login for this phone number — see
    # VerifyOtpView. Optional and never blocks verification either way.
    referral_code = serializers.CharField(max_length=12, required=False, allow_blank=True, allow_null=True, default="")
