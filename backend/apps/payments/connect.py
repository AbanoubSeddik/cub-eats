"""Stripe Connect Express onboarding for restaurants (dashboard Manage tab,
"Online payments" card). Every function acts only on the Restaurant it is
given — the views pass request.user (the restaurant resolved from its
dashboard token), so one restaurant can never touch another's account.

Restaurants keep Stripe's default automatic payouts to their bank; the
platform never initiates payouts or holds the food money (destination
charges settle into the restaurant's own balance at capture).
"""

import logging

from django.conf import settings
from django.utils import timezone

from apps.restaurants.models import Restaurant

from . import stripe_client

logger = logging.getLogger(__name__)


def _flag(account, name):
    value = account.get(name) if hasattr(account, "get") else getattr(account, name, False)
    return bool(value)


def apply_account_state(account):
    """Writes a Stripe Account object's three flags onto the restaurant
    that owns it (looked up by account id — the object's own id is the
    only trusted link). Returns the number of restaurants updated (0 for an
    account we don't know, e.g. a stray webhook)."""
    account_id = account.get("id") if hasattr(account, "get") else account.id
    return Restaurant.objects.filter(stripe_account_id=account_id).update(
        stripe_charges_enabled=_flag(account, "charges_enabled"),
        stripe_payouts_enabled=_flag(account, "payouts_enabled"),
        stripe_details_submitted=_flag(account, "details_submitted"),
        stripe_status_updated_at=timezone.now(),
    )


def ensure_account(restaurant):
    """The restaurant's Express account id, creating the account (country
    DE) on first use. Saved with a conditional update so a concurrent
    second request can't overwrite an already-stored id; Stripe's
    idempotency key (stripe_client.create_express_account) makes both
    requests get the same account anyway."""
    if restaurant.stripe_account_id:
        return restaurant.stripe_account_id
    account = stripe_client.create_express_account(restaurant_id=restaurant.id, restaurant_name=restaurant.name)
    Restaurant.objects.filter(pk=restaurant.pk, stripe_account_id="").update(stripe_account_id=account.id)
    restaurant.refresh_from_db()
    apply_account_state(account)
    restaurant.refresh_from_db()
    return restaurant.stripe_account_id


def onboarding_url(restaurant):
    """Single-use Stripe-hosted onboarding link. Return/refresh both land
    back on the dashboard's Manage tab (DASHBOARD_APP_BASE_URL); "refresh"
    means the link expired or was reused, and the dashboard simply asks
    for a fresh one."""
    account_id = ensure_account(restaurant)
    base = f"{settings.DASHBOARD_APP_BASE_URL}/manage"
    link = stripe_client.create_account_onboarding_link(
        account_id, refresh_url=f"{base}?stripe=refresh", return_url=f"{base}?stripe=return",
    )
    return link.url


def login_url(restaurant):
    """Express dashboard login link (payouts, balance, bank details)."""
    if not restaurant.stripe_account_id:
        raise stripe_client.ConnectAccountError("Set up online payments first.")
    return stripe_client.create_express_login_link(restaurant.stripe_account_id).url


def refresh_status(restaurant):
    """Re-reads the account from Stripe — used on return from onboarding,
    since the account.updated webhook may land a moment later."""
    if restaurant.stripe_account_id:
        apply_account_state(stripe_client.retrieve_account(restaurant.stripe_account_id))
        restaurant.refresh_from_db()
    return restaurant


def status_payload(restaurant):
    return {
        "connected": bool(restaurant.stripe_account_id),
        "charges_enabled": restaurant.stripe_charges_enabled,
        "payouts_enabled": restaurant.stripe_payouts_enabled,
        "details_submitted": restaurant.stripe_details_submitted,
        "accepts_online_payment": restaurant.accepts_online_payment,
        "updated_at": restaurant.stripe_status_updated_at.isoformat() if restaurant.stripe_status_updated_at else None,
    }
