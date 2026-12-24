import hashlib
import secrets
import string
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

REFERRAL_CODE_ALPHABET = string.ascii_uppercase + string.digits


def generate_referral_code():
    """6 chars, uppercase+digits — 36^6 ≈ 2.2 billion combinations, no
    explicit collision retry needed at this scale (same statistical-safety
    reasoning as Order.generate_order_number)."""
    return "".join(secrets.choice(REFERRAL_CODE_ALPHABET) for _ in range(6))


class Student(models.Model):
    """Authenticated via phone number + SMS OTP (Twilio Verify — see otp_client.py)."""

    phone_number = models.CharField(max_length=20, unique=True, help_text="E.164 format, e.g. +4915123456789")
    created_at = models.DateTimeField(auto_now_add=True)

    # Nullable so existing students (created before this field existed)
    # aren't broken by a migration default. Collected during OTP signup/
    # first-login (see VerifyOtpView + the student-app's OtpLogin — a name
    # step shown only when this is still empty) and editable later via
    # ProfileScreen (both through StudentProfileView's PATCH). Shown to
    # restaurants (apps.orders.serializers.OrderDashboardSerializer) and
    # drivers (DriverOrderSerializer) alongside the phone number already
    # exposed there — same "driver calls the student" real-world need this
    # whole auth system traces back to, just easier to read aloud/recognize
    # than a phone number.
    name = models.CharField(max_length=100, null=True, blank=True)

    referral_code = models.CharField(max_length=8, unique=True, default=generate_referral_code, editable=False)
    # Countable, not a cash balance — "free service fee on next paid order"
    # per CLAUDE.md's referral spec, not a monetary wallet. Consumed one at
    # a time at checkout (see apps/orders/services.place_order).
    free_service_fee_credits = models.PositiveIntegerField(default=0)

    # Not built on AbstractBaseUser (no password/username — auth is purely
    # OTP-issued session tokens, see StudentTokenAuthentication), so this
    # doesn't come for free. Needed for DRF's stock UserRateThrottle
    # (see apps/orders/throttling.py), which checks request.user.is_authenticated
    # to decide whether to key on the user's pk vs. the request's IP —
    # StudentTokenAuthentication only ever returns a real Student here, so
    # this is always true in practice, not conditional per-instance.
    is_authenticated = True

    # Granular push-notification category preferences (see Settings screen
    # + apps/students/push.py callers) — a separate, DB-level layer from
    # the browser's own all-or-nothing Notification permission. A student
    # can have permission granted and a real PushSubscription on file but
    # still have either category off; both apps/orders/services.py's
    # out_for_delivery trigger and the Deal-announcement push (Happy Hour —
    # see apps/restaurants/views.py's DashboardDealsView) filter on these
    # before ever calling send_push_to_students(), so "off" is honored at
    # send time regardless of what the frontend does or doesn't gate.
    # order_status_notifications defaults True to match this app's
    # pre-existing behavior (out_for_delivery already pushed unconditionally
    # once subscribed). promotional_notifications defaults False — a
    # deliberate choice, flagged rather than mirrored from the other field:
    # restaurant nudges are marketing-style content, not a transactional
    # status update the student is actively waiting on, and defaulting
    # marketing push to opt-in (rather than opt-out) is the safer choice
    # for a small pilot that depends on the channel not feeling spammy — an
    # unlimited/over-defaulted channel degrades for everyone, not just the
    # restaurant that over-sends. The master toggle on the Settings screen
    # still gives a one-tap way to opt in to both at once.
    order_status_notifications = models.BooleanField(default=True)
    promotional_notifications = models.BooleanField(default=False)

    def __str__(self):
        return self.phone_number


def hash_session_token(raw_token):
    """SHA-256 hex of the canonical string form of a session token.

    Only this hash is stored (security audit H4): a leaked DB dump/backup
    or an over-broad admin view no longer hands out working bearer tokens.
    A plain unsalted hash is the right tool here (unlike passwords): the
    input is a random 122-bit UUID4, so there's nothing to dictionary-
    attack, and a deterministic hash keeps lookup a single indexed equality
    query. Raises ValueError for anything that isn't a UUID; canonicalizing
    through uuid.UUID means "ABC…" and "abc…" (or braces/no hyphens) hash
    the same, matching how the old UUIDField compared tokens."""
    canonical = str(uuid.UUID(str(raw_token)))
    return hashlib.sha256(canonical.encode("ascii")).hexdigest()


def session_ttl():
    return timedelta(days=settings.STUDENT_SESSION_TTL_DAYS)


