import re

from rest_framework import serializers

# ActivityKit hands the token over as Data; the app sends it hex-encoded
# (Apple's sample: String(format: "%02x")). Apple doesn't promise a length,
# so only the shape is checked: even-length lowercase hex, sane bounds.
TOKEN_RE = re.compile(r"^(?:[0-9a-f]{2}){16,256}$")


class LiveActivityTokenSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=512, trim_whitespace=True)

    def validate_token(self, value):
        value = value.lower()
        if not TOKEN_RE.match(value):
            raise serializers.ValidationError("Not a valid Live Activity push token.")
        return value
