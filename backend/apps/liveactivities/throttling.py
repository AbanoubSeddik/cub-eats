from rest_framework.throttling import UserRateThrottle


class LiveActivityTokenThrottle(UserRateThrottle):
    """Per student (Student.is_authenticated, keyed on its pk)."""

    scope = "live_activity_token"
