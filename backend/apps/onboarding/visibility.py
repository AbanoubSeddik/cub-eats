"""Which restaurants students may see and order from.

Founder-created restaurants (no RestaurantOnboarding row) are always
listed, exactly as before. A restaurant created through a self-service
invite stays hidden from every student-facing endpoint — list, menu,
by-slug, active deal, slots — and from order / payment-intent / group
creation until it has gone live: open (`is_active`) AND at least one
available menu item. The first time that holds, signals.py latches
`RestaurantOnboarding.listed_at`; from then on it is listed like any other
restaurant (a later close just shows it as closed).

The query checks the live condition as well as the latch, so a restaurant
that qualifies is visible immediately even if some write path skipped the
signal (e.g. a queryset .update()).
"""

from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from apps.restaurants.models import MenuItem, Restaurant


def _has_available_item():
    return Exists(MenuItem.objects.filter(restaurant=OuterRef("pk"), is_available=True))


def listed_restaurants(queryset=None):
    qs = Restaurant.objects.all() if queryset is None else queryset
    return qs.annotate(_onboarding_has_item=_has_available_item()).filter(
        Q(onboarding__isnull=True)
        | Q(onboarding__listed_at__isnull=False)
        | Q(is_active=True, _onboarding_has_item=True)
    )


def is_listed(restaurant):
    return listed_restaurants().filter(pk=restaurant.pk).exists()


def mark_listed_if_ready(restaurant_id):
    """Set listed_at once the restaurant qualifies. One conditional UPDATE —
    idempotent and safe under concurrent saves. Returns True if it flipped."""
    from .models import RestaurantOnboarding

    ready = Restaurant.objects.filter(pk=restaurant_id, is_active=True).filter(_has_available_item())
    return bool(
        RestaurantOnboarding.objects.filter(restaurant_id=restaurant_id, listed_at__isnull=True)
        .filter(Exists(ready))
        .update(listed_at=timezone.now())
    )
