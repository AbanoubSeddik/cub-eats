"""Tell connected consumers that a credential may have been revoked.

Sent after commit to the principal's own channel-layer group (the same
groups the consumers already join for order events). The consumers don't
trust the event blindly: on `auth.revoked` they re-check that the
credential they were opened with is still current, and close with 4401 if
not — so a spurious or repeated event is harmless, and sockets opened with
the *new* token after a regeneration stay connected.
"""

import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction

from apps.orders.realtime import driver_group_name, restaurant_group_name

logger = logging.getLogger(__name__)

REVOKED_CLOSE_CODE = 4401


def _send(group):
    layer = get_channel_layer()
    if layer is None:
        return
    try:
        async_to_sync(layer.group_send)(group, {"type": "auth.revoked"})
    except Exception:
        # Never let a channel-layer outage undo a revocation; the consumers'
        # periodic re-check still closes the socket.
        logger.exception("Could not broadcast auth.revoked to %s", group)


def revoke_restaurant_sockets(restaurant_id):
    transaction.on_commit(lambda: _send(restaurant_group_name(restaurant_id)))


def revoke_driver_sockets(driver_id):
    transaction.on_commit(lambda: _send(driver_group_name(driver_id)))
