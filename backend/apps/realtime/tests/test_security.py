"""Security hardening: order visibility, WebSocket tickets, origin checks,
token hashing/rotation/revocation, 401s and log redaction.

See CLAUDE.md "Security hardening: tokens & realtime"."""

import hashlib
import logging
import time
import uuid
from unittest import mock

from asgiref.sync import async_to_sync
from channels.db import database_sync_to_async
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.core.cache import cache
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.groups.models import GroupOrder
from apps.groups.routing import websocket_urlpatterns as group_ws_urlpatterns
from apps.orders.models import Order, OrderStatus
from apps.orders.realtime import notify_status_changed
from apps.orders.routing import websocket_urlpatterns as order_ws_urlpatterns
from apps.orders.tests.helpers import LOCMEM_CACHES, auth, make_drop_point, make_restaurant, make_student
from apps.realtime.tickets import TicketError, issue_ticket, redeem_ticket
from apps.restaurants.models import Driver, Restaurant
from apps.restaurants.tokens import hash_token
from apps.students.models import StudentSession
from config.logging_filters import RedactTokensFilter

IN_MEMORY_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
ROUTER = URLRouter(order_ws_urlpatterns + group_ws_urlpatterns)
ALLOWED_ORIGIN = (b"origin", b"http://localhost:5174")


def make_order(student, restaurant, drop_point, status=OrderStatus.PLACED, **kwargs):
    return Order.objects.create(
        student=student, restaurant=restaurant, drop_point=drop_point, payment_method="cash",
        service_fee_amount="0.75", status=status, **kwargs,
    )


def post_ticket(name, token, *args):
    response = APIClient().post(reverse(name, args=args), **auth(token))
    return response.status_code, (response.data or {}).get("ticket")


# ---------------------------------------------------------------- C1 -------
@override_settings(CACHES=LOCMEM_CACHES, CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class OrderDetailVisibilityTests(TestCase):
    def setUp(self):
        self.restaurant = make_restaurant()
        self.drop_point = make_drop_point()
        self.owner, self.owner_token = make_student("Alex")
        self.member, self.member_token = make_student("Sam")
        self.stranger, self.stranger_token = make_student("Eve")
        self.order = make_order(self.owner, self.restaurant, self.drop_point, custom_address="")
        group = GroupOrder.objects.create(host=self.owner, restaurant=self.restaurant, drop_point=self.drop_point, order=self.order)
        group.members.create(student=self.owner, position=1)
        group.members.create(student=self.member, position=2)

    def get(self, token=None, order_id=None):
        headers = auth(token) if token else {}
        return self.client.get(reverse("order-detail", args=[order_id or self.order.id]), **headers)

    def test_unauthenticated_is_401(self):
        response = self.get()
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response["WWW-Authenticate"], "Bearer")

    def test_invalid_token_is_401(self):
        self.assertEqual(self.get(str(uuid.uuid4())).status_code, 401)

    def test_other_student_is_404(self):
        self.assertEqual(self.get(self.stranger_token).status_code, 404)

    def test_restaurant_token_is_401(self):
        self.assertEqual(self.get(self.restaurant.dashboard_token).status_code, 401)

    def test_owner_and_group_member_are_200(self):
        for token in (self.owner_token, self.member_token):
            response = self.get(token)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.data["id"], self.order.id)

    def test_unknown_order_is_404(self):
        self.assertEqual(self.get(self.owner_token, order_id=999_999).status_code, 404)


