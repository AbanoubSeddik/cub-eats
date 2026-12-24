"""Self-service restaurant onboarding (see CLAUDE.md "Restaurant
self-service onboarding").

The founder creates a `RestaurantInvite` in Django admin and sends the
link (`<DASHBOARD_APP_BASE_URL>/join#i=<token>`) to the restaurant. The
restaurant opens it, fills in step 1 of the dashboard's join wizard, and
redeeming the invite creates the `Restaurant` plus a `RestaurantOnboarding`
row that records where it came from and whether it has gone live yet.

Like dashboard/driver tokens (apps/restaurants/tokens.py), only the SHA-256
of an invite token is stored; the raw token exists only in the admin
message shown once at creation, and in the link itself.
"""

from django.conf import settings
from django.db import models
from django.utils import timezone


class InviteStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    USED = "used", "Used"
    EXPIRED = "expired", "Expired"
    REVOKED = "revoked", "Revoked"


class RestaurantInvite(models.Model):
    # SHA-256 of the raw invite token (a UUID4, so 122 random bits and the
    # same normalisation/redaction as every other magic-link token here).
    # Unique index → redemption is one equality lookup on the hash.
    token_hash = models.CharField(max_length=64, unique=True, editable=False)

    # Optional pre-fill for the wizard's step 1, and who it was meant for
    # (founder's own bookkeeping — never shown to students).
    prefill_name = models.CharField(
        max_length=150, blank=True, default="",
        help_text="Optional: pre-filled restaurant name in the join wizard (the restaurant can change it).",
    )
    contact_name = models.CharField(max_length=150, blank=True, default="")
    contact_phone = models.CharField(max_length=40, blank=True, default="")
    contact_email = models.EmailField(blank=True, default="")
    note = models.TextField(blank=True, default="", help_text="Internal note, only visible in admin.")

    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "restaurant invite"

    def __str__(self):
        label = self.prefill_name or self.contact_name or "unnamed"
        return f"Invite #{self.pk} ({label})"

    # The raw token right after creation (never persisted; None when loaded
    # from the DB) — same pattern as Restaurant.dashboard_token.
    token = None

    @property
    def status(self):
        """used > revoked > expired > pending. A used invite stays "used"
        even after its expiry passes (that's what the founder wants to see)."""
        if self.used_at:
            return InviteStatus.USED
        if self.revoked_at:
            return InviteStatus.REVOKED
        if self.expires_at <= timezone.now():
            return InviteStatus.EXPIRED
        return InviteStatus.PENDING

    @property
    def is_redeemable(self):
        return self.status == InviteStatus.PENDING


class OnboardingSource(models.TextChoices):
    INVITE = "invite", "Self-service invite"


class RestaurantOnboarding(models.Model):
    """Exists only for restaurants created through self-service onboarding
    (founder-created restaurants have none and behave exactly as before).

    While `listed_at` is null the restaurant is hidden from every
    student-facing endpoint and cannot be ordered from
    (apps/onboarding/visibility.py). It is set — once, never cleared — the
    first time the restaurant is open AND has at least one available menu
    item (apps/onboarding/signals.py); after that it behaves like any other
    restaurant (closing it again just shows it as closed)."""

    restaurant = models.OneToOneField("restaurants.Restaurant", on_delete=models.CASCADE, related_name="onboarding")
    source = models.CharField(max_length=20, choices=OnboardingSource.choices, default=OnboardingSource.INVITE)
    # OneToOne = DB-level guarantee that one invite can never back two
    # restaurants, on top of the row lock in services.redeem_invite().
    invite = models.OneToOneField(
        RestaurantInvite, null=True, blank=True, on_delete=models.SET_NULL, related_name="onboarding",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    listed_at = models.DateTimeField(
        null=True, blank=True,
        help_text="When the restaurant first became visible to students (open + ≥1 available item).",
    )
    wizard_completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "restaurant onboarding"

    def __str__(self):
        return f"Onboarding of {self.restaurant}"
