"""L7 pagination of the two history lists; M8 privacy: phone masking /
search window on the dashboard history, driver position cleared after the
round, purge_old_personal_data."""

from datetime import timedelta
from decimal import Decimal
from io import StringIO

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.privacy import mask_phone
from apps.groups.models import GroupCartItem, GroupMember, GroupOrder
from apps.orders import services
from apps.orders.models import Order, OrderActor, OrderItem, OrderStatus, OrderStatusEvent
from apps.orders.tests.helpers import LOCMEM_CACHES, make_drop_point, make_menu_item, make_restaurant, make_student
from apps.restaurants.models import Driver
from apps.students.models import StudentSession

IN_MEMORY_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}


def make_order(restaurant, student, *, status=OrderStatus.DELIVERED, days_ago=0, drop_point=None, driver=None, **fields):
    order = Order.objects.create(
        restaurant=restaurant, student=student, drop_point=drop_point, payment_method="cash",
        status=status, driver=driver, service_fee_amount=Decimal("0.75"), **fields,
    )
    OrderItem.objects.create(order=order, name="Doner", price=Decimal("7.50"), quantity=1, notes="no onions, for Sam in C3 112")
    Order.objects.filter(pk=order.pk).update(placed_at=timezone.now() - timedelta(days=days_ago))
    order.refresh_from_db()
    return order


@override_settings(CACHES=LOCMEM_CACHES, CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class HistoryPaginationTests(TestCase):
    def setUp(self):
        cache.clear()
        self.restaurant = make_restaurant()
        self.drop_point = make_drop_point()
        self.student, self.token = make_student()
        for i in range(25):
            make_order(self.restaurant, self.student, drop_point=self.drop_point, days_ago=i)

    def test_student_history_is_paginated(self):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.token}")
        first = client.get("/api/orders/mine/")
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.data["count"], 25)
        self.assertEqual(len(first.data["results"]), 20)
        self.assertIsNotNone(first.data["next"])
        second = client.get("/api/orders/mine/?page=2")
        self.assertEqual(len(second.data["results"]), 5)
        self.assertIsNone(second.data["next"])
        ids = [o["id"] for o in first.data["results"] + second.data["results"]]
        self.assertEqual(len(set(ids)), 25)  # no overlap, nothing lost
        placed = [o["placed_at"] for o in first.data["results"]]
        self.assertEqual(placed, sorted(placed, reverse=True))  # most recent first
        # page_size is capped.
        self.assertEqual(len(client.get("/api/orders/mine/?page_size=1000").data["results"]), 25)
        self.assertEqual(client.get("/api/orders/mine/?page=99").status_code, 404)

    def test_dashboard_history_is_paginated_and_q_capped(self):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.restaurant.dashboard_token}")
        first = client.get("/api/dashboard/orders/")
        self.assertEqual(first.data["count"], 25)
        self.assertEqual(len(first.data["results"]), 20)
        self.assertEqual(len(client.get("/api/dashboard/orders/?page=2").data["results"]), 5)
        self.assertEqual(client.get("/api/dashboard/orders/?q=" + "a" * 101).status_code, 400)
        self.assertEqual(client.get("/api/dashboard/orders/?q=" + "a" * 100).status_code, 200)


