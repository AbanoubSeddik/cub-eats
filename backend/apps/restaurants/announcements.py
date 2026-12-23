"""Per-restaurant limit on Happy Hour announcement pushes (security audit
M7).

DashboardDealsView used to be "deliberately NOT throttled" on the theory
that the one-active-deal rule rate-limits it. The audit disproved that: 5
deals with non-overlapping (even future/past) windows created back to back
→ 5 pushes to every opted-in student. A push channel that spams once is
muted forever by students, which hurts every restaurant on the platform.

Rule: at most DEAL_ANNOUNCEMENTS_PER_DAY announcement broadcasts per
restaurant in any rolling 24h window. Creating the deal itself is never
blocked — only the push is skipped, and the response says so
(`announcement_skipped` + a reason the dashboard shows).

State lives in the Django cache (Redis), as a list of send timestamps per
restaurant — no migration needed, same backing store as every DRF throttle
in this project. Fails closed: if the cache is unreachable the push is
skipped (a missed marketing push is harmless; an unmetered one isn't).
Two simultaneous creates by the same restaurant could in theory both pass
the check (read-modify-write); acceptable at this scale — worst case is one
extra push, not an unbounded number.
"""

import logging
import time

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

WINDOW_SECONDS = 24 * 60 * 60


def _key(restaurant_id):
    return f"deal_announcements:{restaurant_id}"


def try_consume_announcement(restaurant_id):
    """True (and records the send) if this restaurant may announce now;
    False if it's at the limit or the cache is unavailable."""
    limit = settings.DEAL_ANNOUNCEMENTS_PER_DAY
    now = time.time()
    try:
        history = [ts for ts in (cache.get(_key(restaurant_id)) or []) if ts > now - WINDOW_SECONDS]
        if len(history) >= limit:
            return False
        history.append(now)
        cache.set(_key(restaurant_id), history, timeout=WINDOW_SECONDS)
    except Exception:
        logger.exception("Deal announcement limiter: cache unavailable — skipping push (fail closed).")
        return False
    return True
