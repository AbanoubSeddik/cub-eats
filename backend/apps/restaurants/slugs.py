"""Public, human-readable restaurant slugs for the "Order on CUB Eats" share
link (`<STUDENT_APP_BASE_URL>/r/<slug>` — see CLAUDE.md's "Restaurant share
link" section).

Kept as a plain module (not a model method) so the backfill data migration
(restaurants/0010) can import the exact same generation logic as live
saves without importing the model class itself — a historical migration
must work against `apps.get_model()`'s frozen model, never the current one,
but a pure string function is safe to share.
"""

from django.utils.text import slugify

SLUG_MAX_LENGTH = 60

# Fallback base when a name slugifies to nothing — e.g. a name written
# entirely in Arabic script (one of the dashboard's 4 languages), which
# ASCII slugify() drops completely. A link like /r/restaurant-2 is less
# pretty but still stable and unique; admin can always rename it.
FALLBACK_SLUG = "restaurant"


def base_slug(name: str) -> str:
    # ASCII-only on purpose: the link gets pasted into WhatsApp and typed by
    # hand, where a percent-encoded unicode slug reads as gibberish.
    # Leave room for a "-NN" de-duplication suffix within max_length.
    return slugify(name or "")[: SLUG_MAX_LENGTH - 4].strip("-") or FALLBACK_SLUG


def unique_slug(name: str, taken) -> str:
    """First of `base`, `base-2`, `base-3`, … not in `taken` (any container
    supporting `in` — a set during the backfill, a queryset-backed check
    for live saves)."""
    base = base_slug(name)
    candidate = base
    n = 2
    while candidate in taken:
        candidate = f"{base}-{n}"
        n += 1
    return candidate
