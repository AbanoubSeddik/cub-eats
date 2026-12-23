"""Security hardening tests for the restaurant side of the SMS/push audit
findings — see CLAUDE.md "Security hardening: student auth/SMS/push".
L3: alert_phone normalization + country allowlist. M7: Happy Hour
announcement push limit. Push sending is always mocked."""

from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from .models import Deal, Restaurant

ALERT_URL = "/api/dashboard/alert-settings/"
DEALS_URL = "/api/dashboard/deals/"


@override_settings(ESCALATION_ALARM_SECONDS=60, ESCALATION_SMS_SECONDS=120)
class AlertPhoneTollFraudTests(TestCase):
    """Audit L3."""

    @classmethod
    def setUpTestData(cls):
        cls.restaurant = Restaurant.objects.create(name="Mine")

    def patch(self, value):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.restaurant.dashboard_token}")
        return client.patch(ALERT_URL, {"alert_phone": value}, format="json")

    def test_premium_and_foreign_and_landline_rejected(self):
        for bad in ("+499001234567", "+447911123456", "+88239000001", "+4930123456", "+12025550123"):
            response = self.patch(bad)
            self.assertEqual(response.status_code, 400, bad)
            self.assertIn("alert_phone", response.data)
        self.restaurant.refresh_from_db()
        self.assertEqual(self.restaurant.alert_phone, "")

    def test_german_mobile_accepted_and_canonicalized(self):
        response = self.patch("+49 (151) 2345-6789")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["alert_phone"], "+4915123456789")

    @override_settings(ALERT_PHONE_ALLOWED_COUNTRY_CODES=["DE", "GB"])
    def test_allowlist_configurable(self):
        self.assertEqual(self.patch("+447400123456").status_code, 200)

    def test_admin_path_full_clean_rejects_premium_and_normalizes(self):
        self.restaurant.alert_phone = "+499001234567"
        with self.assertRaises(ValidationError):
            self.restaurant.full_clean()
        self.restaurant.alert_phone = "+4915123456789"
        self.restaurant.full_clean()
        self.assertEqual(self.restaurant.alert_phone, "+4915123456789")


@override_settings(DEAL_ANNOUNCEMENTS_PER_DAY=2)
@mock.patch("apps.restaurants.views.send_push_to_students", return_value=7)
class DealAnnouncementThrottleTests(TestCase):
    """Audit M7: N announced deals used to mean N pushes to every student."""

    def setUp(self):
        cache.clear()
        self.restaurant = Restaurant.objects.create(name="Wok")
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.restaurant.dashboard_token}")

    def create_deal(self, day_offset, restaurant_client=None):
        start = timezone.now() + timedelta(days=day_offset)
        return (restaurant_client or self.client).post(
            DEALS_URL,
            {
                "title": f"HH {day_offset}",
                "discount_type": "percentage",
                "discount_value": "10",
                "starts_at": start.isoformat(),
                "ends_at": (start + timedelta(hours=1)).isoformat(),
                "announce": True,
            },
            format="json",
        )

    def test_third_announcement_in_24h_is_skipped_but_deal_saves(self, send):
        responses = [self.create_deal(i) for i in range(1, 4)]
        self.assertEqual([r.status_code for r in responses], [201, 201, 201])
        self.assertEqual(send.call_count, 2)
        self.assertEqual(responses[0].data["announced_to"], 7)
        self.assertNotIn("announcement_skipped", responses[0].data)
        self.assertTrue(responses[2].data["announcement_skipped"])
        self.assertEqual(responses[2].data["announced_to"], 0)
        self.assertIn("2", responses[2].data["announcement_skipped_reason"])
        self.assertEqual(Deal.objects.filter(restaurant=self.restaurant).count(), 3)

    def test_limit_is_per_restaurant(self, send):
        self.create_deal(1)
        self.create_deal(2)
        other = Restaurant.objects.create(name="Other")
        other_client = APIClient()
        other_client.credentials(HTTP_AUTHORIZATION=f"Bearer {other.dashboard_token}")
        response = self.create_deal(1, restaurant_client=other_client)
        self.assertNotIn("announcement_skipped", response.data)
        self.assertEqual(send.call_count, 3)

    def test_window_rolls(self, send):
        self.create_deal(1)
        self.create_deal(2)
        later = timezone.now() + timedelta(hours=25)
        with mock.patch("apps.restaurants.announcements.time.time", return_value=later.timestamp()):
            response = self.create_deal(3)
        self.assertNotIn("announcement_skipped", response.data)
        self.assertEqual(send.call_count, 3)

    def test_unannounced_deals_do_not_count(self, send):
        start = timezone.now() + timedelta(days=10)
        for i in range(3):
            self.client.post(
                DEALS_URL,
                {"title": "quiet", "discount_type": "flat", "discount_value": "1",
                 "starts_at": (start + timedelta(days=i)).isoformat(), "ends_at": (start + timedelta(days=i, hours=1)).isoformat()},
                format="json",
            )
        self.assertNotIn("announcement_skipped", self.create_deal(1).data)
        self.assertEqual(send.call_count, 1)
