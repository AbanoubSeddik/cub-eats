"""Shared auth plumbing for every WebSocket consumer.

Each consumer: (1) redeems the `?ticket=` from its handshake (refusing the
handshake — before accept() — if there is none or it is invalid, expired,
reused, for another socket kind/resource, or minted with a credential that
is no longer current); (2) after accept, re-checks that its principal is
still authorized every WS_AUTH_RECHECK_SECONDS and whenever an
`auth.revoked` event arrives (sent on driver deactivation/deletion and on
restaurant/driver link regeneration), closing with 4401 (credentials
revoked) or 4004 (no longer allowed for this resource).
"""

import asyncio
import logging
from urllib.parse import parse_qs

from asgiref.sync import sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.conf import settings

from .revocation import REVOKED_CLOSE_CODE
from .tickets import TicketError, redeem_ticket

logger = logging.getLogger(__name__)

FORBIDDEN_CLOSE_CODE = 4004


class TicketAuthConsumer(AsyncJsonWebsocketConsumer):
    ticket_kind = None  # one of tickets.KINDS

    # --- subclass API -----------------------------------------------------
    async def authorize(self, ticket_data):
        """Given a redeemed ticket's payload, return True to accept (and set
        up whatever state the consumer needs), False to refuse."""
        raise NotImplementedError

    async def access_close_code(self):
        """None while still authorized, else the close code to use."""
        raise NotImplementedError

    def ticket_resource(self):
        """The resource the socket path names (must match the ticket's)."""
        return None

    async def joined_groups(self):
        """Channel-layer groups to join once accepted."""
        return []

    # --- plumbing -----------------------------------------------------------
    def _ticket_from_scope(self):
        query = parse_qs(self.scope.get("query_string", b"").decode("latin1"))
        values = query.get("ticket") or [""]
        return values[0]

    async def connect(self):
        try:
            data = await sync_to_async(redeem_ticket)(self._ticket_from_scope(), self.ticket_kind, self.ticket_resource())
        except TicketError as exc:
            logger.info("Refused %s WebSocket: %s", self.ticket_kind, exc)
            await self.close(code=FORBIDDEN_CLOSE_CODE)
            return
        if not await self.authorize(data):
            await self.close(code=FORBIDDEN_CLOSE_CODE)
            return
        self._groups = await self.joined_groups()
        for group in self._groups:
            await self.channel_layer.group_add(group, self.channel_name)
        await self.accept()
        self._recheck_task = asyncio.ensure_future(self._recheck_loop())

    async def disconnect(self, close_code):
        task = getattr(self, "_recheck_task", None)
        if task is not None:
            task.cancel()
        for group in getattr(self, "_groups", []):
            await self.channel_layer.group_discard(group, self.channel_name)

    async def _recheck_loop(self):
        interval = max(1, int(getattr(settings, "WS_AUTH_RECHECK_SECONDS", 30)))
        try:
            while True:
                await asyncio.sleep(interval)
                if await self.close_if_unauthorized():
                    return
        except asyncio.CancelledError:
            pass

    async def close_if_unauthorized(self):
        code = await self.access_close_code()
        if code is None:
            return False
        if getattr(self, "_closed_by_auth", False):
            return True
        self._closed_by_auth = True
        await self.close(code=code)
        return True

    async def auth_revoked(self, event):
        await self.close_if_unauthorized()


def revoked_or_forbidden(revoked):
    return REVOKED_CLOSE_CODE if revoked else FORBIDDEN_CLOSE_CODE
