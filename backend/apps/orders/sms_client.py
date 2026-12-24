"""Plain outbound SMS (Twilio Messages API) — currently used only for
missed-order escalation (see services.escalate_unaccepted_orders).

Same shape as apps/students/otp_client.py: a tiny module wrapping the
provider, one exception type for callers to catch, so swapping Twilio for
another SMS provider later touches only this file. Deliberately separate
from otp_client.py rather than added to it: that one wraps Twilio *Verify*
(a different product — Twilio owns the code/expiry/rate-limiting), this is
raw Messages, which needs its own sender (TWILIO_SMS_FROM) and has nothing
to do with student auth.

Placeholder/missing credentials (the default local-dev state — see
.env.example's ACplaceholder values) make send_sms() *log the message
instead of sending it* and report "not sent", rather than raising: the
escalation sweep runs on a background thread in every dev server, and it
should be quiet and harmless there, not hit Twilio with fake creds every
30 seconds or spam ERROR logs.
"""

import logging

from django.conf import settings
from twilio.base.exceptions import TwilioException
from twilio.rest import Client

logger = logging.getLogger(__name__)


class SmsError(Exception):
    pass


def _looks_unset(value):
    # .env.example ships "ACplaceholder"/"placeholder" for the shared
    # Twilio creds (they also gate OTP) — treat those exactly like empty.
    return not value or "placeholder" in value.lower()


def is_configured():
    """True only when every credential needed for a real send is present
    and not an obvious placeholder."""
    return not any(
        _looks_unset(v)
        for v in (settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN, settings.TWILIO_SMS_FROM)
    )


def send_sms(to, body):
    """Sends one SMS. Returns True if handed to Twilio, False if skipped
    because Twilio isn't configured (logged at WARNING with the message
    body, so local dev can still see exactly what would have gone out).
    Raises SmsError on a real provider failure — callers decide how loud
    to be about it (the escalation sweep logs at ERROR and moves on)."""
    if not is_configured():
        logger.warning("SMS not sent (Twilio SMS not configured) — to=%s body=%r", to, body)
        return False
    try:
        client = Client(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN)
        client.messages.create(to=to, from_=settings.TWILIO_SMS_FROM, body=body)
    except TwilioException as exc:
        # TwilioException (not just TwilioRestException) also covers the
        # client-side failures, e.g. a malformed credential.
        raise SmsError(f"Could not send SMS: {exc}") from exc
    return True
