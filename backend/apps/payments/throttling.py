"""Rate limits on PaymentIntent creation — the card-testing vector (an
attacker scripting intent creation to get client secrets to test stolen
cards against). Applied to every endpoint that creates an intent (solo
`payments/create-intent/`, group `groups/<code>/payment-intent/`), on top
of student authentication. Rates: DEFAULT_THROTTLE_RATES
"payment_intent" / "payment_intent_ip" (env PAYMENT_INTENT_RATE_STUDENT /
PAYMENT_INTENT_RATE_IP)."""

from rest_framework.settings import api_settings
from rest_framework.throttling import SimpleRateThrottle, UserRateThrottle


class PaymentIntentStudentThrottle(UserRateThrottle):
    scope = "payment_intent"


class PaymentIntentIPThrottle(SimpleRateThrottle):
    """Per client IP, across all students — a backstop against one host
    farming many student sessions. Uses REMOTE_ADDR only unless
    REST_FRAMEWORK["NUM_PROXIES"] is configured: DRF's default would
    otherwise trust a client-supplied X-Forwarded-For, which an attacker
    can rotate to dodge the limit. Behind a reverse proxy, set
    NUM_PROXIES."""

    scope = "payment_intent_ip"

    def get_ident(self, request):
        if api_settings.NUM_PROXIES is None:
            return request.META.get("REMOTE_ADDR", "")
        return super().get_ident(request)

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


PAYMENT_INTENT_THROTTLES = [PaymentIntentStudentThrottle, PaymentIntentIPThrottle]