# ---------------------------------------------------------- tickets --------
@override_settings(CACHES=LOCMEM_CACHES)
class TicketUnitTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_valid_ticket_redeems_once(self):
        ticket = issue_ticket("order", 7, resource=42, credential="9")
        data = redeem_ticket(ticket, "order", 42)
        self.assertEqual((data["p"], data["r"], data["c"]), (7, 42, "9"))
        with self.assertRaises(TicketError):
            redeem_ticket(ticket, "order", 42)

    def test_wrong_kind_or_resource_rejected(self):
        with self.assertRaises(TicketError):
            redeem_ticket(issue_ticket("driver", 1), "restaurant")
        with self.assertRaises(TicketError):
            redeem_ticket(issue_ticket("order", 1, resource=42), "order", 43)

    def test_tampered_ticket_rejected(self):
        ticket = issue_ticket("restaurant", 1, credential="x")
        with self.assertRaises(TicketError):
            redeem_ticket(ticket[:-2] + ("AA" if not ticket.endswith("AA") else "BB"), "restaurant")

    @override_settings(WS_TICKET_MAX_AGE_SECONDS=30)
    def test_expired_ticket_rejected(self):
        ticket = issue_ticket("restaurant", 1, credential="x")
        with mock.patch("django.core.signing.time.time", return_value=time.time() + 31):
            with self.assertRaises(TicketError):
                redeem_ticket(ticket, "restaurant")

    @override_settings(WS_TICKET_MAX_AGE_SECONDS=3600)
    def test_lifetime_is_capped_at_60s(self):
        ticket = issue_ticket("restaurant", 1, credential="x")
        with mock.patch("django.core.signing.time.time", return_value=time.time() + 61):
            with self.assertRaises(TicketError):
                redeem_ticket(ticket, "restaurant")


