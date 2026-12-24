"""Student stats endpoint tests (GET /api/students/me/stats/ — see CLAUDE.md's
"Student stats"). Every expected number below is hand-computed from the
fixture in setUpTestData; the arithmetic is spelled out next to each one.
"""

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.test import TestCase
from rest_framework.test import APIClient

from apps.locations.models import College, DropPoint
from apps.orders.models import Order, OrderItem, OrderStatus, PaymentMethod
from apps.restaurants.models import Restaurant

from .models import Student, StudentSession

BERLIN = ZoneInfo("Europe/Berlin")


def berlin(y, m, d, hh, mm):
    return datetime(y, m, d, hh, mm, tzinfo=BERLIN)


def make_order(student, restaurant, placed_at, status, items, *, drop_point=None, discount="0", fee="0.75"):
    """items: [(name, price, qty), ...]. No drop_point → a custom address."""
    order = Order.objects.create(
        student=student,
        restaurant=restaurant,
        drop_point=drop_point,
        custom_lat=None if drop_point else Decimal("53.170000"),
        custom_lng=None if drop_point else Decimal("8.650000"),
        custom_address="" if drop_point else "Somewhere 1, Bremen",
        payment_method=PaymentMethod.CASH,
        status=status,
        service_fee_amount=Decimal(fee),
        discount_amount=Decimal(discount),
    )
    OrderItem.objects.bulk_create(
        [OrderItem(order=order, name=n, price=Decimal(p), quantity=q, is_bundle=n == "Buddy Menu") for n, p, q in items]
    )
    # placed_at is auto_now_add — backdate it explicitly.
    Order.objects.filter(pk=order.pk).update(placed_at=placed_at)
    return order


class StudentStatsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        krupp = College.objects.create(name="Krupp", mascot="Phoenix", primary_color="#E63946")
        nordmetall = College.objects.create(name="Nordmetall", mascot="Polar bear", primary_color="#FFD100")
        krupp_a = DropPoint.objects.create(college=krupp, block_label="A", lat=Decimal("53.167241"), lng=Decimal("8.652965"))
        krupp_b = DropPoint.objects.create(college=krupp, block_label="B", lat=Decimal("53.167193"), lng=Decimal("8.653437"))
        nm = DropPoint.objects.create(college=nordmetall, block_label=None, lat=Decimal("53.168394"), lng=Decimal("8.654155"))

        cls.wok = Restaurant.objects.create(name="Wok This Way")
        cls.burger = Restaurant.objects.create(name="Bella Burger")

        cls.alice = Student.objects.create(phone_number="+491500000001")
        cls.bob = Student.objects.create(phone_number="+491500000002")
        cls.carol = Student.objects.create(phone_number="+491500000003")  # zero orders
        cls.alice_token = StudentSession.objects.create(student=cls.alice).token
        cls.carol_token = StudentSession.objects.create(student=cls.carol).token

        D = OrderStatus.DELIVERED
        # --- Alice, 2026 ---
        # #1 Mon 2 Mar 19:10, Krupp A: 2×8.50 + 1×4.50 = 21.50, −2.15 deal → 19.35 food, 0.75 fee
        make_order(cls.alice, cls.wok, berlin(2026, 3, 2, 19, 10), D,
                   [("Pad Thai", "8.50", 2), ("Spring Rolls", "4.50", 1)], drop_point=krupp_a, discount="2.15")
        # #2 Tue 10 Mar 19:45, Krupp B: 1×8.50 → 8.50 food, fee covered by credit (0.00)
        make_order(cls.alice, cls.wok, berlin(2026, 3, 10, 19, 45), D, [("Pad Thai", "8.50", 1)], drop_point=krupp_b, fee="0")
        # #3 Fri 20 Mar 12:30, custom address: 1×10.00 bundle + 2×2.50 → 15.00 food, 0.75 fee
        make_order(cls.alice, cls.burger, berlin(2026, 3, 20, 12, 30), D, [("Buddy Menu", "10.00", 1), ("Cola", "2.50", 2)])
        # Not delivered → must all be ignored (huge quantities make a leak obvious).
        make_order(cls.alice, cls.burger, berlin(2026, 3, 21, 3, 0), OrderStatus.REFUSED, [("Cola", "2.50", 100)], drop_point=nm)
        make_order(cls.alice, cls.burger, berlin(2026, 3, 22, 3, 0), OrderStatus.CANCELLED, [("Cola", "2.50", 100)], drop_point=nm)
        make_order(cls.alice, cls.burger, berlin(2026, 3, 23, 3, 0), OrderStatus.EXPIRED, [("Cola", "2.50", 100)], drop_point=nm)
        make_order(cls.alice, cls.burger, berlin(2026, 3, 24, 3, 0), OrderStatus.PLACED, [("Cola", "2.50", 100)], drop_point=nm)
        make_order(cls.alice, cls.burger, berlin(2026, 3, 25, 3, 0), OrderStatus.CONFIRMED, [("Cola", "2.50", 100)], drop_point=nm)
        make_order(cls.alice, cls.burger, berlin(2026, 3, 26, 3, 0), OrderStatus.OUT_FOR_DELIVERY, [("Cola", "2.50", 100)], drop_point=nm)
        # --- Alice, 2025 --- Mon 29 Dec 20:00, Nordmetall: 1×2.50 → 2.50 food, 0.75 fee
        make_order(cls.alice, cls.burger, berlin(2025, 12, 29, 20, 0), D, [("Cola", "2.50", 1)], drop_point=nm)

        # --- Bob — must never appear in Alice's numbers ---
        make_order(cls.bob, cls.burger, berlin(2026, 3, 5, 3, 0), D, [("Cola", "2.50", 500)], drop_point=nm, fee="9.99")

    def get(self, token, query=""):
        client = APIClient()
        if token:
            client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        return client.get(f"/api/students/me/stats/{query}")

    def test_year_2026(self):
        res = self.get(self.alice_token, "?year=2026")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["period"], {"kind": "year", "year": 2026})
        self.assertEqual(data["delivered_orders"], 3)
        # food 19.35 + 8.50 + 15.00 = 42.85; fees 0.75 + 0 + 0.75 = 1.50; total 44.35
        self.assertEqual(data["spent"], {"food_net": "42.85", "service_fees": "1.50", "total": "44.35", "currency": "EUR"})
        self.assertEqual(data["favourite_restaurant"], {"id": self.wok.id, "name": "Wok This Way", "slug": "wok-this-way", "orders": 2})
        # Pad Thai 2+1=3 (2 orders), Cola 2, then Buddy Menu / Spring Rolls tie at 1 → alphabetical
        self.assertEqual(
            data["top_dishes"],
            [
                {"name": "Pad Thai", "quantity": 3, "orders": 2},
                {"name": "Cola", "quantity": 2, "orders": 1},
                {"name": "Buddy Menu", "quantity": 1, "orders": 1},
            ],
        )
        self.assertEqual(data["most_common_hour"], {"hour": 19, "orders": 2})
        # Mon, Tue, Fri once each → tie → earliest weekday (Monday = 1)
        self.assertEqual(data["most_common_weekday"], {"weekday": 1, "orders": 1})
        self.assertEqual(
            data["drop_offs"],
            [
                {"kind": "college", "label": "Krupp", "color": "#E63946", "orders": 2},
                {"kind": "custom", "label": "Custom address", "color": None, "orders": 1},
            ],
        )
        self.assertEqual(data["first_order_at"], "2026-03-02T19:10:00+01:00")
        # weeks of Mon 2 Mar, Mon 9 Mar, Mon 16 Mar → 3 consecutive
        self.assertEqual(data["longest_weekly_streak"], 3)

    def test_all_time(self):
        data = self.get(self.alice_token, "?period=all").json()
        self.assertEqual(data["period"], {"kind": "all", "year": None})
        self.assertEqual(data["delivered_orders"], 4)
        # 42.85 + 2.50 = 45.35 food; 1.50 + 0.75 = 2.25 fees; 47.60
        self.assertEqual(data["spent"], {"food_net": "45.35", "service_fees": "2.25", "total": "47.60", "currency": "EUR"})
        # 2 orders each → tie goes to the most recently ordered-from (Bella Burger, 20 Mar)
        self.assertEqual(data["favourite_restaurant"]["id"], self.burger.id)
        self.assertEqual(data["favourite_restaurant"]["orders"], 2)
        # Cola 2+1=3 in 2 orders ties Pad Thai 3 in 2 orders → alphabetical
        self.assertEqual([d["name"] for d in data["top_dishes"]], ["Cola", "Pad Thai", "Buddy Menu"])
        self.assertEqual(data["most_common_weekday"], {"weekday": 1, "orders": 2})  # 2 Mar + 29 Dec
        self.assertEqual(
            [(d["label"], d["orders"]) for d in data["drop_offs"]], [("Krupp", 2), ("Custom address", 1), ("Nordmetall", 1)]
        )
        self.assertEqual(data["first_order_at"], "2025-12-29T20:00:00+01:00")
        # 29 Dec stands alone (next order is 9 weeks later), so the March run of 3 still wins
        self.assertEqual(data["longest_weekly_streak"], 3)

    def test_year_2025(self):
        data = self.get(self.alice_token, "?year=2025").json()
        self.assertEqual(data["delivered_orders"], 1)
        self.assertEqual(data["spent"]["total"], "3.25")
        self.assertEqual(data["longest_weekly_streak"], 1)

    def test_year_boundary_uses_berlin_time(self):
        # 00:30 on 1 Jan Berlin time is still 31 Dec in UTC — it's a 2027 order.
        make_order(self.carol, self.wok, berlin(2027, 1, 1, 0, 30), OrderStatus.DELIVERED, [("Pad Thai", "8.50", 1)])
        self.assertEqual(self.get(self.carol_token, "?year=2027").json()["delivered_orders"], 1)
        self.assertEqual(self.get(self.carol_token, "?year=2026").json()["delivered_orders"], 0)

    def test_streak_across_new_year(self):
        # Mon 28 Dec 2026 and Mon 4 Jan 2027 are consecutive weeks despite ISO week 53 → 1.
        make_order(self.carol, self.wok, berlin(2026, 12, 28, 18, 0), OrderStatus.DELIVERED, [("Pad Thai", "8.50", 1)])
        make_order(self.carol, self.wok, berlin(2027, 1, 4, 18, 0), OrderStatus.DELIVERED, [("Pad Thai", "8.50", 1)])
        self.assertEqual(self.get(self.carol_token, "?period=all").json()["longest_weekly_streak"], 2)

    def test_empty_state(self):
        data = self.get(self.carol_token, "?period=all").json()
        self.assertEqual(data["delivered_orders"], 0)
        self.assertEqual(data["spent"], {"food_net": "0.00", "service_fees": "0.00", "total": "0.00", "currency": "EUR"})
        self.assertIsNone(data["favourite_restaurant"])
        self.assertEqual(data["top_dishes"], [])
        self.assertIsNone(data["most_common_hour"])
        self.assertIsNone(data["most_common_weekday"])
        self.assertEqual(data["drop_offs"], [])
        self.assertIsNone(data["first_order_at"])
        self.assertEqual(data["longest_weekly_streak"], 0)

    def test_default_period_is_current_year(self):
        data = self.get(self.alice_token).json()
        self.assertEqual(data["period"]["kind"], "year")
        self.assertIsInstance(data["period"]["year"], int)

    def test_other_students_orders_never_included(self):
        for query in ("?year=2026", "?period=all"):
            data = self.get(self.alice_token, query).json()
            self.assertNotIn(500, [d["quantity"] for d in data["top_dishes"]])
            self.assertLess(Decimal(data["spent"]["service_fees"]), Decimal("9.99"))

    def test_unauthenticated(self):
        self.assertIn(self.get(None, "?year=2026").status_code, (401, 403))

    def test_bad_token(self):
        self.assertIn(self.get("00000000-0000-0000-0000-000000000000").status_code, (401, 403))
        self.assertIn(self.get("not-a-uuid").status_code, (401, 403))

    def test_restaurant_token_is_not_a_student_token(self):
        self.assertIn(self.get(self.wok.dashboard_token).status_code, (401, 403))

    def test_bad_params(self):
        self.assertEqual(self.get(self.alice_token, "?year=abc").status_code, 400)
        self.assertEqual(self.get(self.alice_token, "?year=1999").status_code, 400)
        self.assertEqual(self.get(self.alice_token, "?period=forever").status_code, 400)
        self.assertEqual(self.get(self.alice_token, "?period=all&year=2026").status_code, 400)
