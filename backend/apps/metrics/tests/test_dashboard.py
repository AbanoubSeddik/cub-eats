"""Founder metrics dashboard (apps/metrics) — access control, hand-computed
numbers, period boundaries and the CSV export.

Orders are created through the real `place_order()` (so items, the deal
snapshot field and the audit event exist exactly as in production) and then
their denormalized status/timestamp/payment fields are pinned with a
queryset update — the dashboard only ever reads those fields.

Period P = Mon 2026-07-13 … Sun 2026-07-19 (Europe/Berlin, CEST = UTC+2).
Restaurants: A "Alpha Kebab" (Doner €8.00, fully Stripe-onboarded),
B "=Beta Pizza" (Pizza €10.00, account but payouts disabled — the leading
"=" also exercises CSV-injection escaping), C "Gamma Grill" (no orders,
no Stripe account).

| #   | student | rest | placed (Berlin)   | status     | pay    | lines        | net   | other                                                  |
|-----|---------|------|-------------------|------------|--------|--------------|-------|--------------------------------------------------------|
| O0  | S4      | A    | Wed 07-01 12:00   | delivered  | cash   | 1× Doner     |  8.00 | before P → S4 is *returning*                           |
| O1  | S1      | A    | Mon 07-13 12:00   | delivered  | cash   | 2× Doner     | 16.00 | wa; accept 4m, delivery 30m; fee captured (0.75)       |
| O2  | S1      | A    | Wed 07-15 18:00   | delivered  | online | 1× Doner     |  8.00 | slot; accept 2m, delivery 20m; captured 8.75 (fee .75) |
| O3  | S2      | A    | Tue 07-14 13:00   | refused    | card   | 1× Doner     |   —   | escalation SMS; hold released                          |
| O4  | S2      | B    | Thu 07-16 19:00   | delivered  | cash   | 1× Pizza     |  9.00 | €1 discount; wa; credit (fee 0); group of 3; 6m / 40m  |
| O5  | S3      | B    | Fri 07-17 20:00   | expired    | cash   | 1× Pizza     |   —   | escalation SMS; hold released                          |
| O6  | S3      | B    | Sun 07-19 23:30   | cancelled  | cash   | 1× Pizza     |   —   | last minutes of P; legacy captured 0.75, refunded      |
| O9  | S4      | A    | Sat 07-18 12:00   | confirmed  | online | 1× Doner     |   —   | accept 3m; capture_failed                              |
| O10 | S6      | B    | Wed 07-15 10:00   | cancelled  | cash   | 1× Pizza     |   —   | legacy captured 0.75, refund FAILED                    |
| O11 | S6      | B    | Wed 08-05 12:00   | delivered  | cash   | 1× Pizza     | 10.00 | after P, > 14 days after S6's first → not retained     |
| O7  | S5      | A    | Mon 07-20 00:30   | delivered  | cash   | 1× Doner     |  8.00 | first minute after P (22:30 UTC on 07-19!)             |
| H1  | S5      | A    | now − 10 min      | placed     | cash   |              |       | stuck (> 5 min)                                        |
| H2  | S5      | A    | now − 2 min       | placed     | cash   |              |       | not stuck; capture_pending but within grace            |
| H3  | S5      | B    | now − 120 min     | confirmed  | cash   |              |       | confirmed 90 min ago → stuck (> 60)                    |
| H4  | S5      | B    | now − 50 min      | out_for_d. | cash   |              |       | out 30 min ago → not stuck                             |

now = Mon 2026-07-20 12:00 Berlin.

Hand-computed for P:
- orders 8 (O1 O2 O3 O4 O5 O6 O9 O10), delivered 3, in progress 1 (O9),
  GMV 16 + 8 + 9 = €33.00, avg basket €11.00.
- daily placed/delivered: Mon 1/1, Tue 1/0, Wed 2/1 (O2, O10), Thu 1/1,
  Fri 1/0, Sat 1/0, Sun 1/0.
- active students 5 (S1 S2 S3 S4 S6); new 4 (S1 S2 S3 S6); returning 1 (S4).
- repeat: S1 (2 delivered), S2 (1) → 1 of 2 = 50 %.
- retention cohort week Mon 07-13: S1 S2 S3 S6 = 4; came back ≤ 14 days:
  S1 (O2), S2 (O4), S3 (O6) = 3 → 75 %; still maturing at `now`
  (07-19 24:00 + 14 d = 08-02), mature at 08-10.
- A: 4 orders, 2 delivered, refused 1 (25 %), 1 in progress; median accept
  of {4, 2, 3} min = 3 min = 180 s; median delivery of {30, 20} = 25 min =
  1500 s; GMV €24.00; pay now 2 (O2, O9) = 50 %, on delivery 2; SMS 1;
  wa 1/1 delivered, other 3/1.
- B: 4 orders, 1 delivered, expired 1 (25 %), cancelled 2 (50 %); accept
  6 min = 360 s, delivery 40 min = 2400 s; GMV €9.00; pay now 0; SMS 1;
  wa 1/1, other 3/0.
- C: all zero, medians none.
- groups: 1 group order (O4, 3 members) = 1/8 = 12.5 %; sessions started in
  P: 2 (one checked out, one cancelled).
- slots: 1 scheduled (O2) / 7 ASAP.
- money: captured O1 (0.75), O2 (8.75), O6 (0.75, refunded), O10 (0.75,
  refund failed). Fee revenue = O1 + O2 + O10 = €2.25; refunded €0.75.
  Stripe estimate per charge round(amount × 1.5 % + 0.25, 2):
  0.75 → 0.26, 8.75 → 0.38, 0.75 → 0.26, 0.75 → 0.26 = €1.16; net €1.09.
  Pay-now volume €8.75 (food €8.00). Credits 1 (€0.75). Capture failed 1
  (O9), holds released 2 (O3, O5), refund failed 1 (O10). Attempts in P:
  1 released, 1 release_failed.
- health at now: stuck H1 (placed 10 min), H3 (confirmed 90 min), O9
  (confirmed since 07-18) = 3; payment problems O9 + O10 = 2 (H2's pending
  capture is inside the 5-min grace); onboarding incomplete: "=Beta Pizza"
  (Incomplete, payouts disabled), "Gamma Grill" (Not started).
"""