@override_settings(CACHES=LOCMEM_CACHES, CHANNEL_LAYERS=IN_MEMORY_LAYERS, WS_AUTH_RECHECK_SECONDS=1)
class WebSocketTicketTests(TransactionTestCase):
    """Every socket type end-to-end: ticket from the real HTTP endpoint, the
    real consumer over the in-memory channel layer."""

    def setUp(self):
        cache.clear()
        self.restaurant = make_restaurant()
        self.dashboard_token = self.restaurant.dashboard_token
        self.other_restaurant = make_restaurant("Other Place")
        self.driver = Driver.objects.create(restaurant=self.restaurant, name="Dana")
        self.driver_token = self.driver.token
        self.drop_point = make_drop_point()
        self.owner, self.owner_token = make_student("Alex")
        self.member, self.member_token = make_student("Sam")
        self.stranger, self.stranger_token = make_student("Eve")
        self.order = make_order(self.owner, self.restaurant, self.drop_point)
        self.other_order = make_order(self.stranger, self.restaurant, self.drop_point)
        self.group = GroupOrder.objects.create(host=self.owner, restaurant=self.restaurant, drop_point=self.drop_point, order=self.order)
        self.group.members.create(student=self.owner, position=1)
        self.group.members.create(student=self.member, position=2)

    def connect(self, path, app=ROUTER, origin=ALLOWED_ORIGIN):
        async def scenario():
            # connect + disconnect in one event loop (the app task belongs to it).
            communicator = WebsocketCommunicator(app, path, headers=[origin] if origin else [])
            connected, code = await communicator.connect()
            if connected:
                await communicator.disconnect()
            return connected, code

        return async_to_sync(scenario)()

    def tickets(self):
        """(socket path builder, valid ticket fetcher) per socket type."""
        return {
            "restaurant": (lambda t: f"/ws/restaurant/?ticket={t}", lambda: post_ticket("ws-ticket-restaurant", self.dashboard_token)[1]),
            "driver": (lambda t: f"/ws/driver/?ticket={t}", lambda: post_ticket("ws-ticket-driver", self.driver_token)[1]),
            "order": (lambda t: f"/ws/orders/{self.order.id}/?ticket={t}", lambda: post_ticket("ws-ticket-order", self.owner_token, self.order.id)[1]),
            "group": (lambda t: "/ws/groups/?ticket=" + t, lambda: post_ticket("ws-ticket-group", self.member_token, self.group.code)[1]),
        }

    def test_valid_ticket_accepted_reused_rejected(self):
        for kind, (path, fetch) in self.tickets().items():
            with self.subTest(kind=kind):
                ticket = fetch()
                self.assertTrue(ticket)
                self.assertEqual(self.connect(path(ticket)), (True, None))
                # Single use: the same ticket again is refused.
                self.assertEqual(self.connect(path(ticket)), (False, 4004))

    def test_no_ticket_or_garbage_rejected(self):
        for kind, (path, _) in self.tickets().items():
            for bad in ["", "not-a-ticket"]:
                with self.subTest(kind=kind, ticket=bad):
                    self.assertEqual(self.connect(path(bad)), (False, 4004))

    def test_expired_ticket_rejected(self):
        for kind, (path, fetch) in self.tickets().items():
            with self.subTest(kind=kind):
                ticket = fetch()
                with mock.patch("django.core.signing.time.time", return_value=time.time() + 61):
                    self.assertEqual(self.connect(path(ticket)), (False, 4004))

    def test_ticket_for_other_kind_or_resource_rejected(self):
        tickets = self.tickets()
        driver_ticket = tickets["driver"][1]()
        self.assertEqual(self.connect(tickets["restaurant"][0](driver_ticket)), (False, 4004))
        order_ticket = tickets["order"][1]()
        self.assertEqual(self.connect(f"/ws/orders/{self.other_order.id}/?ticket={order_ticket}"), (False, 4004))
        group_ticket = tickets["group"][1]()
        self.assertEqual(self.connect(f"/ws/orders/{self.order.id}/?ticket={group_ticket}"), (False, 4004))

    def test_other_principal_gets_no_ticket(self):
        # Order/group tickets are only issued to the owner or group members.
        self.assertEqual(post_ticket("ws-ticket-order", self.stranger_token, self.order.id), (404, None))
        self.assertEqual(post_ticket("ws-ticket-group", self.stranger_token, self.group.code), (404, None))
        self.assertEqual(post_ticket("ws-ticket-order", self.member_token, self.order.id)[0], 201)
        # Wrong token type → 401, not a ticket.
        self.assertEqual(post_ticket("ws-ticket-restaurant", self.driver_token)[0], 401)
        self.assertEqual(post_ticket("ws-ticket-driver", self.dashboard_token)[0], 401)
        self.assertEqual(post_ticket("ws-ticket-order", self.dashboard_token, self.order.id)[0], 401)

    def test_old_token_in_path_routes_are_gone(self):
        for path in [
            f"/ws/restaurant/{self.dashboard_token}/",
            f"/ws/driver/{self.driver_token}/",
            f"/ws/groups/{self.group.code}/{self.owner_token}/",
        ]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.connect(path)

    def test_order_socket_receives_status_for_member(self):
        ticket = post_ticket("ws-ticket-order", self.member_token, self.order.id)[1]

        async def scenario():
            communicator = WebsocketCommunicator(ROUTER, f"/ws/orders/{self.order.id}/?ticket={ticket}")
            connected, _ = await communicator.connect()
            self.assertTrue(connected)
            await database_sync_to_async(notify_status_changed)(self.order)
            message = await communicator.receive_json_from(timeout=2)
            self.assertEqual(message["id"], self.order.id)
            await communicator.disconnect()

        async_to_sync(scenario)()

    def test_ticket_minted_before_regeneration_rejected(self):
        ticket = post_ticket("ws-ticket-restaurant", self.dashboard_token)[1]
        self.restaurant.regenerate_dashboard_token()
        self.assertEqual(self.connect(f"/ws/restaurant/?ticket={ticket}"), (False, 4004))

    # ---- M6: origin validation -------------------------------------------
    def test_evil_or_missing_origin_rejected_by_asgi_app(self):
        from config.asgi import application

        for origin in [(b"origin", b"https://evil.example"), (b"origin", b"http://localhost:5999"), None]:
            ticket = post_ticket("ws-ticket-restaurant", self.dashboard_token)[1]
            with self.subTest(origin=origin):
                self.assertEqual(
                    self.connect(f"/ws/restaurant/?ticket={ticket}", app=application, origin=origin)[0], False,
                )

    def test_allowed_origins_accepted_by_asgi_app(self):
        from config.asgi import application

        for origin in [b"http://localhost:5174", b"capacitor://localhost", b"https://localhost", b"http://localhost"]:
            ticket = post_ticket("ws-ticket-restaurant", self.dashboard_token)[1]
            with self.subTest(origin=origin):
                self.assertEqual(
                    self.connect(f"/ws/restaurant/?ticket={ticket}", app=application, origin=(b"origin", origin)),
                    (True, None),
                )

    # ---- H4: revocation closes live sockets -------------------------------
    def _assert_socket_closed_by(self, path, action, expected_code=4401):
        async def scenario():
            communicator = WebsocketCommunicator(ROUTER, path)
            connected, _ = await communicator.connect()
            self.assertTrue(connected)
            await database_sync_to_async(action)()
            output = await communicator.receive_output(timeout=3)
            self.assertEqual(output["type"], "websocket.close")
            self.assertEqual(output["code"], expected_code)
            await communicator.wait()

        async_to_sync(scenario)()

    def test_driver_deactivation_closes_socket_and_token_401(self):
        ticket = post_ticket("ws-ticket-driver", self.driver_token)[1]

        def deactivate():
            driver = Driver.objects.get(pk=self.driver.pk)
            driver.is_active = False
            driver.save()

        self._assert_socket_closed_by(f"/ws/driver/?ticket={ticket}", deactivate)
        self.assertEqual(self.client.get(reverse("driver-whoami"), **auth(self.driver_token)).status_code, 401)

    def test_driver_regeneration_closes_socket_old_401_new_works(self):
        ticket = post_ticket("ws-ticket-driver", self.driver_token)[1]
        new_token = {}

        def regenerate():
            response = APIClient().post(reverse("dashboard-driver-regenerate-link", args=[self.driver.pk]), **auth(self.dashboard_token))
            self.assertEqual(response.status_code, 200)
            new_token["value"] = response.data["token"]
            self.assertTrue(response.data["login_url"].endswith(f"/login#t={response.data['token']}"))

        self._assert_socket_closed_by(f"/ws/driver/?ticket={ticket}", regenerate)
        self.assertEqual(self.client.get(reverse("driver-whoami"), **auth(self.driver_token)).status_code, 401)
        self.assertEqual(self.client.get(reverse("driver-whoami"), **auth(new_token["value"])).status_code, 200)
        self.assertEqual(post_ticket("ws-ticket-driver", new_token["value"])[0], 201)

    def test_driver_deletion_closes_socket(self):
        ticket = post_ticket("ws-ticket-driver", self.driver_token)[1]
        self._assert_socket_closed_by(f"/ws/driver/?ticket={ticket}", lambda: Driver.objects.get(pk=self.driver.pk).delete())

    def test_restaurant_regeneration_closes_socket_old_401_new_works(self):
        ticket = post_ticket("ws-ticket-restaurant", self.dashboard_token)[1]
        new_token = {}

        def regenerate():
            response = APIClient().post(reverse("dashboard-regenerate-link"), **auth(self.dashboard_token))
            self.assertEqual(response.status_code, 200)
            new_token["value"] = response.data["token"]

        self._assert_socket_closed_by(f"/ws/restaurant/?ticket={ticket}", regenerate)
        self.assertEqual(self.client.get(reverse("dashboard-whoami"), **auth(self.dashboard_token)).status_code, 401)
        self.assertEqual(self.client.get(reverse("dashboard-whoami"), **auth(new_token["value"])).status_code, 200)

    def test_socket_opened_with_new_token_survives_revocation_event(self):
        new = Restaurant.objects.get(pk=self.restaurant.pk).regenerate_dashboard_token()
        ticket = post_ticket("ws-ticket-restaurant", new)[1]

        async def scenario():
            communicator = WebsocketCommunicator(ROUTER, f"/ws/restaurant/?ticket={ticket}")
            connected, _ = await communicator.connect()
            self.assertTrue(connected)
            # A second (spurious) revocation broadcast: consumer re-checks and stays.
            from apps.realtime.revocation import _send

            await database_sync_to_async(_send)(f"restaurant_{self.restaurant.pk}")
            self.assertTrue(await communicator.receive_nothing(timeout=0.5))
            await communicator.disconnect()

        async_to_sync(scenario)()

    def test_periodic_recheck_closes_without_broadcast(self):
        # A deactivation that bypasses Driver.save() (queryset update — no
        # revocation event) is still caught by the periodic re-check.
        ticket = post_ticket("ws-ticket-driver", self.driver_token)[1]
        self._assert_socket_closed_by(
            f"/ws/driver/?ticket={ticket}", lambda: Driver.objects.filter(pk=self.driver.pk).update(is_active=False),
        )

    def test_student_logout_closes_order_and_group_sockets(self):
        order_ticket = post_ticket("ws-ticket-order", self.owner_token, self.order.id)[1]
        self._assert_socket_closed_by(
            f"/ws/orders/{self.order.id}/?ticket={order_ticket}",
            lambda: StudentSession.objects.filter(student=self.owner).delete(),
        )

    def test_member_removed_closes_order_socket_4004(self):
        ticket = post_ticket("ws-ticket-order", self.member_token, self.order.id)[1]
        self._assert_socket_closed_by(
            f"/ws/orders/{self.order.id}/?ticket={ticket}",
            lambda: self.group.members.filter(student=self.member).delete(),
            expected_code=4004,
        )


