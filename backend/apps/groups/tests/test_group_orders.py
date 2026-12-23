import datetime
from unittest import mock

from asgiref.sync import async_to_sync
from channels.db import database_sync_to_async
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.core.cache import cache
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.groups.models import GroupCartItem, GroupOrder, GroupStatus
from apps.groups.realtime import broadcast_group_state
from apps.groups.routing import websocket_urlpatterns
from apps.groups.services import expire_idle_groups
from apps.orders.models import Order, OrderItem
from apps.orders.serializers import OrderDashboardSerializer, OrderDetailSerializer
from apps.orders.tests.helpers import (
    LOCMEM_CACHES, auth, berlin, frozen_now, make_bundle, make_drop_point, make_menu_item, make_restaurant, make_slot,
    make_student, stripe_ok,
)

IN_MEMORY_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}


@override_settings(CACHES=LOCMEM_CACHES, CHANNEL_LAYERS=IN_MEMORY_LAYERS, GROUP_MAX_MEMBERS=3)
class GroupOrderApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.restaurant = make_restaurant()
        self.wrap = make_menu_item(self.restaurant, "Falafel Wrap", "6.50")
        self.fries = make_menu_item(self.restaurant, "Fries", "3.00")
        self.bundle = make_bundle(self.restaurant, [(self.wrap, 1), (self.fries, 1)], price="8.00")
        self.drop_point = make_drop_point()
        self.host, self.host_token = make_student("Alex")
        self.friend, self.friend_token = make_student("Sam")
        self.stranger, self.stranger_token = make_student("Eve")

    # -- helpers -----------------------------------------------------------
    def create_group(self, **extra):
        payload = {"restaurant_id": self.restaurant.id, "drop_point_id": self.drop_point.id, **extra}
        response = self.client.post(reverse("group-create"), payload, format="json", **auth(self.host_token))
        self.assertEqual(response.status_code, 201, response.data)
        return response.data["code"]

    def post(self, name, code, token, data=None, *args):
        return self.client.post(reverse(name, args=[code, *args]), data or {}, format="json", **auth(token))

    def add(self, code, token, **line):
        return self.post("group-items", code, token, line)

    def checkout(self, code, **extra):
        with stripe_ok():
            return self.post("group-checkout", code, self.host_token, {"payment_method": "cash", "payment_intent_id": "pi_test_group", **extra})

    # -- lifecycle ---------------------------------------------------------
    def test_full_lifecycle_and_contributor_snapshot(self):
        code = self.create_group(items=[{"menu_item_id": self.wrap.id, "quantity": 2, "notes": "no onions"}])
        self.assertGreaterEqual(len(code), 12)  # token_urlsafe(9)

        joined = self.post("group-join", code, self.friend_token)
        self.assertEqual(joined.status_code, 200, joined.data)
        self.assertFalse(joined.data["me"]["is_host"])
        # Joining twice is idempotent.
        self.assertEqual(self.post("group-join", code, self.friend_token).status_code, 200)

        self.assertEqual(self.add(code, self.friend_token, menu_item_id=self.fries.id, quantity=1).status_code, 201)
        state = self.add(code, self.friend_token, bundle_id=self.bundle.id, quantity=1).data

        self.assertEqual(len(state["members"]), 2)
        subtotals = {s["display_name"]: s["amount"] for s in state["subtotals"]}
        self.assertEqual(subtotals, {"Alex": "13.00", "Sam": "11.00"})
        self.assertEqual(state["total"], "24.00")
        # Members are shown by name only — never a phone number.
        self.assertNotIn(self.host.phone_number, str(state))
        self.assertNotIn(self.friend.phone_number, str(state))

        locked = self.post("group-lock", code, self.host_token)
        self.assertEqual(locked.data["status"], GroupStatus.LOCKED)
        # Locked: no joining, no cart edits.
        self.assertEqual(self.post("group-join", code, self.stranger_token).status_code, 409)
        self.assertEqual(self.add(code, self.friend_token, menu_item_id=self.fries.id, quantity=1).status_code, 409)

        response = self.checkout(code)
        self.assertEqual(response.status_code, 201, response.data)
        order = Order.objects.get()
        group = GroupOrder.objects.get(code=code)
        self.assertEqual(group.status, GroupStatus.CHECKED_OUT)
        self.assertEqual(group.order, order)
        self.assertEqual(order.student, self.host)  # one payer
        lines = list(order.items.order_by("id").values_list("name", "contributor_name", "notes", "contributor_id"))
        self.assertEqual(lines, [
            ("Falafel Wrap", "Alex", "no onions", self.host.id),
            ("Fries", "Sam", None, self.friend.id),
            ("Buddy Menu", "Sam", None, self.friend.id),
        ])
        # Snapshot: renaming a member afterwards doesn't rewrite the order.
        self.friend.name = "Samuel"
        self.friend.save()
        self.assertEqual(OrderItem.objects.filter(contributor=self.friend).first().contributor_name, "Sam")

        # Restaurant/driver shapes carry the tag + contributor names; the
        # public (unauthenticated) order endpoint only says "group order".
        dashboard = OrderDashboardSerializer(order).data
        self.assertEqual(dashboard["group"], {"member_count": 2, "host_name": "Alex"})
        self.assertEqual([i["contributor_name"] for i in dashboard["items"]], ["Alex", "Sam", "Sam"])
        public = OrderDetailSerializer(order).data
        self.assertTrue(public["is_group_order"])
        self.assertNotIn("contributor_name", public["items"][0])

        # Ended: no joining, no second checkout.
        self.assertEqual(self.post("group-join", code, self.stranger_token).status_code, 409)
        self.assertEqual(self.checkout(code).status_code, 409)

    def test_unlock_cancel_and_leave(self):
        code = self.create_group(items=[{"menu_item_id": self.wrap.id, "quantity": 1}])
        self.post("group-join", code, self.friend_token)
        self.assertEqual(self.post("group-lock", code, self.host_token).status_code, 200)
        self.assertEqual(self.post("group-unlock", code, self.host_token).data["status"], GroupStatus.OPEN)
        self.add(code, self.friend_token, menu_item_id=self.fries.id, quantity=1)
        self.assertEqual(self.post("group-leave", code, self.friend_token).status_code, 204)
        self.assertFalse(GroupCartItem.objects.filter(member__student=self.friend).exists())  # their lines go too
        self.assertEqual(self.post("group-leave", code, self.host_token).status_code, 400)  # host cancels instead
        self.assertEqual(self.post("group-cancel", code, self.host_token).data["status"], GroupStatus.CANCELLED)
        self.assertEqual(self.post("group-join", code, self.stranger_token).status_code, 409)

    def test_member_cap(self):
        code = self.create_group()
        self.assertEqual(self.post("group-join", code, self.friend_token).status_code, 200)
        self.assertEqual(self.post("group-join", code, self.stranger_token).status_code, 200)  # 3 = cap
        _, fourth = make_student("Jo")
        self.assertEqual(self.post("group-join", code, fourth).status_code, 409)

    def test_idle_expiry(self):
        code = self.create_group()
        with frozen_now(timezone.now() + datetime.timedelta(minutes=121)):
            self.assertEqual(expire_idle_groups(), 1)
            self.assertEqual(self.post("group-join", code, self.friend_token).status_code, 409)
        self.assertEqual(GroupOrder.objects.get(code=code).status, GroupStatus.EXPIRED)

    def test_lazy_expiry_on_read(self):
        code = self.create_group()
        with frozen_now(timezone.now() + datetime.timedelta(minutes=121)):
            response = self.client.get(reverse("group-detail", args=[code]), **auth(self.host_token))
        self.assertEqual(response.data["status"], GroupStatus.EXPIRED)

    def test_host_open_group_cap(self):
        for _ in range(3):
            self.create_group()
        response = self.client.post(
            reverse("group-create"), {"restaurant_id": self.restaurant.id, "drop_point_id": self.drop_point.id},
            format="json", **auth(self.host_token),
        )
        self.assertEqual(response.status_code, 429)

    def test_closed_restaurant_or_unavailable_item_rejected_at_create_and_add(self):
        self.fries.is_available = False
        self.fries.save()
        response = self.client.post(
            reverse("group-create"),
            {"restaurant_id": self.restaurant.id, "drop_point_id": self.drop_point.id, "items": [{"menu_item_id": self.fries.id, "quantity": 1}]},
            format="json", **auth(self.host_token),
        )
        self.assertEqual(response.status_code, 400)
        code = self.create_group()
        other_item = make_menu_item(make_restaurant("Other Place"), "Pizza", "9.00")
        self.assertEqual(self.add(code, self.host_token, menu_item_id=other_item.id, quantity=1).status_code, 400)

    # -- authz -------------------------------------------------------------
    def test_membership_scoping(self):
        code = self.create_group(items=[{"menu_item_id": self.wrap.id, "quantity": 1}])
        line_id = GroupCartItem.objects.get().id

        # Unknown code: 404 for everyone.
        self.assertEqual(self.client.get(reverse("group-detail", args=["doesNotExist1"]), **auth(self.stranger_token)).status_code, 404)
        # Unauthenticated: rejected outright.
        self.assertIn(self.client.get(reverse("group-detail", args=[code])).status_code, (401, 403))

        # Non-member holding the code: preview only — no cart, no phones.
        preview = self.client.get(reverse("group-detail", args=[code]), **auth(self.stranger_token)).data
        self.assertFalse(preview["is_member"])
        self.assertTrue(preview["joinable"])
        self.assertEqual(preview["host_name"], "Alex")
        self.assertNotIn("lines", preview)
        self.assertNotIn(self.host.phone_number, str(preview))

        # Non-member: every member-only endpoint is a 404.
        self.assertEqual(self.add(code, self.stranger_token, menu_item_id=self.fries.id, quantity=1).status_code, 404)
        self.assertEqual(self.client.delete(reverse("group-item-detail", args=[code, line_id]), **auth(self.stranger_token)).status_code, 404)
        self.assertEqual(self.post("group-lock", code, self.stranger_token).status_code, 404)
        self.assertEqual(self.post("group-checkout", code, self.stranger_token, {"payment_method": "cash"}).status_code, 404)
        self.assertEqual(self.post("group-leave", code, self.stranger_token).status_code, 404)

        # Member but not host: can't lock/cancel/checkout, can't touch others' lines.
        self.post("group-join", code, self.friend_token)
        self.assertEqual(self.post("group-lock", code, self.friend_token).status_code, 403)
        self.assertEqual(self.post("group-cancel", code, self.friend_token).status_code, 403)
        self.assertEqual(self.post("group-checkout", code, self.friend_token, {"payment_method": "cash"}).status_code, 403)
        self.assertEqual(self.client.delete(reverse("group-item-detail", args=[code, line_id]), **auth(self.friend_token)).status_code, 404)
        self.assertEqual(
            self.client.patch(reverse("group-item-detail", args=[code, line_id]), {"quantity": 5}, format="json", **auth(self.friend_token)).status_code,
            404,
        )

        # Host can remove anyone's line.
        friend_line = self.add(code, self.friend_token, menu_item_id=self.fries.id, quantity=1).data["lines"][-1]["id"]
        response = self.client.delete(reverse("group-item-detail", args=[code, friend_line]), **auth(self.host_token))
        self.assertEqual(response.status_code, 200)
        self.assertEqual([line["id"] for line in response.data["lines"]], [line_id])

    # -- checkout re-validation -------------------------------------------
    def test_checkout_requires_lock_and_items(self):
        code = self.create_group()
        self.assertEqual(self.checkout(code).status_code, 409)  # not locked
        self.assertEqual(self.post("group-lock", code, self.host_token).status_code, 400)  # empty cart can't lock

    def test_checkout_revalidates_item_availability(self):
        code = self.create_group(items=[{"menu_item_id": self.wrap.id, "quantity": 1}])
        self.post("group-lock", code, self.host_token)
        self.wrap.is_available = False
        self.wrap.save()
        response = self.checkout(code)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(GroupOrder.objects.get(code=code).status, GroupStatus.LOCKED)

    def test_checkout_revalidates_bundle_window(self):
        code = self.create_group(items=[{"bundle_id": self.bundle.id, "quantity": 1}])
        self.post("group-lock", code, self.host_token)
        self.bundle.starts_at = timezone.now() - datetime.timedelta(hours=2)
        self.bundle.ends_at = timezone.now() - datetime.timedelta(hours=1)
        self.bundle.save()
        self.assertEqual(self.checkout(code).status_code, 400)
        self.assertEqual(Order.objects.count(), 0)

    def test_checkout_revalidates_closed_restaurant(self):
        code = self.create_group(items=[{"menu_item_id": self.wrap.id, "quantity": 1}])
        self.post("group-lock", code, self.host_token)
        self.restaurant.is_active = False
        self.restaurant.save()
        self.assertEqual(self.checkout(code).status_code, 400)

    def test_scheduled_group_checkout_snapshots_slot(self):
        now = berlin(2026, 12, 23, 14)
        slot = make_slot(self.restaurant, 19)
        with frozen_now(now):
            code = self.create_group(
                items=[{"menu_item_id": self.wrap.id, "quantity": 1}], delivery_slot_id=slot.id, scheduled_for=berlin(2026, 12, 23, 19).isoformat(),
            )
            self.post("group-lock", code, self.host_token)
            response = self.checkout(code, delivery_slot_id=slot.id, scheduled_for=berlin(2026, 12, 23, 19).isoformat())
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(Order.objects.get().scheduled_for, berlin(2026, 12, 23, 19))

        # Past cutoff at checkout time: rejected, even though the group proposed it.
        with frozen_now(now):
            code2 = self.create_group(items=[{"menu_item_id": self.wrap.id, "quantity": 1}])
            self.post("group-lock", code2, self.host_token)
        with frozen_now(berlin(2026, 12, 23, 18, 45)):
            late = self.checkout(code2, delivery_slot_id=slot.id, scheduled_for=berlin(2026, 12, 23, 19).isoformat())
        self.assertEqual(late.status_code, 400)

    def test_checkout_uses_normal_payment_rules(self):
        code = self.create_group(items=[{"menu_item_id": self.wrap.id, "quantity": 1}])
        self.post("group-lock", code, self.host_token)
        # No payment intent and no credit → rejected before any order exists.
        response = self.post("group-checkout", code, self.host_token, {"payment_method": "cash"})
        self.assertEqual(response.status_code, 400)
        # Stripe says not paid → 402.
        from apps.payments.checkout import CheckoutPaymentError

        with mock.patch("apps.payments.checkout._verify", side_effect=CheckoutPaymentError("not paid", 402)):
            response = self.post("group-checkout", code, self.host_token, {"payment_method": "cash", "payment_intent_id": "pi_x"})
        self.assertEqual(response.status_code, 402)
        self.assertEqual(Order.objects.count(), 0)


