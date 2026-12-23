"""Tests for the restaurant end-of-day report (reports.build_daily_report +
GET /api/dashboard/report/daily/).

Orders are driven through the real services (place_order,
transition_order_status, assign_order_to_driver, batch_dispatch) exactly
as the live app does, then their denormalized timestamps are pinned to
known Berlin wall-clock times so day boundaries and service times are
deterministic. Every expected number below is hand-computed in the
comments next to it — deliberately not re-derived with the same code
under test.

Fixture day D = Wed 2026-07-15 (CEST, UTC+2). Menu: Doner €7.50, Fries
€3.00, "Buddy Menu" bundle €12.00 (1 Doner + 1 Fries).

| #  | placed (Berlin) | status      | pay  | driver   | lines                 | gross | disc | net   |
|----|-----------------|-------------|------|----------|-----------------------|-------|------|-------|
| O1 | D 12:00         | delivered   | cash | Alice    | 2× Doner              | 15.00 | 0    | 15.00 |
| O2 | D 13:00         | delivered   | card | Alice    | 1× Buddy + 1× Fries   | 15.00 | 1.50 | 13.50 |  (10% deal)
| O3 | D 18:00         | delivered   | cash | Bob      | 3× Fries              |  9.00 | 2.00 |  7.00 |  (€2 flat deal)
| O4 | D 23:30         | delivered   | cash | (Carl, deleted → no driver) | 2× Buddy | 24.00 | 0 | 24.00 |
| O5 | D 14:00         | refused     | cash | —        | 1× Doner              |  (excluded from money)
| O6 | D 15:00         | cancelled   | card | —        | 1× Fries              |  (excluded)
| O7 | D 16:00         | expired     | cash | —        | 1× Doner              |  (excluded)
| O8 | D 20:00         | confirmed   | cash | —        | 1× Doner              |  (in progress, excluded from money)
| O9 | D+1 00:30       | delivered   | cash | Alice    | 1× Doner              |  7.50 → belongs to D+1, NOT D
| X1 | D 12:00         | delivered   | cash | (other restaurant) 10× €50 item → must never appear

Note O9: 00:30 Berlin on D+1 is 22:30 UTC on D — a report that grouped
by UTC date would wrongly include it in D. O4 at 23:30 Berlin (21:30 UTC)
is the mirror case that must stay in D.
"""

from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.orders import services
from apps.orders.models import Order, OrderActor, OrderStatus, PaymentMethod
from apps.orders.reports import build_daily_report, day_bounds
from apps.restaurants.models import Bundle, BundleItem, Deal, DiscountType, Driver, MenuItem, Restaurant
from apps.students.models import Student

BERLIN = ZoneInfo("Europe/Berlin")
D = date(2026, 7, 15)


def berlin(day: date, hh: int, mm: int, ss: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hh, mm, ss, tzinfo=BERLIN)


# Assignment changes are broadcast synchronously (not on_commit) — keep
# them off the real Redis channel layer during tests.
TEST_CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}