class StudentSession(models.Model):
    """Issued after a successful OTP verification. Bearer token, one row per
    logged-in device — unlike Restaurant's single dashboard_token, a student
    can be logged in on several devices at once, so sessions are their own
    rows rather than a single field on Student.

    Security hardening (audit H4):
      - The raw token is never stored, only `token_hash`. The raw value
        exists exactly once, on the instance returned by create() (as the
        non-field attribute `.token`), so VerifyOtpView can hand it to the
        client — and test helpers' existing
        `StudentSession.objects.create(student=s).token` keeps working.
        Still a UUID4 on the wire, so the group-order WebSocket URL
        (apps/groups/routing.py) and RedactTokensFilter are unchanged.
      - Sliding expiry: `expires_at` = last use + STUDENT_SESSION_TTL_DAYS
        (default 30). Rejected once past (StudentTokenAuthentication and
        the group WS consumer both go through get_active()).
      - `last_used_at`/`expires_at` are written at most once per
        STUDENT_SESSION_TOUCH_INTERVAL_SECONDS (default 1h) per session —
        not on every request — so authenticated reads stay write-free.
      - Logout (POST /api/auth/logout/) deletes the row.
    """

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="sessions")
    token_hash = models.CharField(max_length=64, unique=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()

    def save(self, *args, **kwargs):
        if not self.token_hash:
            raw = uuid.uuid4()
            # Transient — never persisted. Only available on the instance
            # that minted it.
            self.token = raw
            self.token_hash = hash_session_token(raw)
        if self.expires_at is None:
            self.expires_at = (self.last_used_at or timezone.now()) + session_ttl()
        super().save(*args, **kwargs)

    @classmethod
    def get_active(cls, raw_token):
        """The unexpired session for `raw_token` (with .student loaded), or
        None — for a malformed, unknown or expired token alike, so callers
        can't distinguish the cases. Slides the expiry forward (throttled,
        see class docstring)."""
        try:
            token_hash = hash_session_token(raw_token)
        except (ValueError, TypeError, AttributeError):
            return None
        session = cls.objects.select_related("student").filter(token_hash=token_hash).first()
        if session is None:
            return None
        now = timezone.now()
        if session.expires_at <= now:
            # Expired rows are dead weight; drop it on sight (best-effort
            # cleanup — VerifyOtpView also purges a student's expired rows).
            cls.objects.filter(pk=session.pk).delete()
            return None
        session.touch(now)
        return session

    def touch(self, now=None):
        now = now or timezone.now()
        interval = timedelta(seconds=settings.STUDENT_SESSION_TOUCH_INTERVAL_SECONDS)
        if now - self.last_used_at < interval:
            return
        self.last_used_at = now
        self.expires_at = now + session_ttl()
        # queryset.update(): no save() side effects, and two concurrent
        # requests racing here just write the same-ish timestamps.
        StudentSession.objects.filter(pk=self.pk).update(last_used_at=self.last_used_at, expires_at=self.expires_at)

    def __str__(self):
        return f"Session for {self.student.phone_number}"


class Referral(models.Model):
    """One row per successful referral-code application at signup (see
    apps/students/services.apply_referral_code) — a referee can only ever
    be referred once (OneToOneField), a referrer can refer many. The
    reward (a free-service-fee credit for both sides) isn't granted here;
    `reward_granted` just marks whether it has been yet, checked/flipped by
    apps/orders/services._maybe_grant_referral_reward when the referee's
    first order is *delivered* — not at signup or order placement, since a
    placed order can still be refused/cancelled with its payment released,
    so either would be farmable."""

    referrer = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="referrals_made")
    referee = models.OneToOneField(Student, on_delete=models.CASCADE, related_name="referred_by")
    reward_granted = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.referrer.phone_number} referred {self.referee.phone_number}"


class PushSubscription(models.Model):
    """One row per browser Push API subscription (see apps/students/push.py)
    — a student can have several (multiple devices/browsers), unlike the
    single dashboard_token pattern, so this mirrors StudentSession rather
    than being a single field on Student. `endpoint`/`p256dh`/`auth` are
    exactly the three fields a browser's PushSubscription.toJSON() returns;
    stored as opaque strings, never parsed/interpreted server-side —
    pywebpush just replays them back to the push service as-is."""

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="push_subscriptions")
    endpoint = models.URLField(max_length=500, unique=True)
    p256dh = models.CharField(max_length=255)
    auth = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Push subscription for {self.student.phone_number}"
