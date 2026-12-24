from django.conf import settings
from twilio.base.exceptions import TwilioException, TwilioRestException
from twilio.rest import Client


class OtpError(Exception):
    """Carries the provider's error text for *server-side logging only* —
    views must never return str(OtpError) to the client (security audit
    M9: Twilio's message includes the API URL and our Verify service
    SID)."""


def _verify_service():
    client = Client(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN)
    return client.verify.v2.services(settings.TWILIO_VERIFY_SERVICE_SID)


def send_verification(phone_number):
    """Triggers Twilio Verify to send an SMS code. Twilio owns code
    generation, expiry, and rate-limiting — we don't reimplement any of
    that here."""
    try:
        verification = _verify_service().verifications.create(to=phone_number, channel="sms")
    except TwilioException as exc:
        # Base class, not just TwilioRestException: missing credentials
        # raise a plain TwilioException client-side, which used to escape
        # as a raw 500.
        raise OtpError(f"Could not send verification code: {exc}") from exc
    return verification.status


def check_verification(phone_number, code):
    """Returns True if `code` is the valid, unexpired code for phone_number."""
    try:
        check = _verify_service().verification_checks.create(to=phone_number, code=code)
    except TwilioRestException as exc:
        # 404 = no pending verification for this number (expired, already
        # approved, or max check attempts used up — Twilio deletes it).
        # From the student's point of view that's simply "invalid or
        # expired code", not a provider outage.
        if exc.status == 404:
            return False
        raise OtpError(f"Could not verify code: {exc}") from exc
    except TwilioException as exc:
        raise OtpError(f"Could not verify code: {exc}") from exc
    return check.status == "approved"
