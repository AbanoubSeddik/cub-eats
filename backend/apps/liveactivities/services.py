"""Token registration and the post-commit Live Activity fan-out.

Hooked into apps/orders/services.py with one ``transaction.on_commit`` line
next to each existing WS notify (status transition, ready-time change):
commit-then-side-effect and best-effort, exactly like the web push in
apps/students/push.py — nothing here can block, undo or fail an order
transition.
"""

import logging
import time
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.orders.models import Order, OrderStatus

from . import apns, content, crypto
from .models import LiveActivityToken

logger = logging.getLogger(__name__)

REASON_STATUS = "status"
REASON_ETA = "eta"


def purge_expired_tokens(now=None):
    now = now or timezone.now()
    cutoff = now - timedelta(hours=settings.LIVE_ACTIVITY_TOKEN_MAX_AGE_HOURS)
    return LiveActivityToken.objects.filter(updated_at__lt=cutoff).delete()[0]


def register_token(*, order, student, token):
    """Upsert this device's activity token for ``order``. One activity per
    (order, student) in the app, so a new token replaces that student's
    previous one (ActivityKit rotates tokens; Apple: invalidate the old one).
    The caller has already checked the student may see the order."""
    digest = crypto.token_digest(token)
    with transaction.atomic():
        LiveActivityToken.objects.filter(order=order, student=student).exclude(token_digest=digest).delete()
        row, _created = LiveActivityToken.objects.update_or_create(
            token_digest=digest,
            defaults={"order": order, "student": student, "token_ciphertext": crypto.encrypt_token(token)},
        )
        # Group orders: every member may run an activity; cap the fan-out.
        extra = list(
            LiveActivityToken.objects.filter(order=order).order_by("-updated_at").values_list("id", flat=True)[
                settings.LIVE_ACTIVITY_MAX_TOKENS_PER_ORDER:
            ]
        )
        if extra:
            LiveActivityToken.objects.filter(id__in=extra).delete()
    purge_expired_tokens()
    return row


def unregister_token(*, order, student):
    return LiveActivityToken.objects.filter(order=order, student=student).delete()[0]


def schedule_order_update(order, reason=REASON_STATUS):
    """Call inside the transaction that changed the order; sends after
    commit. The one-line hook used by apps/orders/services.py."""
    order_id = order.pk
    transaction.on_commit(lambda: notify_order_changed(order_id, reason=reason))


def _alert_for(order):
    if order.status == OrderStatus.OUT_FOR_DELIVERY:
        return {
            "title": "Out for delivery",
            "body": f"Order #{order.order_number} is on its way — head to {content.drop_off_label(order)}.",
        }
    return None


def notify_order_changed(order_id, reason=REASON_STATUS):
    """Best-effort: never raises. Returns the number of pushes APNs accepted."""
    try:
        return _notify(order_id, reason)
    except Exception:
        logger.exception("Live Activity push for order %s failed unexpectedly", order_id)
        return 0


def _notify(order_id, reason):
    tokens = list(LiveActivityToken.objects.filter(order_id=order_id))
    if not tokens:
        return 0
    order = Order.objects.select_related("restaurant", "drop_point__college", "driver").get(pk=order_id)
    ending = content.is_ending(order)

    config = apns.load_config()
    transport = apns.get_transport() if config else None
    if config is None or transport is None:
        if ending:
            LiveActivityToken.objects.filter(order_id=order_id).delete()
        return 0

    now = timezone.now()
    payload = apns.build_payload(order, now=now, alert=_alert_for(order) if reason == REASON_STATUS else None)
    body = apns.encode_payload(payload)
    priority = apns.PRIORITY_IMMEDIATE if (reason == REASON_STATUS or ending) else apns.PRIORITY_LOW
    expiration = int(time.time()) + settings.LIVE_ACTIVITY_PUSH_EXPIRATION_SECONDS
    cache = apns.provider_token_cache(config)

    sent, dead_ids = 0, []
    for row in tokens:
        device_token = crypto.decrypt_token(row.token_ciphertext)
        if device_token is None:
            dead_ids.append(row.id)
            continue
        response = None
        for _attempt in range(2):
            headers = apns.build_headers(
                provider_token=cache.get(), topic=config.topic, priority=priority, expiration=expiration,
            )
            try:
                response = transport.post(host=config.host, device_token=device_token, headers=headers, body=body)
            except Exception:
                logger.exception("APNs request failed for Live Activity token %s (order %s)", row.id, order_id)
                response = None
                break
            if response.status == 403 and response.reason in ("ExpiredProviderToken", "InvalidProviderToken"):
                cache.invalidate()
                continue
            break
        if response is None:
            continue
        if response.status == 200:
            sent += 1
            LiveActivityToken.objects.filter(pk=row.pk).update(last_sent_at=now)
        elif response.status == 410 or response.reason in apns.DEAD_TOKEN_REASONS:
            dead_ids.append(row.id)
        else:
            logger.error(
                "APNs rejected Live Activity push for order %s (token %s): %s %s",
                order_id, row.id, response.status, response.reason,
            )

    if ending:
        # The activity is over: keep nothing.
        LiveActivityToken.objects.filter(order_id=order_id).delete()
    elif dead_ids:
        LiveActivityToken.objects.filter(id__in=dead_ids).delete()
    return sent