@override_settings(CHANNEL_LAYERS=TEST_CHANNEL_LAYERS)
class DailyReportTestBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.restaurant = Restaurant.objects.create(name="Report Test Kebab")
        cls.other_restaurant = Restaurant.objects.create(name="Someone Else's Pizza")
        cls.student = Student.objects.create(phone_number="+4915100000001", name="Alex")

        cls.doner = MenuItem.objects.create(restaurant=cls.restaurant, name="Doner", price=Decimal("7.50"))
        cls.fries = MenuItem.objects.create(restaurant=cls.restaurant, name="Fries", price=Decimal("3.00"))
        cls.buddy = Bundle.objects.create(restaurant=cls.restaurant, name="Buddy Menu", price=Decimal("12.00"))
        BundleItem.objects.create(bundle=cls.buddy, menu_item=cls.doner, quantity=1)
        BundleItem.objects.create(bundle=cls.buddy, menu_item=cls.fries, quantity=1)
        cls.pricey = MenuItem.objects.create(restaurant=cls.other_restaurant, name="Gold Pizza", price=Decimal("50.00"))

        cls.alice = Driver.objects.create(restaurant=cls.restaurant, name="Alice")
        cls.bob = Driver.objects.create(restaurant=cls.restaurant, name="Bob")
        carl = Driver.objects.create(restaurant=cls.restaurant, name="Carl")
        cls.other_driver = Driver.objects.create(restaurant=cls.other_restaurant, name="Alice")  # same name, other restaurant

        # O1 — cash, Alice, 2× Doner = 15.00
        cls.o1 = cls._order(
            [(cls.doner, 2)], PaymentMethod.CASH, cls.alice, OrderStatus.DELIVERED,
            placed=berlin(D, 12, 0), confirmed=berlin(D, 12, 2), delivered=berlin(D, 12, 30),
        )

        # O2 — card, Alice, Buddy 12.00 + Fries 3.00 = 15.00, 10% deal → 1.50 off
        deal = Deal.objects.create(
            restaurant=cls.restaurant, title="Happy Hour", discount_type=DiscountType.PERCENTAGE, discount_value=Decimal("10"),
            starts_at=timezone.now() - timedelta(hours=1), ends_at=timezone.now() + timedelta(hours=1),
        )
        cls.o2 = cls._order(
            [(cls.buddy, 1), (cls.fries, 1)], PaymentMethod.CARD, cls.alice, OrderStatus.DELIVERED,
            placed=berlin(D, 13, 0), confirmed=berlin(D, 13, 5), delivered=berlin(D, 13, 25),
        )
        deal.delete()  # snapshot (deal_title/discount_amount) must survive this

        # O3 — cash, Bob, 3× Fries = 9.00, flat €2 deal → net 7.00
        deal = Deal.objects.create(
            restaurant=cls.restaurant, title="Two off", discount_type=DiscountType.FLAT, discount_value=Decimal("2.00"),
            starts_at=timezone.now() - timedelta(hours=1), ends_at=timezone.now() + timedelta(hours=1),
        )
        cls.o3 = cls._order(
            [(cls.fries, 3)], PaymentMethod.CASH, cls.bob, OrderStatus.DELIVERED,
            placed=berlin(D, 18, 0), confirmed=berlin(D, 18, 1), delivered=berlin(D, 18, 41),
        )
        deal.delete()

        # O4 — cash, Carl (then removed from the roster → SET_NULL → "No
        # driver"), 2× Buddy = 24.00, placed 23:30 Berlin (day-boundary case)
        cls.o4 = cls._order(
            [(cls.buddy, 2)], PaymentMethod.CASH, carl, OrderStatus.DELIVERED,
            placed=berlin(D, 23, 30), confirmed=berlin(D, 23, 31), delivered=berlin(D, 23, 50),
        )
        carl.delete()

        cls.o5 = cls._order([(cls.doner, 1)], PaymentMethod.CASH, None, OrderStatus.REFUSED, placed=berlin(D, 14, 0))
        cls.o6 = cls._order([(cls.fries, 1)], PaymentMethod.CARD, None, OrderStatus.CANCELLED, placed=berlin(D, 15, 0))
        cls.o7 = cls._order([(cls.doner, 1)], PaymentMethod.CASH, None, OrderStatus.EXPIRED, placed=berlin(D, 16, 0))
        cls.o8 = cls._order(
            [(cls.doner, 1)], PaymentMethod.CASH, None, OrderStatus.CONFIRMED,
            placed=berlin(D, 20, 0), confirmed=berlin(D, 20, 10),
        )

        # O9 — 00:30 Berlin on D+1 (= 22:30 UTC on D)
        cls.o9 = cls._order(
            [(cls.doner, 1)], PaymentMethod.CASH, cls.alice, OrderStatus.DELIVERED,
            placed=berlin(D + timedelta(days=1), 0, 30),
            confirmed=berlin(D + timedelta(days=1), 0, 31),
            delivered=berlin(D + timedelta(days=1), 0, 51),
        )

        # X1 — other restaurant, same day, must never leak
        cls.x1 = cls._order(
            [(cls.pricey, 10)], PaymentMethod.CASH, cls.other_driver, OrderStatus.DELIVERED,
            placed=berlin(D, 12, 0), confirmed=berlin(D, 12, 1), delivered=berlin(D, 12, 20),
            restaurant=cls.other_restaurant,
        )

        # A menu price edited after the fact must not change any past order.
        MenuItem.objects.filter(pk=cls.doner.pk).update(price=Decimal("99.00"))
        Bundle.objects.filter(pk=cls.buddy.pk).update(price=Decimal("99.00"))

    @classmethod
    def _order(cls, lines, method, driver, final_status, *, placed, confirmed=None, delivered=None, restaurant=None):
        restaurant = restaurant or cls.restaurant
        order = services.place_order(
            student=cls.student, restaurant_id=restaurant.id, drop_point_id=None,
            custom_lat=None, custom_lng=None, custom_address="Test address",
            payment_method=method, items=[(sellable, qty, None) for sellable, qty in lines],
            stripe_payment_reference=None, service_fee_amount=Decimal("0.75"),
        )
        if final_status in (OrderStatus.REFUSED, OrderStatus.CANCELLED, OrderStatus.EXPIRED):
            actor = {OrderStatus.REFUSED: OrderActor.RESTAURANT, OrderStatus.CANCELLED: OrderActor.STUDENT}.get(final_status, OrderActor.SYSTEM)
            services.transition_order_status(order_id=order.id, to_status=final_status, actor=actor)
        if final_status in (OrderStatus.CONFIRMED, OrderStatus.DELIVERED):
            services.transition_order_status(order_id=order.id, to_status=OrderStatus.CONFIRMED, actor=OrderActor.RESTAURANT)
        if final_status == OrderStatus.DELIVERED:
            services.assign_order_to_driver(order_id=order.id, driver_id=driver.id, restaurant=restaurant)
            services.batch_dispatch(driver_id=driver.id, restaurant=restaurant)
            services.transition_order_status(order_id=order.id, to_status=OrderStatus.DELIVERED, actor=OrderActor.DRIVER)

        # Pin the timestamps to known wall-clock times (placed_at is
        # auto_now_add, so only a queryset update can set it).
        stamps = {"placed_at": placed}
        if confirmed:
            stamps["confirmed_at"] = confirmed
        if delivered:
            stamps["out_for_delivery_at"] = confirmed + timedelta(minutes=1)
            stamps["delivered_at"] = delivered
        Order.objects.filter(pk=order.pk).update(**stamps)
        return Order.objects.get(pk=order.pk)