@override_settings(CACHES=LOCMEM_CACHES, CHANNEL_LAYERS=IN_MEMORY_LAYERS, DASHBOARD_PHONE_VISIBLE_DAYS=7)
class PhoneMaskingTests(TestCase):
    def setUp(self):
        cache.clear()
        self.restaurant = make_restaurant()
        self.drop_point = make_drop_point()
        self.student, _ = make_student(name="Alex")
        self.recent = make_order(self.restaurant, self.student, drop_point=self.drop_point, days_ago=2)
        self.old = make_order(self.restaurant, self.student, drop_point=self.drop_point, days_ago=30)
        self.active = make_order(self.restaurant, self.student, drop_point=self.drop_point, days_ago=30, status=OrderStatus.CONFIRMED)
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.restaurant.dashboard_token}")

    def by_id(self, response):
        return {o["id"]: o for o in response.data["results"]}

    def test_old_orders_masked_recent_full(self):
        rows = self.by_id(self.client.get("/api/dashboard/orders/"))
        phone = self.student.phone_number
        self.assertEqual(rows[self.recent.id]["student_phone_number"], phone)
        self.assertFalse(rows[self.recent.id]["student_phone_masked"])
        masked = rows[self.old.id]["student_phone_number"]
        self.assertTrue(rows[self.old.id]["student_phone_masked"])
        self.assertNotEqual(masked, phone)
        self.assertEqual(masked, mask_phone(phone))
        self.assertTrue(masked.startswith(phone[:3]) and masked.endswith(phone[-2:]))
        self.assertNotIn(phone[3:-2], masked)
        self.assertEqual(rows[self.old.id]["student_name"], "Alex")  # name kept

    def test_active_orders_keep_full_phone(self):
        queue = self.client.get("/api/dashboard/queue/").data
        self.assertEqual([o["student_phone_number"] for o in queue], [self.student.phone_number])

    def test_phone_search_limited_to_window(self):
        fragment = self.student.phone_number[-6:]
        found = self.by_id(self.client.get(f"/api/dashboard/orders/?q={fragment}"))
        self.assertEqual(set(found), {self.recent.id})
        # Name search still finds everything.
        self.assertEqual(set(self.by_id(self.client.get("/api/dashboard/orders/?q=Alex"))), {self.recent.id, self.old.id})

    def test_mask_phone_edge_cases(self):
        self.assertEqual(mask_phone(""), "")
        self.assertIsNone(mask_phone(None))
        self.assertEqual(mask_phone("+4915123456789"), "+49" + "•" * 9 + "89")


@override_settings(CACHES=LOCMEM_CACHES, CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class DriverPositionClearedTests(TestCase):
    def setUp(self):
        self.restaurant = make_restaurant()
        self.drop_point = make_drop_point()
        self.student, _ = make_student()
        self.driver = Driver.objects.create(restaurant=self.restaurant, name="Dana")
        self.o1 = make_order(self.restaurant, self.student, drop_point=self.drop_point, status=OrderStatus.OUT_FOR_DELIVERY, driver=self.driver)
        self.o2 = make_order(self.restaurant, self.student, drop_point=self.drop_point, status=OrderStatus.OUT_FOR_DELIVERY, driver=self.driver)
        self.assertTrue(services.update_driver_location(driver=self.driver, lat=Decimal("53.167"), lng=Decimal("8.653")))

    def position(self):
        self.driver.refresh_from_db()
        return self.driver.last_lat, self.driver.last_lng, self.driver.last_location_at

    def test_cleared_only_after_last_active_delivery(self):
        services.transition_order_status(order_id=self.o1.id, to_status=OrderStatus.DELIVERED, actor=OrderActor.DRIVER)
        self.assertIsNotNone(self.position()[0])  # still delivering o2
        services.transition_order_status(order_id=self.o2.id, to_status=OrderStatus.DELIVERED, actor=OrderActor.DRIVER)
        self.assertEqual(self.position(), (None, None, None))

    def test_cleared_when_last_active_order_unassigned(self):
        services.transition_order_status(order_id=self.o1.id, to_status=OrderStatus.DELIVERED, actor=OrderActor.DRIVER)
        services.unassign_order_from_driver(order_id=self.o2.id, restaurant=self.restaurant)
        self.assertEqual(self.position(), (None, None, None))

    def test_driver_endpoint_delivered_clears(self):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.driver.token}")
        for order in (self.o1, self.o2):
            self.assertEqual(client.post(f"/api/driver/orders/{order.id}/delivered/").status_code, 200)
        self.assertEqual(self.position(), (None, None, None))


