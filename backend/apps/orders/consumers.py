"""WebSocket consumers for the restaurant dashboard, the driver app and
per-order student tracking.

Auth: every socket presents a single-use, ≤60 s ticket (`?ticket=`)
minted by an authenticated HTTP endpoint (apps/realtime/views.py) — no
bearer token ever appears in a WebSocket URL any more. The handshake is
refused for a missing/invalid/expired/reused/mismatched ticket, and every
consumer re-validates its principal periodically and on `auth.revoked`
(see apps/realtime/consumers.TicketAuthConsumer)."""

from channels.db import database_sync_to_async

from apps.realtime import principals
from apps.realtime.consumers import TicketAuthConsumer, revoked_or_forbidden

from .access import student_can_view_order
from .realtime import driver_group_name, order_group_name, restaurant_group_name


class RestaurantDashboardConsumer(TicketAuthConsumer):
    """One group per restaurant. Every dashboard tab/client for a restaurant
    joins the same group, so a new order or a status change (e.g. one staff
    member accepting an order) is reflected live in all of them.

    Not filtered by is_active — a closed restaurant's dashboard must keep
    working so it can reopen itself (see DashboardTokenAuthentication)."""

    ticket_kind = "restaurant"

    async def authorize(self, ticket_data):
        self.restaurant_id = ticket_data["p"]
        self.credential = ticket_data["c"]
        # Refuses a ticket minted with a token that was regenerated before
        # the socket connected.
        return await database_sync_to_async(principals.restaurant_still_valid)(self.restaurant_id, self.credential)

    async def access_close_code(self):
        ok = await database_sync_to_async(principals.restaurant_still_valid)(self.restaurant_id, self.credential)
        return None if ok else revoked_or_forbidden(True)

    async def joined_groups(self):
        return [restaurant_group_name(self.restaurant_id)]

    # Dispatched from realtime.py via channel_layer.group_send(..., {"type": "order.new", ...})
    async def order_new(self, event):
        await self.send_json(event["payload"])

    async def order_status_changed(self, event):
        await self.send_json(event["payload"])

    async def order_assignment_changed(self, event):
        await self.send_json(event["payload"])

    async def order_eta_changed(self, event):
        await self.send_json(event["payload"])

    async def driver_location(self, event):
        await self.send_json(event["payload"])


class DriverConsumer(TicketAuthConsumer):
    """One group per driver: newly batch-dispatched orders (and their own
    mark-delivered removal, for multi-device consistency) arrive live.
    Closed with 4401 as soon as the driver is deactivated, deleted or their
    link is regenerated."""

    ticket_kind = "driver"

    async def authorize(self, ticket_data):
        self.driver_id = ticket_data["p"]
        self.credential = ticket_data["c"]
        return await database_sync_to_async(principals.driver_still_valid)(self.driver_id, self.credential)

    async def access_close_code(self):
        ok = await database_sync_to_async(principals.driver_still_valid)(self.driver_id, self.credential)
        return None if ok else revoked_or_forbidden(True)

    async def joined_groups(self):
        return [driver_group_name(self.driver_id)]

    async def order_updated(self, event):
        await self.send_json(event["payload"])

    async def order_upcoming_changed(self, event):
        await self.send_json(event["payload"])


class OrderStatusConsumer(TicketAuthConsumer):
    """One group per order: live status pushes and the driver's live
    position while out for delivery. Only for the student who placed the
    order or a member of the group order it came from (the ticket endpoint
    and this consumer both use orders.access)."""

    ticket_kind = "order"

    def ticket_resource(self):
        return int(self.scope["url_route"]["kwargs"]["order_id"])

    async def authorize(self, ticket_data):
        self.order_id = self.ticket_resource()
        self.student_id = ticket_data["p"]
        self.session_id = ticket_data["c"]
        return await self.access_close_code() is None

    @database_sync_to_async
    def access_close_code(self):
        if not principals.student_session_still_valid(self.session_id, self.student_id):
            return revoked_or_forbidden(True)
        if not student_can_view_order(self.student_id, self.order_id):
            return revoked_or_forbidden(False)
        return None

    async def joined_groups(self):
        return [order_group_name(self.order_id)]

    async def order_status_changed(self, event):
        await self.send_json(event["payload"])

    async def order_eta_changed(self, event):
        await self.send_json(event["payload"])

    async def driver_location(self, event):
        await self.send_json(event["payload"])