import csv
import io
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.contrib.auth.models import Permission, User
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.groups.models import GroupMember, GroupOrder, GroupStatus
from apps.metrics import metrics
from apps.metrics.metrics import Period
from apps.orders import services
from apps.orders.models import Order, OrderSource, OrderStatus, PaymentMethod, PaymentStatus, RefundStatus
from apps.payments.models import PaymentAttempt, PaymentAttemptKind, PaymentAttemptOutcome
from apps.restaurants.models import MenuItem, Restaurant
from apps.students.models import Student

BERLIN = ZoneInfo("Europe/Berlin")
P = Period(start=date(2026, 7, 13), end=date(2026, 7, 19), preset=None)
NOW = datetime(2026, 7, 20, 12, 0, tzinfo=BERLIN)
TEST_CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}


def b(month, day, hh, mm=0):
    return datetime(2026, month, day, hh, mm, tzinfo=BERLIN)


@override_settings(CHANNEL_LAYERS=TEST_CHANNEL_LAYERS, SERVICE_FEE_CENTS=75)
class MetricsFixture(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.a = Restaurant.objects.create(
            name="Alpha Kebab", stripe_account_id="acct_a", stripe_charges_enabled=True,
            stripe_payouts_enabled=True, stripe_details_submitted=True,
        )
        cls.b = Restaurant.objects.create(
            name="=Beta Pizza", stripe_account_id="acct_b", stripe_charges_enabled=True,
            stripe_payouts_enabled=False, stripe_details_submitted=True,
        )
        cls.c = Restaurant.objects.create(name="Gamma Grill")
        cls.doner = MenuItem.objects.create(restaurant=cls.a, name="Doner", price=Decimal("8.00"))
        cls.pizza = MenuItem.objects.create(restaurant=cls.b, name="Pizza", price=Decimal("10.00"))
        s = {i: Student.objects.create(phone_number=f"+49151000000{i:02d}", name=f"Student{i}") for i in range(1, 7)}
        cls.students = s

        o = cls._order
        cls.o0 = o(s[4], cls.a, b(7, 1, 12), OrderStatus.DELIVERED, confirmed=b(7, 1, 12, 5), delivered=b(7, 1, 12, 30))
        cls.o1 = o(s[1], cls.a, b(7, 13, 12), OrderStatus.DELIVERED, qty=2, source=OrderSource.WHATSAPP,
                   confirmed=b(7, 13, 12, 4), delivered=b(7, 13, 12, 30),
                   payment_status=PaymentStatus.CAPTURED, online_amount=Decimal("0.75"))
        cls.o2 = o(s[1], cls.a, b(7, 15, 18), OrderStatus.DELIVERED, method=PaymentMethod.ONLINE,
                   confirmed=b(7, 15, 18, 2), delivered=b(7, 15, 18, 20), scheduled_for=b(7, 15, 19),
                   payment_status=PaymentStatus.CAPTURED, online_amount=Decimal("8.75"),
                   application_fee_amount=Decimal("0.75"))
        cls.o3 = o(s[2], cls.a, b(7, 14, 13), OrderStatus.REFUSED, method=PaymentMethod.CARD,
                   escalation_sms_sent_at=b(7, 14, 13, 2), payment_status=PaymentStatus.CANCELLED,
                   online_amount=Decimal("0.75"))
        cls.o4 = o(s[2], cls.b, b(7, 16, 19), OrderStatus.DELIVERED, source=OrderSource.WHATSAPP,
                   discount_amount=Decimal("1.00"), service_fee_amount=Decimal("0"),
                   confirmed=b(7, 16, 19, 6), delivered=b(7, 16, 19, 40))
        cls.o5 = o(s[3], cls.b, b(7, 17, 20), OrderStatus.EXPIRED, escalation_sms_sent_at=b(7, 17, 20, 2),
                   payment_status=PaymentStatus.CANCELLED, online_amount=Decimal("0.75"))
        cls.o6 = o(s[3], cls.b, b(7, 19, 23, 30), OrderStatus.CANCELLED, payment_status=PaymentStatus.CAPTURED,
                   online_amount=Decimal("0.75"), refund_status=RefundStatus.SUCCEEDED)
        cls.o9 = o(s[4], cls.a, b(7, 18, 12), OrderStatus.CONFIRMED, method=PaymentMethod.ONLINE,
                   confirmed=b(7, 18, 12, 3), payment_status=PaymentStatus.CAPTURE_FAILED,
                   online_amount=Decimal("8.75"), application_fee_amount=Decimal("0.75"),
                   payment_failure_reason="card_declined")
        cls.o10 = o(s[6], cls.b, b(7, 15, 10), OrderStatus.CANCELLED, payment_status=PaymentStatus.CAPTURED,
                    online_amount=Decimal("0.75"), refund_status=RefundStatus.FAILED)
        cls.o11 = o(s[6], cls.b, b(8, 5, 12), OrderStatus.DELIVERED, confirmed=b(8, 5, 12, 5), delivered=b(8, 5, 12, 30))
        cls.o7 = o(s[5], cls.a, b(7, 20, 0, 30), OrderStatus.DELIVERED, confirmed=b(7, 20, 0, 35), delivered=b(7, 20, 1))
        # Health rows (all after P).
        cls.h1 = o(s[5], cls.a, NOW - timedelta(minutes=10), OrderStatus.PLACED)
        cls.h2 = o(s[5], cls.a, NOW - timedelta(minutes=2), OrderStatus.PLACED, payment_status=PaymentStatus.CAPTURE_PENDING)
        cls.h3 = o(s[5], cls.b, NOW - timedelta(minutes=120), OrderStatus.CONFIRMED, confirmed=NOW - timedelta(minutes=90))
        cls.h4 = o(s[5], cls.b, NOW - timedelta(minutes=50), OrderStatus.OUT_FOR_DELIVERY,
                   confirmed=NOW - timedelta(minutes=45), out=NOW - timedelta(minutes=30))

        group = GroupOrder.objects.create(host=s[2], restaurant=cls.b, status=GroupStatus.CHECKED_OUT, order=cls.o4)
        for pos, st in enumerate([s[2], s[3], s[6]], start=1):
            GroupMember.objects.create(group=group, student=st, position=pos)
        abandoned = GroupOrder.objects.create(host=s[1], restaurant=cls.a, status=GroupStatus.CANCELLED)
        GroupMember.objects.create(group=abandoned, student=s[1], position=1)
        GroupOrder.objects.filter(pk=group.pk).update(created_at=b(7, 16, 18, 30))
        GroupOrder.objects.filter(pk=abandoned.pk).update(created_at=b(7, 14, 9))

        for i, outcome in enumerate([PaymentAttemptOutcome.RELEASED, PaymentAttemptOutcome.RELEASE_FAILED]):
            att = PaymentAttempt.objects.create(
                payment_intent_id=f"pi_test_{i}", kind=PaymentAttemptKind.SERVICE_FEE, student=s[1],
                restaurant=cls.a, amount_cents=75, service_fee_cents=75, outcome=outcome,
            )
            PaymentAttempt.objects.filter(pk=att.pk).update(created_at=b(7, 16, 12))

    @classmethod
    def _order(cls, student, restaurant, placed, status, *, qty=1, method=PaymentMethod.CASH, confirmed=None,
               delivered=None, out=None, **fields):
        item = cls.doner if restaurant == cls.a else cls.pizza
        order = services.place_order(
            student=student, restaurant_id=restaurant.id, drop_point_id=None, custom_lat=None, custom_lng=None,
            custom_address="Test address", payment_method=method, items=[(item, qty, None)],
            stripe_payment_reference=None, service_fee_amount=fields.pop("service_fee_amount", Decimal("0.75")),
        )
        stamps = {"placed_at": placed, "status": status, "confirmed_at": confirmed, "delivered_at": delivered}
        if delivered:
            stamps["out_for_delivery_at"] = delivered - timedelta(minutes=10)
        if out:
            stamps["out_for_delivery_at"] = out
        Order.objects.filter(pk=order.pk).update(**stamps, **fields)
        return Order.objects.get(pk=order.pk)

    def row(self, table, restaurant):
        return next(r for r in table if r["restaurant_id"] == restaurant.id)


class ComputationTests(MetricsFixture):
    def test_overview(self):
        ov = metrics.overview(P)
        self.assertEqual((ov["orders"], ov["delivered"], ov["in_progress"]), (8, 3, 1))
        self.assertEqual(ov["gmv"], Decimal("33.00"))
        self.assertEqual(ov["avg_basket"], Decimal("11.00"))
        self.assertAlmostEqual(ov["delivered_rate"], 3 / 8)

    def test_daily_series(self):
        series = metrics.daily_series(P)
        self.assertEqual([d["day"] for d in series], P.days)
        self.assertEqual([(d["placed"], d["delivered"]) for d in series],
                         [(1, 1), (1, 0), (2, 1), (1, 1), (1, 0), (1, 0), (1, 0)])

    def test_students_new_returning_repeat(self):
        st = metrics.student_metrics(P, now=NOW)
        self.assertEqual(st["active"], {"active": 5, "new": 4, "returning": 1})
        self.assertEqual(st["repeat"], {"with_delivery": 2, "repeaters": 1, "rate": 0.5})

    def test_retention_cohorts(self):
        cohorts = metrics.student_metrics(P, now=NOW)["cohorts"]
        self.assertEqual(len(cohorts), 1)
        c = cohorts[0]
        self.assertEqual((c["week_start"], c["students"], c["retained"], c["rate"]), (date(2026, 7, 13), 4, 3, 0.75))
        self.assertTrue(c["maturing"])
        self.assertFalse(metrics.student_metrics(P, now=b(8, 10, 0))["cohorts"][0]["maturing"])

    def test_restaurant_a(self):
        a = self.row(metrics.restaurant_table(P), self.a)
        expected = {
            "orders": 4, "delivered": 2, "refused": 1, "cancelled": 0, "expired": 0, "in_progress": 1,
            "median_accept_seconds": 180, "median_delivery_seconds": 1500, "gmv": Decimal("24.00"),
            "pay_now": 2, "on_delivery": 2, "escalation_sms": 1,
            "wa_orders": 1, "wa_delivered": 1, "other_orders": 3, "other_delivered": 1,
        }
        self.assertEqual({k: a[k] for k in expected}, expected)
        self.assertEqual((a["refused_rate"], a["pay_now_share"]), (0.25, 0.5))

    def test_restaurant_b_and_empty_c(self):
        table = metrics.restaurant_table(P)
        bb = self.row(table, self.b)
        expected = {
            "orders": 4, "delivered": 1, "refused": 0, "cancelled": 2, "expired": 1, "in_progress": 0,
            "median_accept_seconds": 360, "median_delivery_seconds": 2400, "gmv": Decimal("9.00"),
            "pay_now": 0, "escalation_sms": 1, "wa_orders": 1, "wa_delivered": 1, "other_orders": 3,
            "other_delivered": 0,
        }
        self.assertEqual({k: bb[k] for k in expected}, expected)
        self.assertEqual((bb["cancelled_rate"], bb["expired_rate"]), (0.5, 0.25))
        c = self.row(table, self.c)
        self.assertEqual((c["orders"], c["gmv"], c["median_accept_seconds"], c["refused_rate"]), (0, Decimal("0.00"), None, None))
        self.assertEqual([r["name"] for r in table], ["=Beta Pizza", "Alpha Kebab", "Gamma Grill"])
        totals = metrics.restaurant_totals(table)
        self.assertEqual((totals["orders"], totals["gmv"], totals["wa_orders"], totals["wa_delivered_rate"]), (8, Decimal("33.00"), 2, 1.0))

    def test_groups_and_slots(self):
        g = metrics.group_metrics(P)
        self.assertEqual((g["orders"], g["avg_members"], g["share"]), (1, 3.0, 0.125))
        self.assertEqual(g["sessions_started"], 2)
        self.assertEqual((g["sessions"]["checked_out"], g["sessions"]["cancelled"]), (1, 1))
        sl = metrics.slot_metrics(P)
        self.assertEqual((sl["scheduled"], sl["asap"], sl["scheduled_share"]), (1, 7, 0.125))

    def test_money(self):
        m = metrics.money_metrics(P)
        self.assertEqual(m["fee_revenue"], Decimal("2.25"))
        self.assertEqual(m["fee_refunded"], Decimal("0.75"))
        self.assertEqual(m["captured_charges"], 4)
        self.assertEqual(m["stripe_fees_estimate"], Decimal("1.16"))
        self.assertEqual(m["net_after_stripe"], Decimal("1.09"))
        self.assertEqual((m["pay_now_volume"], m["pay_now_food"]), (Decimal("8.75"), Decimal("8.00")))
        self.assertEqual((m["credits_used"], m["credits_value"]), (1, Decimal("0.75")))
        self.assertEqual(
            (m["capture_failed"], m["holds_released"], m["cancel_failed"], m["refund_failed"]), (1, 2, 0, 1)
        )
        self.assertEqual((m["attempts_abandoned"], m["attempts_release_failed"]), (1, 1))

    def test_health(self):
        h = metrics.health(now=NOW)
        self.assertEqual({s["order"].pk for s in h["stuck"]}, {self.h1.pk, self.h3.pk, self.o9.pk})
        self.assertEqual(h["stuck_total"], 3)
        self.assertEqual({p["order"].pk for p in h["payment_issues"]}, {self.o9.pk, self.o10.pk})
        self.assertEqual(h["attempts_release_failed"], 1)
        self.assertEqual(
            [(o["restaurant"].name, o["state"], o["missing"]) for o in h["onboarding"]],
            [("=Beta Pizza", "Incomplete", ["payouts disabled"]), ("Gamma Grill", "Not started", [])],
        )

    def test_health_threshold_override(self):
        with self.settings(METRICS_STUCK_PLACED_MINUTES=1):
            stuck = {s["order"].pk for s in metrics.health(now=NOW)["stuck"]}
        self.assertIn(self.h2.pk, stuck)


class PeriodBoundaryTests(MetricsFixture):
    def test_last_minutes_of_sunday_in_berlin(self):
        sunday = Period(start=date(2026, 7, 19), end=date(2026, 7, 19), preset=None)
        self.assertEqual(metrics.overview(sunday)["orders"], 1)  # O6 at 23:30, not O7
        monday = Period(start=date(2026, 7, 20), end=date(2026, 7, 20), preset=None)
        # O7 (00:30 Berlin = 22:30 UTC on the 19th) + the four health orders.
        self.assertEqual(metrics.overview(monday)["orders"], 5)
        self.assertEqual(metrics.overview(monday)["gmv"], Decimal("8.00"))

    def test_parse_presets_and_custom(self):
        today = date(2026, 7, 20)
        p, err = metrics.parse_period({"days": "7"}, today=today)
        self.assertEqual((p.start, p.end, p.preset, err), (date(2026, 7, 14), today, 7, None))
        p, err = metrics.parse_period({}, today=today)
        self.assertEqual((p.start, p.preset, err), (date(2026, 6, 21), 30, None))
        p, err = metrics.parse_period({"start": "2026-07-13", "end": "2026-07-19"}, today=today)
        self.assertEqual((p, err), (P, None))
        self.assertEqual(p.bounds[0], datetime(2026, 7, 12, 22, 0, tzinfo=ZoneInfo("UTC")))

    def test_parse_rejects_bad_input_with_default(self):
        today = date(2026, 7, 20)
        for params in ({"days": "13"}, {"days": "x"}, {"start": "2026-07-19", "end": "2026-07-13"},
                       {"start": "2026-7-1", "end": "2026-07-13"}, {"start": "2026-07-13"},
                       {"start": "2024-01-01", "end": "2026-07-13"}):
            p, err = metrics.parse_period(params, today=today)
            self.assertEqual(p.preset, 30, params)
            self.assertTrue(err, params)


class AccessTests(MetricsFixture):
    def setUp(self):
        self.url = reverse("admin:metrics_foundermetrics_changelist")
        self.csv_url = reverse("admin:metrics_foundermetrics_export")
        self.login_url = reverse("admin:login")

    def _user(self, username, **kwargs):
        return User.objects.create_user(username=username, password="x-test-pass-123", **kwargs)

    def test_anonymous_redirected_to_admin_login(self):
        for url in (self.url, self.csv_url):
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 302)
            self.assertTrue(resp["Location"].startswith(self.login_url))

    def test_non_staff_denied(self):
        user = self._user("student-ish")
        user.user_permissions.add(Permission.objects.get(codename="view_foundermetrics"))
        self.client.force_login(user)
        for url in (self.url, self.csv_url):
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 302)
            self.assertTrue(resp["Location"].startswith(self.login_url))

    def test_staff_without_permission_forbidden(self):
        self.client.force_login(self._user("ops", is_staff=True))
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.get(self.csv_url).status_code, 403)

    def test_staff_with_permission_and_superuser_ok(self):
        staff = self._user("analyst", is_staff=True)
        staff.user_permissions.add(Permission.objects.get(codename="view_foundermetrics"))
        self.client.force_login(staff)
        self.assertEqual(self.client.get(self.url).status_code, 200)
        admin = User.objects.create_superuser("founder", password="x-test-pass-123")
        self.client.force_login(admin)
        resp = self.client.get(self.url, {"start": "2026-07-13", "end": "2026-07-19"})
        self.assertEqual(resp.status_code, 200)
        self.assertTemplateUsed(resp, "admin/metrics/dashboard.html")
        html = resp.content.decode()
        self.assertIn("<svg", html)
        self.assertIn("€33.00", html)
        self.assertIn("Alpha Kebab", html)

    def test_linked_from_admin_index(self):
        self.client.force_login(User.objects.create_superuser("founder2", password="x-test-pass-123"))
        resp = self.client.get(reverse("admin:index"))
        self.assertContains(resp, f'href="{self.url}"')

    def test_no_write_views(self):
        self.client.force_login(User.objects.create_superuser("founder3", password="x-test-pass-123"))
        self.assertEqual(self.client.post(self.url).status_code, 200)  # renders, changes nothing
        self.assertEqual(Order.objects.count(), 15)

    def test_bad_period_shows_warning(self):
        self.client.force_login(User.objects.create_superuser("founder4", password="x-test-pass-123"))
        resp = self.client.get(self.url, {"days": "999"})
        self.assertContains(resp, "Unknown period")


