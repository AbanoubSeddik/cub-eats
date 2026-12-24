"""Restaurant dashboard feedback (History + Analytics) and founder metrics,
against hand-computed fixtures.

Restaurant fixture (RestaurantFeedbackTests), window = last 30 days by
delivered_at:
  o1 delivered 1 d ago  — payer 👍 [fast]; report cold_damaged (resolved)
  o2 delivered 2 d ago  — payer 👎 [cold, late]; group member 👍 (ignored); report cold_damaged (open)
  o3 delivered 3 d ago  — payer 👎 [cold]; report missing_items (resolved)
  o4 delivered 5 d ago  — no rating; report cold_damaged REJECTED (ignored)
  o5 delivered 40 d ago — payer 👍 (outside window); report created 40 d ago (outside)
  o6 refused            — nothing
  other restaurant o7   — 👍, report wrong_item (never visible)
→ delivered 4, rated 3, 👍 1, 👎 2, 👍 rate 1/3 = 0.3333, coverage 3/4 = 0.75,
  complaints: cold_damaged 2, missing_items 1 (3 total); 👎 tags: cold 2, late 1.
"""

from datetime import timedelta

from django.contrib.auth.models import User
from django.urls import reverse
from django.utils import timezone

from apps.groups.models import GroupOrder
from apps.metrics.metrics import preset_period, satisfaction_metrics
from apps.orders.models import Order, OrderStatus
from apps.orders.tests.helpers import auth, make_student

from ..models import OrderRating, ProblemReport
from .helpers import FeedbackTestBase, make_order


class RestaurantFeedbackTests(FeedbackTestBase):
    def setUp(self):
        super().setUp()
        d = timedelta(days=1)
        self.o1 = self.order(delivered_ago=1 * d)
        self.o2 = self.order(delivered_ago=2 * d)
        self.o3 = self.order(delivered_ago=3 * d)
        self.o4 = self.order(delivered_ago=5 * d)
        self.o5 = self.order(delivered_ago=40 * d)
        self.o6 = self.order(status=OrderStatus.REFUSED)
        self.o7 = self.order(restaurant=self.other_restaurant)
        member, _ = make_student("Sam")
        group = GroupOrder.objects.create(host=self.student, restaurant=self.restaurant, drop_point=self.drop_point, order=self.o2)
        group.members.create(student=member, position=2)

        rate = OrderRating.objects.create
        rate(order=self.o1, student=self.student, value="up", tags=["fast"], comment="secret comment")
        rate(order=self.o2, student=self.student, value="down", tags=["cold", "late"], comment="secret comment")
        rate(order=self.o2, student=member, value="up")
        rate(order=self.o3, student=self.student, value="down", tags=["cold"])
        rate(order=self.o5, student=self.student, value="up")
        rate(order=self.o7, student=self.student, value="up")

        report = ProblemReport.objects.create
        report(order=self.o1, reporter=self.student, category="cold_damaged", status="resolved", description="private")
        report(order=self.o2, reporter=self.student, category="cold_damaged", description="private")
        report(order=self.o3, reporter=self.student, category="missing_items", status="resolved")
        report(order=self.o4, reporter=self.student, category="cold_damaged", status="rejected")
        old = report(order=self.o5, reporter=self.student, category="other", status="resolved")
        ProblemReport.objects.filter(pk=old.pk).update(created_at=timezone.now() - 40 * d)
        report(order=self.o7, reporter=self.student, category="wrong_item")

    def test_analytics_numbers(self):
        data = self.client.get(reverse("dashboard-analytics-feedback"), **self.dash).data
        self.assertEqual(data["window_days"], 30)
        self.assertEqual((data["delivered_orders"], data["rated_orders"], data["thumbs_up"], data["thumbs_down"]), (4, 3, 1, 2))
        self.assertEqual(data["thumbs_up_rate"], 0.3333)
        self.assertEqual(data["rating_coverage"], 0.75)
        self.assertEqual(data["problem_reports"], 3)
        self.assertEqual(data["top_complaints"], [{"category": "cold_damaged", "count": 2}, {"category": "missing_items", "count": 1}])
        self.assertEqual(data["top_down_tags"], [{"tag": "cold", "count": 2}, {"tag": "late", "count": 1}])

    def test_analytics_empty_restaurant(self):
        other_dash = {"HTTP_AUTHORIZATION": f"Bearer {self.other_restaurant.dashboard_token}"}
        data = self.client.get(reverse("dashboard-analytics-feedback"), **other_dash).data
        self.assertEqual((data["delivered_orders"], data["rated_orders"], data["thumbs_up_rate"]), (1, 1, 1.0))

    def test_history_feedback_scoped_and_no_pii(self):
        ids = ",".join(str(o.id) for o in (self.o1, self.o2, self.o4, self.o6, self.o7))
        response = self.client.get(reverse("dashboard-order-feedback") + f"?order_ids={ids}", **self.dash)
        self.assertEqual(response.status_code, 200)
        data = response.data
        self.assertNotIn(str(self.o7.id), data)  # other restaurant's order: absent
        self.assertEqual(data[str(self.o2.id)]["rating"], {"value": "down", "tags": ["cold", "late"]})  # payer's
        self.assertEqual(data[str(self.o2.id)]["problem"], {"category": "cold_damaged", "status": "open"})
        self.assertEqual(data[str(self.o4.id)], {"rating": None, "problem": {"category": "cold_damaged", "status": "rejected"}})
        self.assertEqual(data[str(self.o6.id)], {"rating": None, "problem": None})
        self.assertNotIn("secret", str(data))
        self.assertNotIn("private", str(data))

    def test_history_feedback_auth_and_bounds(self):
        url = reverse("dashboard-order-feedback")
        self.assertEqual(self.client.get(url + "?order_ids=1").status_code, 401)
        self.assertEqual(self.client.get(url + "?order_ids=1", **auth(self.token)).status_code, 401)  # student token
        self.assertEqual(self.client.get(url + "?order_ids=a,b", **self.dash).status_code, 400)
        self.assertEqual(self.client.get(url + "?order_ids=" + ",".join(["1"] * 201), **self.dash).status_code, 400)
        self.assertEqual(self.client.get(url + "?order_ids=0", **self.dash).status_code, 400)
        self.assertEqual(self.client.get(url, **self.dash).data, {})
        self.assertEqual(self.client.get(reverse("dashboard-analytics-feedback")).status_code, 401)


