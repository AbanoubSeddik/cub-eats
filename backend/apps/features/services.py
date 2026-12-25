"""Feature-flag evaluation — one rule shared by GET /api/features/ and
backend code (flag_enabled()).

Rules:
- `enabled=False` → off for everyone.
- Audience must match the caller (`all` matches every caller).
- Rollout < 100 needs an identified principal: a stable bucket 0..99 from
  SHA-256(key, principal type, pk). Anonymous callers get it only at 100.

Flags are cached (FEATURE_FLAG_CACHE_SECONDS) and the cache is dropped on
every save/delete, so an admin change is live at once in this process and
within the TTL in others.
"""

import hashlib

from django.conf import settings
from django.core.cache import cache

from .models import Audience, FeatureFlag

CACHE_KEY = "features:flags:v1"


def invalidate_cache():
    cache.delete(CACHE_KEY)


def _all_flags():
    flags = cache.get(CACHE_KEY)
    if flags is None:
        flags = list(FeatureFlag.objects.values("key", "enabled", "rollout_percentage", "audience"))
        cache.set(CACHE_KEY, flags, getattr(settings, "FEATURE_FLAG_CACHE_SECONDS", 30))
    return flags


def principal_of(user):
    """(audience, identity) for a request.user-like object. identity is None
    for anonymous callers."""
    # Imported here: apps.features must not import the domain apps at load time.
    from apps.restaurants.models import Driver, Restaurant
    from apps.students.models import Student

    if isinstance(user, Student):
        return Audience.STUDENTS, f"student:{user.pk}"
    if isinstance(user, Restaurant):
        return Audience.RESTAURANTS, f"restaurant:{user.pk}"
    if isinstance(user, Driver):
        return Audience.DRIVERS, f"driver:{user.pk}"
    return None, None


def rollout_bucket(key, identity):
    """Stable 0..99 for (flag key, principal). Different keys give
    independent buckets, so the same 10% doesn't get every experiment."""
    digest = hashlib.sha256(f"{key}\x00{identity}".encode()).digest()
    return int.from_bytes(digest[:8], "big") % 100


def _evaluate(flag, audience, identity):
    if not flag["enabled"]:
        return False
    if flag["audience"] != Audience.ALL and flag["audience"] != audience:
        return False
    pct = flag["rollout_percentage"]
    if pct >= 100:
        return True
    if pct <= 0 or identity is None:
        return False
    return rollout_bucket(flag["key"], identity) < pct


def flags_for(audience, identity=None):
    """{key: bool} for every flag visible to this audience (audience None =
    only `all` flags)."""
    return {
        f["key"]: _evaluate(f, audience, identity)
        for f in _all_flags()
        if f["audience"] == Audience.ALL or f["audience"] == audience
    }


def flag_enabled(key, user=None, default=False):
    """Server-side check. `user` is request.user (Student / Restaurant /
    Driver / anonymous / None). Unknown key → `default`."""
    audience, identity = principal_of(user)
    for f in _all_flags():
        if f["key"] == key:
            return _evaluate(f, audience, identity)
    return default
