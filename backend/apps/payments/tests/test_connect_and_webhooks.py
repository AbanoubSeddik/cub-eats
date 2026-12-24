"""Stripe Connect onboarding endpoints and the webhook endpoint.

Webhook requests are signed exactly like Stripe signs them (HMAC-SHA256 of
"<timestamp>.<payload>" in the Stripe-Signature header) and verified by the
real stripe.Webhook.construct_event — only the secret is a test value.
"""

import hashlib
import hmac
import json
import time

from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.orders.models import Order, PaymentStatus
from apps.orders.tests.helpers import LOCMEM_CACHES, make_restaurant
from apps.payments.models import ProcessedStripeEvent

from .fake_stripe import FakeStripe
from .test_online_payment import STRIPE_ON, OnlinePaymentTestBase

SECRET = "whsec_test_secret_for_signing"


def signed(payload, secret=SECRET, timestamp=None):
    timestamp = timestamp or int(time.time())
    signature = hmac.new(secret.encode(), f"{timestamp}.{payload}".encode(), hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={signature}"


def event(event_type, obj, event_id="evt_1", account=None):
    body = {"id": event_id, "object": "event", "type": event_type, "data": {"object": obj}}
    if account:
        body["account"] = account
    return json.dumps(body)


@override_settings(STRIPE_WEBHOOK_SECRET=SECRET, CACHES=LOCMEM_CACHES)
class WebhookTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.restaurant = make_restaurant(stripe_account_id="acct_rest")

    def post(self, payload, signature):
        headers = {"HTTP_STRIPE_SIGNATURE": signature} if signature is not None else {}
        return self.client.generic("POST", reverse("stripe-webhook"), payload, content_type="application/json", **headers)

    def account_updated(self, event_id="evt_1", account_id="acct_rest"):
        return event(
            "account.updated",
            {"id": account_id, "object": "account", "charges_enabled": True, "payouts_enabled": True, "details_submitted": True},
            event_id=event_id, account=account_id,
        )

    def test_account_updated_refreshes_flags(self):
        payload = self.account_updated()
        response = self.post(payload, signed(payload))
        self.assertEqual(response.status_code, 200)
        self.restaurant.refresh_from_db()
        self.assertTrue(self.restaurant.stripe_charges_enabled)
        self.assertTrue(self.restaurant.stripe_payouts_enabled)
        self.assertTrue(self.restaurant.accepts_online_payment)

    def test_unknown_account_changes_nothing(self):
        payload = self.account_updated(account_id="acct_stranger")
        self.assertEqual(self.post(payload, signed(payload)).status_code, 200)
        self.restaurant.refresh_from_db()
        self.assertFalse(self.restaurant.stripe_charges_enabled)

    def test_replay_is_a_noop(self):
        payload = self.account_updated()
        self.assertTrue(self.post(payload, signed(payload)).json()["handled"])
        self.assertFalse(self.post(payload, signed(payload)).json()["handled"])
        self.assertEqual(ProcessedStripeEvent.objects.count(), 1)

    def test_rejects_bad_missing_and_stale_signatures(self):
        payload = self.account_updated()
        self.assertEqual(self.post(payload, signed(payload, secret="whsec_wrong")).status_code, 400)
        self.assertEqual(self.post(payload, None).status_code, 400)
        self.assertEqual(self.post(payload, signed(payload, timestamp=int(time.time()) - 3600)).status_code, 400)
        tampered = payload.replace('"charges_enabled": true', '"charges_enabled": false')
        self.assertEqual(self.post(tampered, signed(payload)).status_code, 400)
        self.restaurant.refresh_from_db()
        self.assertFalse(self.restaurant.stripe_charges_enabled)
        self.assertEqual(ProcessedStripeEvent.objects.count(), 0)

    def test_fails_closed_without_a_real_secret(self):
        payload = self.account_updated()
        for secret in ("", "whsec_placeholder"):
            with self.subTest(secret=secret), override_settings(STRIPE_WEBHOOK_SECRET=secret, STRIPE_CONNECT_WEBHOOK_SECRET=""):
                # Even a request "signed" with that very value is refused.
                self.assertEqual(self.post(payload, signed(payload, secret=secret or "x")).status_code, 400)
        self.restaurant.refresh_from_db()
        self.assertFalse(self.restaurant.stripe_charges_enabled)

    def test_connect_secret_is_also_accepted(self):
        payload = self.account_updated()
        with override_settings(STRIPE_WEBHOOK_SECRET="", STRIPE_CONNECT_WEBHOOK_SECRET="whsec_connect_side"):
            self.assertEqual(self.post(payload, signed(payload, secret="whsec_connect_side")).status_code, 200)

    def test_get_not_allowed(self):
        self.assertEqual(self.client.get(reverse("stripe-webhook")).status_code, 405)


@override_settings(STRIPE_WEBHOOK_SECRET=SECRET, **STRIPE_ON)
class PaymentIntentWebhookTests(OnlinePaymentTestBase):
    def post_event(self, event_type, intent_id, event_id):
        payload = event(event_type, {"id": intent_id, "object": "payment_intent"}, event_id=event_id)
        return self.client.generic(
            "POST", reverse("stripe-webhook"), payload, content_type="application/json", HTTP_STRIPE_SIGNATURE=signed(payload),
        )

    def test_succeeded_reconciles_a_stuck_capture(self):
        order = self.place_pay_now()
        Order.objects.filter(pk=order.pk).update(status="confirmed", payment_status=PaymentStatus.CAPTURE_PENDING)
        self.post_event("payment_intent.succeeded", order.stripe_payment_reference, "evt_s")
        order.refresh_from_db()
        self.assertEqual(order.payment_status, PaymentStatus.CAPTURED)

    def test_canceled_reconciles_a_stuck_release(self):
        order = self.place_pay_now()
        Order.objects.filter(pk=order.pk).update(status="refused", payment_status=PaymentStatus.CANCEL_FAILED)
        self.post_event("payment_intent.canceled", order.stripe_payment_reference, "evt_c")
        order.refresh_from_db()
        self.assertEqual(order.payment_status, PaymentStatus.CANCELLED)

    def test_authorization_cancelled_at_stripe_flags_capture_failed(self):
        order = self.place_pay_now()
        self.post_event("payment_intent.canceled", order.stripe_payment_reference, "evt_x")
        order.refresh_from_db()
        self.assertEqual(order.payment_status, PaymentStatus.CAPTURE_FAILED)

    def test_succeeded_never_downgrades_a_released_order(self):
        order = self.place_pay_now()
        Order.objects.filter(pk=order.pk).update(status="refused", payment_status=PaymentStatus.CANCELLED)
        self.post_event("payment_intent.succeeded", order.stripe_payment_reference, "evt_y")
        order.refresh_from_db()
        self.assertEqual(order.payment_status, PaymentStatus.CANCELLED)


@override_settings(DASHBOARD_APP_BASE_URL="http://localhost:5174", **STRIPE_ON)
class ConnectOnboardingTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.restaurant = make_restaurant()
        self.other = make_restaurant("Other Place", stripe_account_id="acct_other")
        self.headers = {"HTTP_AUTHORIZATION": f"Bearer {self.restaurant.dashboard_token}"}
        self.fake = FakeStripe()
        patcher = self.fake.patch()
        patcher.__enter__()
        self.addCleanup(patcher.__exit__, None, None, None)

    def test_status_starts_disconnected(self):
        data = self.client.get(reverse("dashboard-payments"), **self.headers).data
        self.assertEqual((data["connected"], data["charges_enabled"], data["accepts_online_payment"]), (False, False, False))

    def test_onboarding_creates_one_de_express_account_and_returns_link(self):
        first = self.client.post(reverse("dashboard-payments-onboarding"), **self.headers)
        self.assertEqual(first.status_code, 200)
        self.restaurant.refresh_from_db()
        self.assertTrue(self.restaurant.stripe_account_id.startswith("acct_fake_"))
        self.assertEqual(first.data["url"], f"https://connect.stripe.test/setup/{self.restaurant.stripe_account_id}")
        params = dict(self.fake.calls)["account.create"]
        self.assertEqual((params["type"], params["country"]), ("express", "DE"))
        self.assertTrue(params["capabilities"]["card_payments"]["requested"])
        self.assertTrue(params["capabilities"]["transfers"]["requested"])
        self.assertIn(f"-{self.restaurant.id}", params["idempotency_key"])
        link = [c[1] for c in self.fake.calls if c[0] == "account_link.create"][0]
        self.assertEqual(link["return_url"], "http://localhost:5174/manage?stripe=return")
        self.assertEqual(link["refresh_url"], "http://localhost:5174/manage?stripe=refresh")

        # A second click reuses the account.
        self.client.post(reverse("dashboard-payments-onboarding"), **self.headers)
        self.assertEqual(self.fake.count("account.create"), 1)

    def test_refresh_reads_flags_from_stripe(self):
        self.client.post(reverse("dashboard-payments-onboarding"), **self.headers)
        self.restaurant.refresh_from_db()
        account = self.fake.accounts[self.restaurant.stripe_account_id]
        account.charges_enabled = account.details_submitted = True
        data = self.client.post(reverse("dashboard-payments-refresh"), **self.headers).data
        self.assertTrue(data["charges_enabled"])
        self.assertTrue(data["accepts_online_payment"])
        self.assertFalse(data["payouts_enabled"])

    def test_login_link_only_for_own_account(self):
        self.assertEqual(self.client.post(reverse("dashboard-payments-login"), **self.headers).status_code, 409)
        self.client.post(reverse("dashboard-payments-onboarding"), **self.headers)
        self.restaurant.refresh_from_db()
        response = self.client.post(reverse("dashboard-payments-login"), **self.headers)
        self.assertEqual(response.data["url"], f"https://connect.stripe.test/express/{self.restaurant.stripe_account_id}")
        self.assertNotIn("acct_other", str(self.fake.calls))

    def test_requires_dashboard_token(self):
        for name in ("dashboard-payments-onboarding", "dashboard-payments-login", "dashboard-payments-refresh"):
            self.assertIn(self.client.post(reverse(name)).status_code, (401, 403))
        self.assertEqual(self.fake.calls, [])

    def test_stripe_error_is_a_clean_502(self):
        with override_settings(STRIPE_SECRET_KEY="sk_test_placeholder"):
            response = self.client.post(reverse("dashboard-payments-onboarding"), **self.headers)
        self.assertEqual(response.status_code, 502)
        self.restaurant.refresh_from_db()
        self.assertEqual(self.restaurant.stripe_account_id, "")
