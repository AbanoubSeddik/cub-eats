"""Blanket default throttles (REST_FRAMEWORK["DEFAULT_THROTTLE_CLASSES"]).

A coarse abuse/DoS backstop for *every* endpoint, sized well above real
use — the tight, purpose-specific limits stay on the scoped throttles
(otp_request, order_placement, group_*). Note DRF semantics: a view that
declares its own `throttle_classes` *replaces* these defaults, it doesn't
add to them; every such view today declares a stricter scoped throttle.

Why not DRF's stock AnonRateThrottle/UserRateThrottle: UserRateThrottle
keys on `request.user.pk` alone, and this project has three principal
models (Student, Restaurant, Driver) whose pks overlap — Student #1 and
Restaurant #1 would share one bucket. The principal throttle below keys
on model + pk instead.

Client IP (anon bucket) comes from DRF's get_ident(), which honours
REST_FRAMEWORK["NUM_PROXIES"] (settings: DJANGO_TRUSTED_PROXY_COUNT). With
0 it uses REMOTE_ADDR only, so a client can't dodge the limit with a forged
X-Forwarded-For — but behind a reverse proxy it MUST be set to the number
of proxies, or every visitor shares the proxy's single bucket.
"""

from rest_framework.throttling import SimpleRateThrottle


class AnonBurstThrottle(SimpleRateThrottle):
    """Requests with no authenticated principal — keyed by client IP.
    Generous on purpose: campus Wi-Fi NATs many students behind few IPs,
    and the public endpoints (restaurant list/menu/slots/active deal) are
    hit unauthenticated even by logged-in students."""

    scope = "anon_burst"

    def get_cache_key(self, request, view):
        if getattr(request.user, "is_authenticated", False):
            return None
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class PrincipalBurstThrottle(SimpleRateThrottle):
    """Requests with an authenticated Student/Restaurant/Driver (or Django
    user) — keyed by principal type + pk."""

    scope = "principal_burst"

    def get_cache_key(self, request, view):
        user = request.user
        if not getattr(user, "is_authenticated", False):
            return None
        ident = f"{type(user)._meta.label_lower}-{user.pk}"
        return self.cache_format % {"scope": self.scope, "ident": ident}
