"""Invite creation and redemption.

Redemption is atomic and race-safe: the invite row is locked
(`SELECT … FOR UPDATE`) for the whole transaction, so of two tabs submitting
the same invite at once the second waits, then sees it used and gets the
generic error. `RestaurantOnboarding.invite` is additionally a OneToOne, so
even a path that skipped the lock could not attach one invite to two
restaurants.
"""

from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.restaurants.models import Restaurant
from apps.restaurants.tokens import hash_token, new_token

from .models import OnboardingSource, RestaurantInvite, RestaurantOnboarding
from .visibility import mark_listed_if_ready


class InviteInvalid(Exception):
    """Unknown, malformed, expired, used or revoked — deliberately one
    exception (and one client-facing message) for all of them, so the
    endpoint is no oracle for which invites exist."""


class NameTaken(Exception):
    pass


def invite_link(raw_token):
    return f"{settings.DASHBOARD_APP_BASE_URL}/join#i={raw_token}"


def create_invite(*, created_by=None, valid_days=None, **fields):
    """Returns the saved invite with the raw token on `.token` (the only
    time it exists in plaintext)."""
    days = valid_days or settings.RESTAURANT_INVITE_DEFAULT_DAYS
    raw, digest = new_token()
    invite = RestaurantInvite.objects.create(
        token_hash=digest, created_by=created_by, expires_at=timezone.now() + timedelta(days=days), **fields,
    )
    invite.token = raw
    return invite


def find_redeemable_invite(raw_token):
    """The pending invite for this raw token, or raise InviteInvalid."""
    if not raw_token or not isinstance(raw_token, str):
        raise InviteInvalid
    invite = RestaurantInvite.objects.filter(token_hash=hash_token(raw_token)).first()
    if invite is None or not invite.is_redeemable:
        raise InviteInvalid
    return invite


def revoke_invites(queryset):
    """Revoke every still-pending invite in `queryset`; returns how many."""
    now = timezone.now()
    return queryset.filter(used_at__isnull=True, revoked_at__isnull=True).update(revoked_at=now)


def name_is_taken(name, exclude_pk=None):
    return Restaurant.objects.filter(name__iexact=name.strip()).exclude(pk=exclude_pk).exists()


def redeem_invite(raw_token, *, name, description="", is_active=True, alert_phone="", image=None):
    """Create the restaurant for this invite. Returns the Restaurant with its
    one-time raw dashboard token on `.dashboard_token`.

    Raises InviteInvalid (generic) or NameTaken."""
    if not raw_token or not isinstance(raw_token, str):
        raise InviteInvalid
    digest = hash_token(raw_token)
    name = name.strip()

    with transaction.atomic():
        invite = RestaurantInvite.objects.select_for_update().filter(token_hash=digest).first()
        if invite is None or not invite.is_redeemable:
            raise InviteInvalid
        if name_is_taken(name):
            raise NameTaken

        restaurant = Restaurant(
            name=name, description=description, is_active=is_active, alert_phone=alert_phone or "",
        )
        if image is not None:
            restaurant.image = image
        try:
            # Savepoint so a lost race on the unique name (another
            # restaurant created between the check and here) is a clean
            # NameTaken rather than a broken transaction.
            with transaction.atomic():
                restaurant.save()
        except IntegrityError:
            raise NameTaken
        RestaurantOnboarding.objects.create(restaurant=restaurant, source=OnboardingSource.INVITE, invite=invite)
        invite.used_at = timezone.now()
        invite.save(update_fields=["used_at"])

    # Can't be "ready" yet (no menu items), but keep the rule in one place.
    mark_listed_if_ready(restaurant.pk)
    return restaurant