# ------------------------------------------------- H4: hashing / links -----
@override_settings(CACHES=LOCMEM_CACHES, CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class TokenStorageAndLinkTests(TestCase):
    def setUp(self):
        self.restaurant = make_restaurant()
        self.token = self.restaurant.dashboard_token

    def test_only_hash_is_stored(self):
        stored = Restaurant.objects.get(pk=self.restaurant.pk)
        self.assertIsNone(stored.dashboard_token)
        self.assertEqual(stored.dashboard_token_hash, hashlib.sha256(self.token.encode()).hexdigest())
        driver = Driver.objects.create(restaurant=self.restaurant, name="Dana")
        self.assertEqual(Driver.objects.get(pk=driver.pk).token_hash, hashlib.sha256(driver.token.encode()).hexdigest())
        field_names = {f.name for f in Restaurant._meta.get_fields()} | {f.name for f in Driver._meta.get_fields()}
        self.assertNotIn("dashboard_token", field_names)
        self.assertNotIn("token", field_names)

    def test_token_spellings_normalised(self):
        for spelling in (self.token.upper(), self.token.replace("-", ""), f"{{{self.token}}}"):
            with self.subTest(spelling=spelling):
                self.assertEqual(self.client.get(reverse("dashboard-whoami"), **auth(spelling)).status_code, 200)

    def test_invalid_tokens_are_401_with_challenge(self):
        for token in ["nope", "00000000-0000-0000-0000-000000000000", "0000000000000000000000000000-0000000"]:
            for name in ("dashboard-whoami", "driver-whoami"):
                with self.subTest(token=token, name=name):
                    response = self.client.get(reverse(name), **auth(token))
                    self.assertEqual(response.status_code, 401)
                    self.assertEqual(response["WWW-Authenticate"], "Bearer")
        response = self.client.get(reverse("student-profile"), **auth("nope"))
        self.assertEqual(response.status_code, 401)

    def test_roster_never_shows_tokens_create_shows_link_once(self):
        created = APIClient().post(reverse("dashboard-drivers"), {"name": "Dana"}, format="json", **auth(self.token))
        self.assertEqual(created.status_code, 201)
        self.assertTrue(created.data["login_url"].startswith("http://localhost:5175/login#t="))
        raw = created.data["token"]
        self.assertEqual(self.client.get(reverse("driver-whoami"), **auth(raw)).status_code, 200)
        roster = self.client.get(reverse("dashboard-drivers"), **auth(self.token)).json()
        self.assertEqual(roster[0].keys(), {"id", "name", "is_active"})
        self.assertNotIn(raw, str(roster))

    def test_regenerate_endpoints_scoped(self):
        other = make_restaurant("Other Place")
        driver = Driver.objects.create(restaurant=other, name="Not yours")
        response = self.client.post(reverse("dashboard-driver-regenerate-link", args=[driver.pk]), **auth(self.token))
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.client.post(reverse("dashboard-regenerate-link")).status_code, 401)

    def test_restaurant_regenerate_returns_fragment_link(self):
        response = self.client.post(reverse("dashboard-regenerate-link"), **auth(self.token))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["login_url"], f"http://localhost:5174/login#t={response.data['token']}")
        self.assertEqual(self.client.get(reverse("dashboard-whoami"), **auth(self.token)).status_code, 401)


