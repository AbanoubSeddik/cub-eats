"""Per-IP limit on the two public invite endpoints (check + redeem).
Reuses the payment-intent IP throttle's identity rule: REMOTE_ADDR only
unless REST_FRAMEWORK["NUM_PROXIES"] is set, so a client-chosen
X-Forwarded-For can't rotate the bucket. Rate: "onboarding_invite_ip"
(env ONBOARDING_INVITE_RATE_IP, default 20/hour)."""

from apps.payments.throttling import PaymentIntentIPThrottle


class InviteIPThrottle(PaymentIntentIPThrottle):
    scope = "onboarding_invite_ip"