class CsvExportTests(MetricsFixture):
    def setUp(self):
        self.client.force_login(User.objects.create_superuser("founder", password="x-test-pass-123"))

    def _get(self):
        return self.client.get(reverse("admin:metrics_foundermetrics_export"), {"start": "2026-07-13", "end": "2026-07-19"})

    def test_content_type_and_filename(self):
        resp = self._get()
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn('attachment; filename="cubeats-restaurants-2026-07-13-to-2026-07-19.csv"', resp["Content-Disposition"])

    def test_rows(self):
        rows = list(csv.DictReader(io.StringIO(self._get().content.decode())))
        self.assertEqual([r["restaurant"] for r in rows], ["'=Beta Pizza", "Alpha Kebab", "Gamma Grill"])
        a = rows[1]
        self.assertEqual(
            (a["period_start"], a["orders"], a["delivered"], a["refused_rate"], a["median_accept_seconds"],
             a["gmv_food_net_eur"], a["pay_now_share"], a["whatsapp_link_orders"], a["escalation_sms"]),
            ("2026-07-13", "4", "2", "0.2500", "180", "24.00", "0.5000", "1", "1"),
        )
        self.assertEqual((rows[2]["orders"], rows[2]["median_accept_seconds"], rows[2]["refused_rate"]), ("0", "", ""))

    def test_no_pii(self):
        body = self._get().content.decode()
        for student in self.students.values():
            self.assertNotIn(student.phone_number, body)
            self.assertNotIn(student.name, body)
        self.assertNotIn("Test address", body)
        header = body.splitlines()[0].split(",")
        self.assertEqual(header[:3], ["period_start", "period_end", "restaurant"])
        self.assertFalse({"student", "phone", "name", "address"} & set(header))