class LegacyTokenMigrationTests(TransactionTestCase):
    """Existing links (raw UUIDs from before hashing) keep working after
    restaurants/0015 hashes them in place."""

    def test_existing_tokens_still_authenticate_after_migration(self):
        executor = MigrationExecutor(connection)
        executor.migrate([("restaurants", "0014_restaurant_stripe_account_id_and_more")])
        old_apps = executor.loader.project_state([("restaurants", "0014_restaurant_stripe_account_id_and_more")]).apps
        OldRestaurant = old_apps.get_model("restaurants", "Restaurant")
        OldDriver = old_apps.get_model("restaurants", "Driver")
        restaurant = OldRestaurant.objects.create(name="Legacy Kebab", slug="legacy-kebab")
        driver = OldDriver.objects.create(restaurant=restaurant, name="Legacy Dan")
        dashboard_token, driver_token = str(restaurant.dashboard_token), str(driver.token)

        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())

        self.assertEqual(Restaurant.objects.get(pk=restaurant.pk).dashboard_token_hash, hash_token(dashboard_token))
        client = APIClient()
        self.assertEqual(client.get(reverse("dashboard-whoami"), **auth(dashboard_token)).status_code, 200)
        self.assertEqual(client.get(reverse("driver-whoami"), **auth(driver_token)).status_code, 200)


