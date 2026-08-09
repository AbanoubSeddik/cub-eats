from django.conf import settings
from twilio.base.exceptions import TwilioRestException
from twilio.rest import Client


class OtpError(Exception):
    pass


def _verify_service():
    client = Client(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN)
    return client.verify.v2.services(settings.TWILIO_VERIFY_SERVICE_SID)


def send_verification(phone_number):
    """Triggers Twilio Verify to send an SMS code. Twilio owns code
    generation, expiry, and rate-limiting — we don't reimplement any of
    that here."""
    try:
        verification = _verify_service().verifications.create(to=phone_number, channel="sms")
    except TwilioRestException as exc:
        raise OtpError(f"Could not send verification code: {exc}") from exc
    return verification.status


def check_verification(phone_number, code):
    """Returns True if `code` is the valid, unexpired code for phone_number."""
    try:
        check = _verify_service().verification_checks.create(to=phone_number, code=code)
    except TwilioRestException as exc:
        raise OtpError(f"Could not verify code: {exc}") from exc
    return check.status == "approved"
