from rest_framework.throttling import SimpleRateThrottle


class PhoneNumberOtpThrottle(SimpleRateThrottle):
    """Limits OTP requests per phone number, not per IP/user — there's no
    session yet at request-otp time, and IP-keyed throttling would let one
    person on shared/campus wifi block everyone else's OTP requests while
    doing nothing to stop someone spamming a *different* number's phone
    from their own connection. This is on top of whatever rate-limiting
    Twilio Verify already does internally (see otp_client.py) — that
    protects Twilio's own send volume, this protects a specific student's
    phone from repeated SMS.

    DRF's default Throttled exception already renders "Request was
    throttled. Expected available in N seconds." — no custom error
    handling needed for the "try again in X" requirement.
    """

    scope = "otp_request"

    def get_cache_key(self, request, view):
        phone_number = request.data.get("phone_number")
        if not phone_number:
            # No phone number to key on — let RequestOtpSerializer's own
            # validation reject the request instead of throttling it.
            return None
        return self.cache_format % {"scope": self.scope, "ident": phone_number}
