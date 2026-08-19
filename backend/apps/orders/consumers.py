from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.core.exceptions import ValidationError

from apps.restaurants.models import Restaurant

from .models import Order
from .realtime import order_group_name, restaurant_group_name


class RestaurantDashboardConsumer(AsyncJsonWebsocketConsumer):
    """One group per restaurant. Every dashboard tab/client for a restaurant
    joins the same group, so a new order or a status change (e.g. one staff
    member accepting an order) is reflected live in all of them.

    Auth: the restaurant's dashboard_token is passed in the URL — this is
    the minimal token-link access scheme from CLAUDE.md's Auth section,
    matching however the dashboard itself will authenticate.
    """

    async def connect(self):
        token = self.scope["url_route"]["kwargs"]["token"]
        restaurant = await self._get_restaurant(token)
        if restaurant is None:
            await self.close(code=4004)
            return

        self.group_name = restaurant_group_name(restaurant.id)
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        if hasattr(self, "group_name"):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)

    @database_sync_to_async
    def _get_restaurant(self, token):
        # The URL regex only constrains the token to 36 hex/dash characters,
        # not real UUID grouping (e.g. dashes in the wrong places still
        # match) — Postgres/psycopg reject that as an invalid UUID literal,
        # which Django surfaces as ValidationError. Treat that the same as
        # "no such token" rather than letting it crash the connection.
        try:
            # Not filtered by is_active — see DashboardTokenAuthentication's
            # matching comment: a closed restaurant's dashboard connection
            # must keep working so it can reopen itself.
            return Restaurant.objects.filter(dashboard_token=token).first()
        except ValidationError:
            return None

    # Dispatched from realtime.py via channel_layer.group_send(..., {"type": "order.new", ...})
    async def order_new(self, event):
        await self.send_json(event["payload"])

    async def order_status_changed(self, event):
        await self.send_json(event["payload"])

    async def order_assignment_changed(self, event):
        await self.send_json(event["payload"])


class OrderStatusConsumer(AsyncJsonWebsocketConsumer):
    """One group per order. The student app subscribes to its own order
    right after placing it, to receive live status pushes (confirmed,
    refused, out_for_delivery)."""

    async def connect(self):
        order_id = self.scope["url_route"]["kwargs"]["order_id"]
        exists = await self._order_exists(order_id)
        if not exists:
            await self.close(code=4004)
            return

        self.group_name = order_group_name(order_id)
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        if hasattr(self, "group_name"):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)

    @database_sync_to_async
    def _order_exists(self, order_id):
        return Order.objects.filter(pk=order_id).exists()

    async def order_status_changed(self, event):
        await self.send_json(event["payload"])
