import logging

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone
from rest_framework.throttling import SimpleRateThrottle

from .phones import try_normalize_otp_phone

logger = logging.getLogger(__name__)


class PhoneNumberOtpThrottle(SimpleRateThrottle):
    """Limits OTP requests per phone number — protects one specific
    student's phone from repeated SMS. There's no session yet at
    request-otp time, so this can't key on a user.

    Keyed on the *normalized E.164* number, never the raw string (security
    audit H2): "+4915123456789", "+49 151 23456789" and "0151 23456789" are
    one human and must be one bucket — keying on the raw string let five
    formatting variants of the same number get 5x the limit. A value that
    doesn't normalize (invalid/foreign/premium number) isn't throttled
    here at all: RequestOtpSerializer rejects it with a 400 right after,
    and PerIpOtpThrottle still counts the attempt.

    This is on top of whatever Twilio Verify does internally (see
    otp_client.py and HANDOFF's Twilio console checklist — Fraud Guard,
    Geo-Permissions) and of the per-IP + global daily caps below; no single
    layer is trusted to stop SMS pumping on its own.

    DRF's default Throttled exception already renders "Request was
    throttled. Expected available in N seconds." — no custom error
    handling needed for the "try again in X" requirement.
    """

    scope = "otp_request"

    def get_cache_key(self, request, view):
        phone_number = try_normalize_otp_phone(request.data.get("phone_number"))
        if not phone_number:
            return None
        return self.cache_format % {"scope": self.scope, "ident": phone_number}


class PhoneNumberOtpVerifyThrottle(PhoneNumberOtpThrottle):
    """Same normalized-phone key, separate bucket, for verify-otp (audit
    L1: 40 wrong codes in a row never got a 429). Twilio Verify does cap
    check attempts per verification itself, but we must not rely solely on
    a third party to stop brute-forcing a 6-digit code against our own
    endpoint — and every check is a billable Twilio API call."""

    scope = "otp_verify"


class PerIpOtpThrottle(SimpleRateThrottle):
    """Per-client-IP cap on request-otp (audit H2: 20 distinct +88239…
    numbers from one IP all succeeded — a per-phone limit alone does
    nothing against one attacker cycling through many numbers).

    The IP comes from DRF's get_ident(), which honours
    REST_FRAMEWORK["NUM_PROXIES"] (set from TRUSTED_PROXY_COUNT in
    config/settings.py, default 0 = use REMOTE_ADDR and ignore a
    client-supplied X-Forwarded-For, which would otherwise let an attacker
    pick a fresh "IP" per request).

    Flagged trade-off, see CLAUDE.md "Security hardening: student
    auth/SMS/push": campus wifi NATs many students behind few public IPs, so
    a too-tight rate here would lock out legitimate students during a rush.
    The rate is env-configurable (OTP_IP_RATE) for that reason; the global
    daily cap below is the real backstop on spend either way."""

    scope = "otp_request_ip"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class PerIpOtpVerifyThrottle(PerIpOtpThrottle):
    """Per-IP cap on verify-otp (audit L1) — stops one client spraying
    guesses across many phone numbers' pending codes."""

    scope = "otp_verify_ip"


class OtpDailyCapExceeded(Exception):
    pass


def consume_global_otp_budget():
    """Global circuit breaker on OTP SMS sends per calendar day (local
    TIME_ZONE), across all numbers and IPs — the last line of defence
    against SMS pumping that gets past every other limit (e.g. a botnet with
    many IPs and many numbers inside the country allowlist). Each call
    consumes one unit; raises OtpDailyCapExceeded once
    OTP_DAILY_GLOBAL_CAP is used up.

    Fails CLOSED: if the cache (Redis) is unreachable we refuse to send
    rather than send unmetered — an outage of OTP login is recoverable, an
    unbounded Twilio bill is not. Logged at ERROR either way so the founder
    notices (a legitimate pilot should be nowhere near the cap).

    Counted only for sends we're actually about to attempt (after
    validation and the per-phone/per-IP throttles), so junk input doesn't
    burn the shared budget and lock everyone out.
    """
    cap = settings.OTP_DAILY_GLOBAL_CAP
    key = f"otp_global_daily:{timezone.localdate().isoformat()}"
    try:
        # add() is a no-op if the key exists; incr() is atomic in Redis, so
        # concurrent workers can't both read N and both write N+1.
        cache.add(key, 0, timeout=60 * 60 * 26)
        used = cache.incr(key)
    except Exception:
        logger.exception("OTP daily cap: cache unavailable — failing closed, no SMS sent.")
        raise OtpDailyCapExceeded()
    if used > cap:
        logger.error("OTP daily global cap reached (%s/%s) — refusing to send more SMS today.", used, cap)
        raise OtpDailyCapExceeded()
    return used
