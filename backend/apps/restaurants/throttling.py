from rest_framework.throttling import UserRateThrottle


class RushHourAlertThrottle(UserRateThrottle):
    """Limits how often a single restaurant can broadcast a rush-hour push
    to every subscribed student — same DRF UserRateThrottle approach as
    OrderPlacementThrottle (keys on request.user.pk, i.e. the authenticated
    Restaurant; see Restaurant.is_authenticated). Exists to prevent
    notification fatigue: a channel students learn to ignore or disable
    loses value for every restaurant using it, not just the one that
    over-sent. Rate is configurable via RUSH_HOUR_ALERTS_PER_DAY (see
    settings.py's DEFAULT_THROTTLE_RATES) for local testing."""

    scope = "rush_hour_alert"