@override_settings(CACHES=LOCMEM_CACHES, CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class GroupOrderWebSocketTests(TransactionTestCase):
    """Real consumer over the in-memory channel layer, authenticated with a
    real single-use ticket from POST /api/ws-tickets/groups/<code>/.
    TransactionTestCase because the consumer's DB lookups run on another
    thread/connection, which can't see a TestCase's uncommitted rows."""

    def setUp(self):
        cache.clear()
        self.restaurant = make_restaurant()
        make_menu_item(self.restaurant)
        self.host, self.host_token = make_student("Alex")
        self.stranger, self.stranger_token = make_student("Eve")
        self.group = GroupOrder.objects.create(host=self.host, restaurant=self.restaurant, drop_point=make_drop_point())
        self.group.members.create(student=self.host, position=1)

    def ticket(self, code, token):
        response = APIClient().post(reverse("ws-ticket-group", args=[code]), **auth(token))
        return response.status_code, response.data.get("ticket") if response.status_code == 201 else None

    def communicator(self, ticket):
        return WebsocketCommunicator(URLRouter(websocket_urlpatterns), f"/ws/groups/?ticket={ticket}")

    def test_member_receives_live_state(self):
        _, ticket = self.ticket(self.group.code, self.host_token)

        async def scenario():
            communicator = self.communicator(ticket)
            connected, _ = await communicator.connect()
            self.assertTrue(connected)
            await database_sync_to_async(broadcast_group_state)(self.group)
            message = await communicator.receive_json_from(timeout=2)
            self.assertEqual(message["event"], "group.state")
            self.assertEqual(message["group"]["code"], self.group.code)
            self.assertNotIn(self.host.phone_number, str(message))
            await communicator.disconnect()

        async_to_sync(scenario)()

    def test_non_member_gets_no_ticket(self):
        self.assertEqual(self.ticket(self.group.code, self.stranger_token), (404, None))

    def test_bad_token_and_unknown_code_get_no_ticket(self):
        self.assertEqual(self.ticket(self.group.code, "00000000-0000-0000-0000-000000000000")[0], 401)
        self.assertEqual(self.ticket(self.group.code, "0000000000000000000000000000-0000000")[0], 401)
        self.assertEqual(self.ticket("unknownCode1", self.host_token)[0], 404)

    def test_missing_or_garbage_ticket_rejected(self):
        for ticket in ["", "garbage"]:
            communicator = self.communicator(ticket)
            connected, close_code = async_to_sync(communicator.connect)()
            self.assertFalse(connected)
            self.assertEqual(close_code, 4004)

    def test_removed_member_stops_receiving(self):
        _, ticket = self.ticket(self.group.code, self.host_token)

        async def scenario():
            communicator = self.communicator(ticket)
            connected, _ = await communicator.connect()
            self.assertTrue(connected)
            await database_sync_to_async(lambda: self.group.members.filter(student=self.host).delete())()
            await database_sync_to_async(broadcast_group_state)(self.group)
            output = await communicator.receive_output(timeout=2)
            self.assertEqual(output["type"], "websocket.close")
            self.assertEqual(output["code"], 4004)

        async_to_sync(scenario)()