# ---------------------------------------------------- M5: log filter -------
class RedactTokensFilterTests(SimpleTestCase):
    def record(self, msg, args):
        return logging.LogRecord("django.server", logging.INFO, __file__, 1, msg, args, None)

    def test_tuple_args_redacted(self):
        token = str(uuid.uuid4())
        record = self.record('"%s" %s %s', (f"GET /login/{token} HTTP/1.1", 200, 512))
        RedactTokensFilter().filter(record)
        message = record.getMessage()
        self.assertNotIn(token, message)
        self.assertIn("<redacted>", message)
        self.assertIn("200 512", message)

    def test_dict_args_and_msg_redacted(self):
        token = str(uuid.uuid4())
        record = self.record("WebSocket CONNECT %(path)s", ({"path": "/ws/orders/1/?ticket=abc.def:ghi"},))
        RedactTokensFilter().filter(record)
        self.assertNotIn("abc.def", record.getMessage())
        record = self.record(f"raw {token} /api/groups/AbCdEfGh1234/join/", ())
        RedactTokensFilter().filter(record)
        self.assertNotIn(token, record.getMessage())
        self.assertNotIn("AbCdEfGh1234", record.getMessage())

    def test_ticket_in_tuple_args_redacted(self):
        record = self.record("%s", ("/ws/restaurant/?ticket=eyJrIjoi:1abc:sig",))
        RedactTokensFilter().filter(record)
        self.assertEqual(record.getMessage(), "/ws/restaurant/?ticket=<redacted>")
