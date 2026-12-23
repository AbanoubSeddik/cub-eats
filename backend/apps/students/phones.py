"""Server-side phone-number normalization for every number we will ever
send an SMS to — student OTP logins (apps/students/views.py) and a
restaurant's missed-order escalation `alert_phone`
(apps/restaurants/serializers.py, Restaurant.clean()).

Why this exists (security audit finding H2, "SMS pumping / toll fraud"):
before this module, the OTP endpoints accepted any <=20-char string and
keyed their throttle on that *raw* string. "+4915123456789",
"+49 151 23456789", "0049151..." and "+49(151)..." were all different
throttle buckets and — after verify — different `Student` rows for the same
human (breaking per-student limits, and letting one person farm referral
rewards). Worse, nothing restricted *where* an SMS could go: an attacker
could make us text thousands of premium/foreign numbers they get a revenue
share from (classic SMS pumping), billed to our Twilio account.

So, for every SMS destination:
  1. parse with Google's libphonenumber port (`phonenumbers`) — the same
     metadata Android/Twilio use, not a home-grown regex;
  2. reject anything that isn't a *valid* number (not merely "possible");
  3. reject anything outside an explicit country allowlist (default: DE
     only — the pilot is one German campus);
  4. reject number types that can't sensibly receive an OTP SMS and are the
     usual pumping targets (premium-rate, shared-cost, toll-free, UAN,
     personal-number, pager, VoIP, voicemail, fixed-line);
  5. return the canonical E.164 form, which is what we throttle on, store
     on Student.phone_number, and hand to Twilio.

Kept dependency-light and side-effect free (pure functions + one exception
type) so apps/restaurants can import it without pulling in anything
student-specific — same "small shared helper" shape the audit asked for.
"""

import phonenumbers
from django.conf import settings
from phonenumbers import PhoneNumberType

# Hard cap on input length *before* handing it to the parser. Generous
# enough for any human formatting ("+49 (0) 151 / 2345-6789"), small enough
# that a megabyte of junk never reaches libphonenumber.
MAX_RAW_PHONE_LENGTH = 32

# Number types we accept as an SMS destination. FIXED_LINE_OR_MOBILE is
# libphonenumber's answer for countries whose numbering plan can't tell the
# two apart (e.g. the US) — must be allowed or such countries would be
# impossible to enable via the allowlist setting at all. Plain FIXED_LINE
# is excluded: a landline can't receive the SMS, so a "send" there is pure
# cost (and German landline ranges are a known pumping vector).
SMS_CAPABLE_TYPES = frozenset({PhoneNumberType.MOBILE, PhoneNumberType.FIXED_LINE_OR_MOBILE})


class InvalidPhoneNumber(ValueError):
    """Raised with a short, user-facing message (safe to return to the
    client verbatim — it never includes anything but the user's own
    input-level problem)."""


def _region_list(setting_name, fallback):
    value = getattr(settings, setting_name, None)
    if value is None:
        value = fallback
    if isinstance(value, str):
        value = value.split(",")
    return [code.strip().upper() for code in value if code and code.strip()]


def otp_allowed_regions():
    """ISO 3166-1 alpha-2 region codes (e.g. ["DE"]) students may log in
    from. See OTP_ALLOWED_COUNTRY_CODES in config/settings.py."""
    return _region_list("OTP_ALLOWED_COUNTRY_CODES", ["DE"])


def alert_phone_allowed_regions():
    """Regions a restaurant's escalation SMS may go to. Defaults to the OTP
    list (see ALERT_PHONE_ALLOWED_COUNTRY_CODES in config/settings.py)."""
    return _region_list("ALERT_PHONE_ALLOWED_COUNTRY_CODES", otp_allowed_regions())


def normalize_sms_phone(raw, allowed_regions, require_international=False):
    """Returns `raw` as canonical E.164 ("+4915123456789"), or raises
    InvalidPhoneNumber.

    A number without a leading "+" is parsed as a *national* number of the
    first allowed region (so "0151 23456789" works for a German student who
    forgot the country code), and "0049..." is understood via the region's
    international dialling prefix — both are exactly the format variants
    the audit used to bypass the old raw-string throttle.
    """
    if not isinstance(raw, str):
        raise InvalidPhoneNumber("Enter a phone number.")
    raw = raw.strip()
    if not raw:
        raise InvalidPhoneNumber("Enter a phone number.")
    if len(raw) > MAX_RAW_PHONE_LENGTH:
        raise InvalidPhoneNumber("That phone number is too long.")

    if require_international and not raw.startswith("+"):
        raise InvalidPhoneNumber("Enter the number in international format starting with +, e.g. +4915123456789.")

    regions = [region for region in allowed_regions if region]
    if not regions:
        # Fail closed: an empty allowlist means "SMS to nowhere", not
        # "SMS to everywhere" — a misconfigured env var must never silently
        # re-open the pumping hole this module exists to close.
        raise InvalidPhoneNumber("SMS is not available for any country right now.")

    try:
        parsed = phonenumbers.parse(raw, regions[0])
    except phonenumbers.NumberParseException:
        raise InvalidPhoneNumber("Enter a valid phone number, e.g. +4915123456789.")

    if not phonenumbers.is_valid_number(parsed):
        raise InvalidPhoneNumber("Enter a valid phone number, e.g. +4915123456789.")

    region = phonenumbers.region_code_for_number(parsed)
    if region not in regions:
        raise InvalidPhoneNumber("Phone numbers from this country aren't supported.")

    if phonenumbers.number_type(parsed) not in SMS_CAPABLE_TYPES:
        raise InvalidPhoneNumber("Enter a mobile phone number that can receive SMS.")

    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)


def normalize_otp_phone(raw):
    return normalize_sms_phone(raw, otp_allowed_regions())


def normalize_alert_phone(raw):
    # International format required here (unlike student login): it's
    # entered once by restaurant staff into a field documented as E.164,
    # and staying strict keeps what they typed and what's stored obviously
    # the same number.
    return normalize_sms_phone(raw, alert_phone_allowed_regions(), require_international=True)


def try_normalize_otp_phone(raw):
    """None instead of raising — for the throttle classes, which run before
    serializer validation and must never be the thing that rejects input."""
    try:
        return normalize_otp_phone(raw)
    except InvalidPhoneNumber:
        return None
