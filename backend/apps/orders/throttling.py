from rest_framework.throttling import UserRateThrottle


class OrderPlacementThrottle(UserRateThrottle):
    """Basic rate limiting on order placement per student — a custom scope
    on top of DRF's stock UserRateThrottle (keys on request.user.pk, i.e.
    the authenticated Student; see Student.is_authenticated) rather than
    hand-rolling a phone/session-keyed counter. Rate is generous enough
    that a student placing several real orders in a row (breakfast, lunch,
    reordering to fix a mistake, ...) never trips it — this exists to stop
    a scripted rapid-fire spam loop, not to second-guess normal usage."""

    scope = "order_placement"


class ReadyTimeAdjustThrottle(UserRateThrottle):
    """Per-restaurant cap on "+10 min" / "Ready now" calls across all its
    orders (the per-order cap lives in services.adjust_ready_time). Keys on
    the authenticated Restaurant (Restaurant.is_authenticated)."""

    scope = "ready_time_adjust"