@override_settings(CACHES=LOCMEM_CACHES, PERSONAL_DATA_RETENTION_MONTHS=6, STUDENT_SESSION_MAX_AGE_DAYS=0)
class PurgeCommandTests(TestCase):
    def setUp(self):
        self.restaurant = make_restaurant()
        self.student, self.token = make_student()
        custom = dict(custom_lat=Decimal("53.170000"), custom_lng=Decimal("8.650000"), custom_address="Campus Ring 1, Bremen")
        self.old = make_order(self.restaurant, self.student, status=OrderStatus.REFUSED, days_ago=200, decline_message="Sorry Alex, out of bread", **custom)
        OrderStatusEvent.objects.create(order=self.old, from_status="placed", to_status="refused", actor="restaurant", reason="Sorry Alex")
        self.recent = make_order(self.restaurant, self.student, status=OrderStatus.REFUSED, days_ago=10, decline_message="Out of bread", **custom)
        OrderStatusEvent.objects.create(order=self.recent, from_status="placed", to_status="refused", actor="restaurant", reason="Out of bread")

        item = make_menu_item(self.restaurant)
        self.old_group = GroupOrder.objects.create(host=self.student, restaurant=self.restaurant, **custom)
        GroupOrder.objects.filter(pk=self.old_group.pk).update(created_at=timezone.now() - timedelta(days=200))
        member = GroupMember.objects.create(group=self.old_group, student=self.student, position=1)
        GroupCartItem.objects.create(group=self.old_group, member=member, menu_item=item, notes="extra spicy for room 12")

        self.active_session = self.student.sessions.get()
        # Old but still in use (sliding expiry in the future): kept unless the
        # optional absolute cap is configured.
        StudentSession.objects.filter(pk=self.active_session.pk).update(created_at=timezone.now() - timedelta(days=120))
        self.expired_session = StudentSession.objects.create(student=self.student)
        StudentSession.objects.filter(pk=self.expired_session.pk).update(expires_at=timezone.now() - timedelta(minutes=1))

    def run_purge(self, *args):
        out = StringIO()
        call_command("purge_old_personal_data", *args, stdout=out)
        return out.getvalue()

    def test_dry_run_changes_nothing(self):
        output = self.run_purge("--dry-run")
        self.assertIn("would wipe 1 order custom locations", output)
        self.old.refresh_from_db()
        self.assertEqual(self.old.custom_address, "Campus Ring 1, Bremen")
        self.assertTrue(StudentSession.objects.filter(pk=self.expired_session.pk).exists())

    def test_purges_old_keeps_recent(self):
        self.run_purge()
        self.old.refresh_from_db()
        self.assertEqual((self.old.custom_address, self.old.custom_lat, self.old.custom_lng), ("", None, None))
        self.assertEqual(self.old.decline_message, "")
        self.assertIsNone(self.old.items.get().notes)
        self.assertEqual(self.old.status_events.get().reason, "")
        # Accounting data stays.
        self.assertEqual(self.old.items.get().price, Decimal("7.50"))
        self.assertEqual(self.old.status, OrderStatus.REFUSED)

        self.recent.refresh_from_db()
        self.assertEqual(self.recent.custom_address, "Campus Ring 1, Bremen")
        self.assertEqual(self.recent.decline_message, "Out of bread")
        self.assertEqual(self.recent.items.get().notes, "no onions, for Sam in C3 112")
        self.assertEqual(self.recent.status_events.get().reason, "Out of bread")

        self.old_group.refresh_from_db()
        self.assertEqual(self.old_group.custom_address, "")
        self.assertEqual(self.old_group.cart_items.get().notes, "")

        self.assertFalse(StudentSession.objects.filter(pk=self.expired_session.pk).exists())
        self.assertTrue(StudentSession.objects.filter(pk=self.active_session.pk).exists())

    def test_optional_absolute_session_cap(self):
        with self.settings(STUDENT_SESSION_MAX_AGE_DAYS=90):
            self.run_purge()
        self.assertFalse(StudentSession.objects.exists())

    def test_idempotent(self):
        self.run_purge()
        output = self.run_purge()
        self.assertIn("wiped 0 order custom locations", output)
        self.assertIn("deleted 0 expired student session", output)
