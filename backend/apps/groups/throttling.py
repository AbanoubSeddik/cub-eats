from rest_framework.throttling import UserRateThrottle


class GroupCreateThrottle(UserRateThrottle):
    scope = "group_create"


class GroupCartThrottle(UserRateThrottle):
    """Caps shared-cart edits per student — each one fans out a WS push to
    every member, so a scripted loop would otherwise amplify."""

    scope = "group_cart"