class BuildDailyReportTests(DailyReportTestBase):
    def setUp(self):
        self.report = build_daily_report(self.restaurant, D)

    def test_fixture_sanity_discounts_were_snapshotted(self):
        self.assertEqual(str(self.o2.discount_amount), "1.50")
        self.assertEqual(self.o2.deal_title, "Happy Hour")
        self.o2.refresh_from_db()
        self.assertIsNone(self.o2.deal_id)  # deal deleted (SET_NULL), snapshot kept
        self.assertEqual(str(self.o3.discount_amount), "2.00")
        self.o4.refresh_from_db()
        self.assertIsNone(self.o4.driver_id)  # Carl deleted → SET_NULL

    def test_order_counts(self):
        self.assertEqual(
            self.report["orders"],
            # O1-O4 delivered; O5/O6/O7 one each; O8 still confirmed. O9
            # (next day) and X1 (other restaurant) excluded → 8 total.
            {"delivered": 4, "refused": 1, "cancelled": 1, "expired": 1, "in_progress": 1, "total": 8},
        )

    def test_money_totals(self):
        # gross 15 + 15 + 9 + 24 = 63.00; discounts 1.50 + 2.00 = 3.50;
        # net 63.00 − 3.50 = 59.50. Snapshot prices, not the €99 live ones.
        self.assertEqual(self.report["money"], {"gross": "63.00", "discounts": "3.50", "net": "59.50"})

    def test_payment_method_breakdown(self):
        by_method = {m["method"]: m for m in self.report["payment_methods"]}
        # Every known method listed, in the model's own order.
        self.assertEqual([m["method"] for m in self.report["payment_methods"]], list(PaymentMethod.values))
        # cash: O1 15.00 + O3 9.00 (−2.00) + O4 24.00 → 3 orders, 48.00 / 2.00 / 46.00
        self.assertEqual(
            {k: by_method["cash"][k] for k in ("orders", "gross", "discounts", "net")},
            {"orders": 3, "gross": "48.00", "discounts": "2.00", "net": "46.00"},
        )
        # card: O2 15.00 (−1.50) → 1 order, 15.00 / 1.50 / 13.50
        self.assertEqual(
            {k: by_method["card"][k] for k in ("orders", "gross", "discounts", "net")},
            {"orders": 1, "gross": "15.00", "discounts": "1.50", "net": "13.50"},
        )
        self.assertTrue(by_method["cash"]["collected_on_delivery"])
        self.assertTrue(by_method["card"]["collected_on_delivery"])

    def test_per_driver_reconciliation(self):
        drivers = self.report["drivers"]
        # Alphabetical, "No driver" last.
        self.assertEqual([d["name"] for d in drivers], ["Alice", "Bob", None])

        alice, bob, none = drivers
        # Alice: O1 cash 15.00 + O2 card 13.50 (O9 is next day)
        self.assertEqual(alice["deliveries"], 2)
        self.assertEqual(alice["cash_to_collect"], "15.00")
        self.assertEqual(alice["net"], "28.50")
        self.assertEqual({m["method"]: m["net"] for m in alice["by_method"]}, {"cash": "15.00", "card": "13.50", "online": "0.00"})
        # Bob: O3 cash net 7.00 (after the €2 deal), no card
        self.assertEqual((bob["deliveries"], bob["cash_to_collect"], bob["net"]), (1, "7.00", "7.00"))
        self.assertEqual({m["method"]: m["net"] for m in bob["by_method"]}, {"cash": "7.00", "card": "0.00", "online": "0.00"})
        # No driver: O4 cash 24.00
        self.assertIsNone(none["driver_id"])
        self.assertEqual((none["deliveries"], none["cash_to_collect"], none["net"]), (1, "24.00", "24.00"))

    def test_per_driver_sums_reconcile_with_totals(self):
        total_cash = sum(float(d["cash_to_collect"]) for d in self.report["drivers"])
        cash = next(m for m in self.report["payment_methods"] if m["method"] == "cash")
        self.assertAlmostEqual(total_cash, float(cash["net"]))
        self.assertAlmostEqual(sum(float(d["net"]) for d in self.report["drivers"]), float(self.report["money"]["net"]))

    def test_service_times(self):
        # placed→confirmed: O1 120s, O2 300s, O3 60s, O4 60s, O8 600s
        #   → 5 orders, avg 1140/5 = 228s, max 600s
        self.assertEqual(
            self.report["service"]["placed_to_confirmed"], {"orders": 5, "avg_seconds": 228, "max_seconds": 600}
        )
        # confirmed→delivered: O1 1680s, O2 1200s, O3 2400s, O4 1140s
        #   → 4 orders, avg 6420/4 = 1605s, max 2400s
        self.assertEqual(
            self.report["service"]["confirmed_to_delivered"], {"orders": 4, "avg_seconds": 1605, "max_seconds": 2400}
        )

    def test_next_day_gets_only_the_0030_order(self):
        report = build_daily_report(self.restaurant, D + timedelta(days=1))
        self.assertEqual(report["orders"]["total"], 1)
        self.assertEqual(report["money"], {"gross": "7.50", "discounts": "0.00", "net": "7.50"})
        self.assertEqual([(d["name"], d["cash_to_collect"]) for d in report["drivers"]], [("Alice", "7.50")])

    def test_previous_day_is_empty(self):
        report = build_daily_report(self.restaurant, D - timedelta(days=1))
        self.assertEqual(report["orders"]["total"], 0)
        self.assertEqual(report["money"], {"gross": "0.00", "discounts": "0.00", "net": "0.00"})
        self.assertEqual(report["drivers"], [])
        self.assertEqual(report["service"]["placed_to_confirmed"], {"orders": 0, "avg_seconds": None, "max_seconds": None})
        # Methods still listed (with zeros) so the table shape is stable.
        self.assertEqual([m["net"] for m in report["payment_methods"]], ["0.00"] * len(PaymentMethod.values))

    def test_other_restaurant_report_contains_only_its_own_order(self):
        report = build_daily_report(self.other_restaurant, D)
        # X1: 10 × 50.00 = 500.00 cash, driver "Alice" (theirs, not ours)
        self.assertEqual(report["orders"]["total"], 1)
        self.assertEqual(report["money"]["net"], "500.00")
        self.assertEqual([(d["driver_id"], d["cash_to_collect"]) for d in report["drivers"]], [(self.other_driver.id, "500.00")])


