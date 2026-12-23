"""Tests for the restaurant's own missed-order alert settings endpoint
(GET/PATCH /api/dashboard/alert-settings/) — see CLAUDE.md's
"Missed-order escalation" section."""

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from .models import Restaurant

URL = "/api/dashboard/alert-settings/"


@override_settings(ESCALATION_ALARM_SECONDS=60, ESCALATION_SMS_SECONDS=120)
class DashboardAlertSettingsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.mine = Restaurant.objects.create(name="Mine")
        cls.other = Restaurant.objects.create(name="Other", alert_phone="+4915100000002")

    def client_for(self, restaurant):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {restaurant.dashboard_token}")
        return client

    def test_get_returns_own_settings_and_thresholds(self):
        response = self.client_for(self.other).get(URL)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["alert_phone"], "+4915100000002")
        self.assertEqual(response.data["escalation_alarm_seconds"], 60)
        self.assertEqual(response.data["escalation_sms_seconds"], 120)
        self.assertIn("server_time", response.data)

    def test_patch_updates_only_the_authenticated_restaurant(self):
        response = self.client_for(self.mine).patch(URL, {"alert_phone": "+49 151 2345 6789"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["alert_phone"], "+4915123456789")  # spaces stripped
        self.mine.refresh_from_db()
        self.other.refresh_from_db()
        self.assertEqual(self.mine.alert_phone, "+4915123456789")
        self.assertEqual(self.other.alert_phone, "+4915100000002")

    def test_cannot_target_another_restaurant_via_payload(self):
        # There is no id in the URL; extra fields are ignored, never used
        # to pick a different row.
        self.client_for(self.mine).patch(
            URL, {"alert_phone": "+4915111111111", "id": self.other.id, "name": "Hijacked"}, format="json",
        )
        self.other.refresh_from_db()
        self.assertEqual(self.other.alert_phone, "+4915100000002")
        self.assertEqual(self.other.name, "Other")

    def test_blank_disables(self):
        response = self.client_for(self.other).patch(URL, {"alert_phone": ""}, format="json")
        self.assertEqual(response.status_code, 200)
        self.other.refresh_from_db()
        self.assertEqual(self.other.alert_phone, "")

    def test_rejects_non_e164(self):
        for bad in ("015123456789", "+0123456789", "+49abc1234567", "+12"):
            response = self.client_for(self.mine).patch(URL, {"alert_phone": bad}, format="json")
            self.assertEqual(response.status_code, 400, bad)
        self.mine.refresh_from_db()
        self.assertEqual(self.mine.alert_phone, "")

    def test_requires_dashboard_token(self):
        self.assertIn(APIClient().patch(URL, {"alert_phone": "+4915123456789"}, format="json").status_code, (401, 403))
        bad = APIClient()
        bad.credentials(HTTP_AUTHORIZATION="Bearer not-a-uuid")
        self.assertIn(bad.get(URL).status_code, (401, 403))

    def test_model_validator_runs_in_admin_path(self):
        # Django admin uses full_clean(); the same E.164 validator applies.
        self.mine.alert_phone = "12345"
        with self.assertRaises(ValidationError):
            self.mine.full_clean()
