import json
import logging

from django.conf import settings
from pywebpush import WebPushException, webpush

from .models import PushSubscription
from .push_endpoints import is_allowed_push_endpoint

logger = logging.getLogger(__name__)

# 404/410 both mean the push service has permanently invalidated this
# subscription (uninstalled, permission revoked, browser data cleared) —
# expected/routine, not an error worth logging loudly. Anything else (5xx,
# network error, bad VAPID config) is a real problem and gets logged.
DEAD_SUBSCRIPTION_STATUSES = {404, 410}


def send_push_to_students(queryset, title, body):
    """Sends a real Web Push notification to every PushSubscription
    belonging to any student in `queryset`. Best-effort per subscription —
    one dead/failing subscription never blocks the rest of the broadcast.
    Dead subscriptions (410 Gone / 404 Not Found from the push service,
    e.g. the student uninstalled or cleared site data) are deleted so they
    stop being retried forever; any other failure is logged and left alone
    (could be transient).

    Returns the count of subscriptions successfully pushed to.
    """
    if not settings.VAPID_PRIVATE_KEY:
        logger.warning("VAPID_PRIVATE_KEY not configured — skipping push send.")
        return 0

    subscriptions = PushSubscription.objects.filter(student__in=queryset)
    payload = json.dumps({"title": title, "body": body})
    sent = 0
    dead_ids = []

    for subscription in subscriptions:
        # Defense in depth for security audit H1 (SSRF): the subscribe
        # serializer now rejects non-push-service endpoints, but rows stored
        # before that fix (or made non-conforming by a later allowlist
        # change) must never be contacted either. Deleted, not just
        # skipped — a browser will re-subscribe a legitimate one on its next
        # ensurePushSubscription() call.
        if not is_allowed_push_endpoint(subscription.endpoint):
            logger.warning("Deleting push subscription %s: endpoint not on the push-service allowlist.", subscription.id)
            dead_ids.append(subscription.id)
            continue
        subscription_info = {
            "endpoint": subscription.endpoint,
            "keys": {"p256dh": subscription.p256dh, "auth": subscription.auth},
        }
        try:
            webpush(
                subscription_info=subscription_info,
                data=payload,
                vapid_private_key=settings.VAPID_PRIVATE_KEY,
                vapid_claims={"sub": settings.VAPID_SUBJECT},
                # Bounded so one slow/hanging endpoint can't stall a
                # broadcast (or the request that triggered it) indefinitely.
                timeout=10,
            )
            sent += 1
        except WebPushException as exc:
            status_code = exc.response.status_code if exc.response is not None else None
            if status_code in DEAD_SUBSCRIPTION_STATUSES:
                dead_ids.append(subscription.id)
            else:
                logger.error("Push send failed for subscription %s: %s", subscription.id, exc)
        except Exception:
            # Deliberately broad: confirmed live that a malformed
            # p256dh/auth pair raises a bare ValueError from the payload
            # encryption step (http_ece), not a WebPushException — same
            # would apply to a DNS failure/connection refused reaching an
            # unreachable endpoint. Any of these must stay scoped to this
            # one subscription; letting it propagate would abort the
            # webpush() calls for every remaining student in the same
            # broadcast, not just this one. Logged (not silently
            # swallowed) since — unlike a clean 404/410 — this could be a
            # real bug rather than routine subscription churn.
            logger.exception("Unexpected error sending push to subscription %s", subscription.id)

    if dead_ids:
        PushSubscription.objects.filter(id__in=dead_ids).delete()

    return sent