class DayBoundsTests(TestCase):
    def test_summer_day_is_utc_plus_two(self):
        start, end = day_bounds(D)
        self.assertEqual(start.astimezone(ZoneInfo("UTC")), datetime(2026, 7, 14, 22, 0, tzinfo=ZoneInfo("UTC")))
        self.assertEqual(end - start, timedelta(hours=24))

    def test_dst_change_days_are_23_and_25_hours(self):
        # 2026: CEST starts Sun 29 March, ends Sun 25 October.
        start, end = day_bounds(date(2026, 3, 29))
        self.assertEqual(end.astimezone(ZoneInfo("UTC")) - start.astimezone(ZoneInfo("UTC")), timedelta(hours=23))
        start, end = day_bounds(date(2026, 10, 25))
        self.assertEqual(end.astimezone(ZoneInfo("UTC")) - start.astimezone(ZoneInfo("UTC")), timedelta(hours=25))


class DailyReportEndpointTests(DailyReportTestBase):
    URL = "/api/dashboard/report/daily/"

    def client_for(self, restaurant):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {restaurant.dashboard_token}")
        return client

    def test_requires_dashboard_token(self):
        response = APIClient().get(self.URL, {"date": D.isoformat()})
        self.assertIn(response.status_code, (401, 403))

    def test_rejects_invalid_token(self):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION="Bearer not-a-uuid")
        self.assertIn(client.get(self.URL).status_code, (401, 403))

    def test_rejects_driver_token(self):
        # A driver token is a valid token, just not a *restaurant's* one.
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.alice.token}")
        self.assertIn(client.get(self.URL).status_code, (401, 403))

    def test_returns_report_for_own_restaurant(self):
        response = self.client_for(self.restaurant).get(self.URL, {"date": D.isoformat()})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["date"], "2026-07-15")
        self.assertEqual(response.data["money"]["net"], "59.50")
        self.assertFalse(response.data["is_today"])

    def test_cross_restaurant_access_impossible(self):
        # The only scoping input is the token; a stray restaurant param is
        # simply not read, so the other restaurant only ever sees X1.
        response = self.client_for(self.other_restaurant).get(
            self.URL, {"date": D.isoformat(), "restaurant": self.restaurant.id, "restaurant_id": self.restaurant.id}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["orders"]["total"], 1)
        self.assertEqual(response.data["money"]["net"], "500.00")
        driver_ids = {d["driver_id"] for d in response.data["drivers"]}
        self.assertNotIn(self.alice.id, driver_ids)
        self.assertNotIn(self.bob.id, driver_ids)

    def test_defaults_to_today(self):
        response = self.client_for(self.restaurant).get(self.URL)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["date"], datetime.now(BERLIN).date().isoformat())
        self.assertTrue(response.data["is_today"])

    def test_bad_dates_are_400(self):
        client = self.client_for(self.restaurant)
        for bad in ["abc", "2026-13-01", "2026-02-30", "2026-7-1", "20260715", "2026-07-15T00:00", "'; DROP TABLE"]:
            with self.subTest(bad=bad):
                self.assertEqual(client.get(self.URL, {"date": bad}).status_code, 400)

    def test_future_date_is_400(self):
        tomorrow = datetime.now(BERLIN).date() + timedelta(days=1)
        response = self.client_for(self.restaurant).get(self.URL, {"date": tomorrow.isoformat()})
        self.assertEqual(response.status_code, 400)