class FounderMetricsTests(FeedbackTestBase):
    """Period = last 7 days by placed_at.
    Restaurant "Test Kebab": a delivered 👍; b delivered 👎 + report cold_damaged; c delivered, no rating,
    report missing_items rejected (ignored); d refused.
    "Other Pizza": e delivered 👍 + report wrong_item; f placed 20 d ago, delivered 👎 (outside).
    → Kebab: delivered 3, rated 2, 👍 50 %, coverage 66.67 %, reports 1, rate 33.33 %.
      Other: delivered 1, rated 1, 👍 100 %, coverage 100 %, reports 1, rate 100 %.
      All: delivered 4, rated 3, 👍 66.67 %, coverage 75 %, reports 2, rate 50 %."""

    def setUp(self):
        super().setUp()
        a, b, c = self.order(), self.order(), self.order()
        self.order(status=OrderStatus.REFUSED)
        e = self.order(restaurant=self.other_restaurant)
        f = self.order(restaurant=self.other_restaurant)
        Order.objects.filter(pk=f.pk).update(placed_at=timezone.now() - timedelta(days=20))
        for order, value in ((a, "up"), (b, "down"), (e, "up"), (f, "down")):
            OrderRating.objects.create(order=order, student=self.student, value=value)
        ProblemReport.objects.create(order=b, reporter=self.student, category="cold_damaged")
        ProblemReport.objects.create(order=c, reporter=self.student, category="missing_items", status="rejected")
        ProblemReport.objects.create(order=e, reporter=self.student, category="wrong_item")

    def test_numbers(self):
        data = satisfaction_metrics(preset_period(7))
        rows = {r["name"]: r for r in data["rows"]}
        kebab, other = rows["Test Kebab"], rows["Other Pizza"]
        self.assertEqual((kebab["delivered"], kebab["rated"], kebab["up"], kebab["reports"]), (3, 2, 1, 1))
        self.assertEqual((kebab["thumbs_up_rate"], kebab["coverage"], kebab["report_rate"]), (0.5, 0.6667, 0.3333))
        self.assertEqual(kebab["top_categories"], [("Cold or damaged", 1)])
        self.assertEqual((other["delivered"], other["rated"], other["thumbs_up_rate"], other["report_rate"]), (1, 1, 1.0, 1.0))
        totals = data["totals"]
        self.assertEqual((totals["delivered"], totals["rated"], totals["up"], totals["reports"]), (4, 3, 2, 2))
        self.assertEqual((totals["thumbs_up_rate"], totals["coverage"], totals["report_rate"]), (0.6667, 0.75, 0.5))

    def test_dashboard_page_shows_section(self):
        self.client.force_login(User.objects.create_superuser("root", password="pw"))
        response = self.client.get(reverse("admin:metrics_foundermetrics_changelist") + "?days=7")
        self.assertContains(response, "Satisfaction &amp; problem reports")
        self.assertContains(response, "Cold or damaged (1)")
