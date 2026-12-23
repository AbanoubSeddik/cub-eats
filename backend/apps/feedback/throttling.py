from rest_framework.throttling import UserRateThrottle

# Per authenticated principal (Student.pk); rates in settings
# (FEEDBACK_*_RATE). Abuse guard, not a product limit — the product limits
# (one rating per order, one open report per order, max open reports per
# student) are enforced in services.py.


class RatingThrottle(UserRateThrottle):
    scope = "feedback_rating"


class ProblemReportThrottle(UserRateThrottle):
    scope = "feedback_report"


class FeedbackReadThrottle(UserRateThrottle):
    scope = "feedback_read"
