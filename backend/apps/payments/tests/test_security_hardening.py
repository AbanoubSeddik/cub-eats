"""Security hardening: payments & order input (see CLAUDE.md's
"Security hardening: payments & order input").

H3  PaymentIntent creation: student-only, throttled per student + per IP,
    metadata-bound; placement checks the student binding at Stripe.
L6  double submit → idempotent existing order / clean 409, never a 500;
    idempotency keys on every mutating Stripe call.
M1  every order-input bound is a 400 (never a 500), on solo, Pay-now
    intent and group paths, and any failure after authorization releases
    the hold.
M3  referral reward on the referee's first *delivered* order; a consumed
    credit comes back when its order ends refused/cancelled/expired.
M9  no Stripe error text in any API response.
+   webhook edge cases, capture_review, admin action permissions.

Stripe is never called (fake_stripe.FakeStripe).
"""

import json
from unittest import mock

import stripe
from django.contrib.admin.sites import AdminSite
from django.contrib.auth.models import Permission, User
from django.db import IntegrityError
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from apps.orders import services
from apps.orders.admin import OrderAdmin
from apps.orders.models import Order, OrderActor, OrderStatus, PaymentStatus, RefundStatus
from apps.orders.serializers import OrderDashboardSerializer
from apps.orders.tests.helpers import auth, make_student
from apps.payments import throttling
from apps.payments.models import PaymentAttempt, PaymentAttemptOutcome, ProcessedStripeEvent
from apps.restaurants.models import Driver
from apps.students.models import Referral

from .test_connect_and_webhooks import SECRET, event, signed
from .test_online_payment import STRIPE_ON, OnlinePaymentTestBase

LEAK = "SECRET_PROVIDER_TEXT_req_123"
CAMPUS = {"custom_lat": 53.1675, "custom_lng": 8.654}


def assert_no_leak(test, response):
    body = json.dumps(response.data) if hasattr(response, "data") and response.data is not None else ""
    body += response.content.decode(errors="ignore")
    test.assertNotIn(LEAK, body)
    test.assertNotIn("Stripe call failed", body)


# --- H3 ----------------------------------------------------------------------

@override_settings(**STRIPE_ON)
class PaymentIntentCreationHardeningTests(OnlinePaymentTestBase):
    def test_anonymous_cannot_create_intents(self):
        for mode in ("service_fee", "pay_now"):
            response = self.client.post(
                reverse("payment-create-intent"),
                {"mode": mode, "restaurant_id": self.restaurant.id, "items": self.items()}, format="json",
            )
            self.assertIn(response.status_code, (401, 403))
        response = self.client.post(reverse("group-payment-intent", args=["whatever"]), {"mode": "pay_now"}, format="json")
        self.assertIn(response.status_code, (401, 403))
        self.assertEqual(self.fake.count("pi.create"), 0)

    def test_per_student_throttle(self):
        for _ in range(10):
            self.assertEqual(self.create_intent("service_fee").status_code, 200)
        response = self.create_intent("service_fee")
        self.assertEqual(response.status_code, 429)
        self.assertEqual(self.fake.count("pi.create"), 10)
        # Another student is unaffected.
        _, other = make_student("Sam")
        self.assertEqual(self.create_intent("service_fee", token=other).status_code, 200)

    def test_per_ip_throttle_cannot_be_dodged_with_x_forwarded_for(self):
        with mock.patch.object(throttling.PaymentIntentIPThrottle, "rate", "3/hour", create=True):
            statuses = []
            for n in range(5):
                _, token = make_student(f"S{n}")
                statuses.append(self.client.post(
                    reverse("payment-create-intent"), {"mode": "service_fee", "restaurant_id": self.restaurant.id},
                    format="json", HTTP_X_FORWARDED_FOR=f"10.0.0.{n}", **auth(token),
                ).status_code)
        self.assertEqual(statuses, [200, 200, 200, 429, 429])

    def test_group_intent_is_throttled_too(self):
        code = self.client.post(
            reverse("group-create"), {"restaurant_id": self.restaurant.id, "drop_point_id": self.drop_point.id, "items": self.items()},
            format="json", **auth(self.token),
        ).data["code"]
        self.client.post(reverse("group-lock", args=[code]), **auth(self.token))
        statuses = [
            self.client.post(reverse("group-payment-intent", args=[code]), {"mode": "pay_now"}, format="json", **auth(self.token)).status_code
            for _ in range(11)
        ]
        self.assertEqual(statuses[:10], [200] * 10)
        self.assertEqual(statuses[10], 429)

    def test_metadata_binds_student_restaurant_kind_and_cart(self):
        self.create_intent("pay_now", quantity=2)
        metadata = self.fake.calls[0][1]["metadata"]
        self.assertEqual(metadata["cubeats_student_id"], str(self.student.id))
        self.assertEqual(metadata["cubeats_restaurant_id"], str(self.restaurant.id))
        self.assertEqual(metadata["cubeats_kind"], "order_total")
        self.assertEqual(len(metadata["cubeats_cart"]), 16)
        # Same cart → same fingerprint; different quantity → different.
        self.create_intent("pay_now", quantity=2)
        self.create_intent("pay_now", quantity=3)
        prints = [c[1]["metadata"]["cubeats_cart"] for c in self.fake.calls if c[0] == "pi.create"]
        self.assertEqual(prints[0], prints[1])
        self.assertNotEqual(prints[0], prints[2])

    def test_intent_bound_to_another_student_at_stripe_is_rejected_and_released(self):
        intent_id = self.authorized("pay_now")
        self.fake.intents[intent_id].metadata = {**self.fake.intents[intent_id].metadata, "cubeats_student_id": "999999"}
        response = self.place("online", intent_id)
        self.assertEqual(response.status_code, 402)
        self.assertEqual(response.data["code"], "payment_not_confirmed")
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(self.fake.intents[intent_id].status, "canceled")

    def test_other_students_intent_is_a_4xx_and_untouched(self):
        intent_id = self.authorized("service_fee")
        _, other = make_student("Eve")
        response = self.place("cash", intent_id, token=other)
        self.assertEqual(response.status_code, 402)
        self.assertEqual(response.data["code"], "payment_not_found")
        self.assertEqual(self.fake.intents[intent_id].status, "requires_capture")

    def test_idempotency_keys_on_create_capture_cancel_refund(self):
        order = self.place_pay_now()
        self.accept(order)
        refused = Order.objects.get(pk=self.place("cash", self.authorized("service_fee")).data["id"])
        self.client.post(reverse("order-refuse", args=[refused.id]), {"reason": "x"}, format="json", **self.dash)
        order.refresh_from_db()
        services.refund_captured_payment(order)
        names = {name for name, _ in self.fake.idempotency_keys}
        self.assertEqual(names, {"pi.create", "pi.capture", "pi.cancel", "refund.create"})
        create_keys = [k for n, k in self.fake.idempotency_keys if n == "pi.create"]
        self.assertEqual(len(set(create_keys)), len(create_keys))  # one per checkout attempt


# --- L6 ----------------------------------------------------------------------

@override_settings(**STRIPE_ON)
class DoubleSubmitTests(OnlinePaymentTestBase):
    def test_concurrent_double_submit_returns_the_winning_order(self):
        intent_id = self.authorized("pay_now")
        real_place_order = services.place_order

        def other_request_wins(**kwargs):
            real_place_order(**kwargs)  # the concurrent request commits first…
            raise IntegrityError("duplicate key value violates unique constraint")  # …this one loses

        with mock.patch("apps.orders.views.services.place_order", side_effect=other_request_wins):
            response = self.place("online", intent_id)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(response.data["id"], Order.objects.get().id)
        self.assertEqual(self.fake.count("pi.cancel"), 0)

    def test_attempt_claimed_elsewhere_without_order_is_a_clean_409(self):
        intent_id = self.authorized("pay_now")
        with mock.patch("apps.orders.views.services.place_order", side_effect=services.PaymentAttemptUnavailableError):
            response = self.place("online", intent_id)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["code"], "payment_not_open")

    def test_resubmit_of_used_intent_by_another_student_is_409(self):
        order = self.place_pay_now()
        _, other = make_student("Eve")
        response = self.place("online", order.stripe_payment_reference, token=other)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(Order.objects.count(), 1)


# --- M1 ----------------------------------------------------------------------

BAD_LINES = {
    "quantity 0": {"quantity": 0},
    "quantity 21": {"quantity": 21},
    "quantity 2e9": {"quantity": 2_000_000_000},
    "quantity 3e9": {"quantity": 3_000_000_000},
    "notes 201": {"notes": "x" * 201},
    "notes 1MB": {"notes": "x" * 1_000_000},
    "menu_item_id huge": {"menu_item_id": 10**20},
}

BAD_ORDER_FIELDS = {
    "custom_address 256": {**CAMPUS, "custom_address": "a" * 256},
    "lat NaN": {"custom_lat": "NaN", "custom_lng": 8.654},
    "lat Infinity": {"custom_lat": "Infinity", "custom_lng": 8.654},
    "lng -Infinity": {"custom_lat": 53.1675, "custom_lng": "-Infinity"},
    "lat 1e308": {"custom_lat": 1e308, "custom_lng": 8.654},
    "lat 91": {"custom_lat": 91, "custom_lng": 8.654},
    "lng 181": {"custom_lat": 53.1675, "custom_lng": 181},
    "drop_point_id huge": {"drop_point_id": 10**20},
    "restaurant_id huge": {"restaurant_id": 10**20},
    "delivery_slot_id huge": {"delivery_slot_id": 10**20, "scheduled_for": "2030-01-01T12:00:00Z"},
    "payment_intent_id 1000": {"payment_intent_id": "pi_" + "x" * 1000},
}


@override_settings(**STRIPE_ON)
class OrderInputBoundsTests(OnlinePaymentTestBase):
    def setUp(self):
        super().setUp()
        self.client.raise_request_exception = False

    def order_payload(self, intent_id, line=None, **fields):
        payload = {
            "restaurant_id": self.restaurant.id, "drop_point_id": self.drop_point.id, "payment_method": "online",
            "payment_intent_id": intent_id, "items": [{"menu_item_id": self.wrap.id, "quantity": 1, **(line or {})}],
        }
        if "custom_lat" in fields or "custom_lng" in fields:
            payload.pop("drop_point_id")
        payload.update(fields)
        return payload

    def assert_rejected_and_released(self, payload):
        intent_id = payload.get("payment_intent_id")
        response = self.client.post(reverse("order-create"), payload, format="json", **auth(self.token))
        self.assertEqual(response.status_code, 400, getattr(response, "data", response.content[:200]))
        self.assertEqual(Order.objects.count(), 0)
        if intent_id in self.fake.intents:
            self.assertEqual(self.fake.intents[intent_id].status, "canceled")

    def test_each_line_bound_is_400_and_releases_the_hold(self):
        for name, line in BAD_LINES.items():
            with self.subTest(name):
                self.assert_rejected_and_released(self.order_payload(self.authorized("pay_now"), line))

    def test_each_field_bound_is_400_and_releases_the_hold(self):
        for name, fields in BAD_ORDER_FIELDS.items():
            with self.subTest(name):
                intent_id = self.authorized("pay_now")
                payload = self.order_payload(intent_id, **fields)
                self.assert_rejected_and_released(payload)
                # A garbage payment_intent_id isn't ours to release — but
                # the real authorization still is the student's; the sweep
                # covers it. Clean up for the next subtest's throttle-free run.
                PaymentAttempt.objects.filter(outcome=PaymentAttemptOutcome.OPEN).update(outcome=PaymentAttemptOutcome.RELEASED)
            self.fake.calls.clear()
            from django.core.cache import cache

            cache.clear()

    def test_too_many_lines(self):
        payload = self.order_payload(self.authorized("pay_now"))
        payload["items"] = [{"menu_item_id": self.wrap.id, "quantity": 1}] * 51
        self.assert_rejected_and_released(payload)

    def test_raw_json_nan_literal_is_a_400(self):
        body = '{"restaurant_id": %d, "custom_lat": NaN, "custom_lng": 8.6, "payment_method": "cash", "items": []}' % self.restaurant.id
        response = self.client.post(reverse("order-create"), body, content_type="application/json", **auth(self.token))
        self.assertEqual(response.status_code, 400)

    def test_upper_bounds_themselves_are_accepted(self):
        payload = self.order_payload(None, {"quantity": 20, "notes": "n" * 200}, **CAMPUS, custom_address="a" * 255)
        payload["payment_method"] = "cash"
        payload["payment_intent_id"] = self.authorized("service_fee")
        response = self.client.post(reverse("order-create"), payload, format="json", **auth(self.token))
        self.assertEqual(response.status_code, 201, response.data)

    def test_pay_now_intent_rejects_bad_carts_before_any_stripe_call(self):
        for name, line in BAD_LINES.items():
            with self.subTest(name):
                response = self.client.post(
                    reverse("payment-create-intent"),
                    {"mode": "pay_now", "restaurant_id": self.restaurant.id, "items": [{"menu_item_id": self.wrap.id, "quantity": 1, **line}]},
                    format="json", **auth(self.token),
                )
                self.assertEqual(response.status_code, 400)
        response = self.client.post(
            reverse("payment-create-intent"),
            {"mode": "pay_now", "restaurant_id": self.restaurant.id, "items": [{"menu_item_id": self.wrap.id, "quantity": 1}] * 51},
            format="json", **auth(self.token),
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.fake.count("pi.create"), 0)

    def test_crash_while_pricing_or_verifying_releases_the_hold(self):
        for target in ("apps.orders.views.price_cart", "apps.payments.checkout.resolve_payment"):
            with self.subTest(target):
                intent_id = self.authorized("pay_now")
                with mock.patch(target, side_effect=RuntimeError("boom")):
                    with self.assertLogs("apps.orders.views", level="ERROR"):
                        response = self.place("online", intent_id)
                self.assertEqual(response.status_code, 500)
                self.assertEqual(self.fake.intents[intent_id].status, "canceled")
                self.assertEqual(Order.objects.count(), 0)

    def test_crash_while_creating_the_order_releases_the_hold(self):
        intent_id = self.authorized("pay_now")
        with mock.patch("apps.orders.services.OrderItem.objects.bulk_create", side_effect=RuntimeError("db down")):
            with self.assertLogs("apps.orders.views", level="ERROR"):
                response = self.place("online", intent_id)
        self.assertEqual(response.status_code, 500)
        self.assertEqual(self.fake.intents[intent_id].status, "canceled")
        self.assertEqual(Order.objects.count(), 0)


@override_settings(**STRIPE_ON)
class GroupInputBoundsTests(OnlinePaymentTestBase):
    def create(self, **fields):
        payload = {"restaurant_id": self.restaurant.id, "drop_point_id": self.drop_point.id, **fields}
        if "custom_lat" in fields:
            payload.pop("drop_point_id")
        return self.client.post(reverse("group-create"), payload, format="json", **auth(self.token))

    def test_group_create_bounds(self):
        cases = {
            "lat NaN": {"custom_lat": "NaN", "custom_lng": 8.654},
            "lat inf": {"custom_lat": "Infinity", "custom_lng": 8.654},
            "lat 1e308": {"custom_lat": 1e308, "custom_lng": 8.654},
            "address 256": {**CAMPUS, "custom_address": "a" * 256},
            "items 51": {"items": [{"menu_item_id": self.wrap.id, "quantity": 1}] * 51},
            "quantity 3e9": {"items": [{"menu_item_id": self.wrap.id, "quantity": 3_000_000_000}]},
            "notes 201": {"items": [{"menu_item_id": self.wrap.id, "quantity": 1, "notes": "x" * 201}]},
        }
        for name, fields in cases.items():
            with self.subTest(name):
                self.assertEqual(self.create(**fields).status_code, 400)

    def test_group_cart_line_bounds(self):
        code = self.create().data["code"]
        url = reverse("group-items", args=[code])
        for name, line in BAD_LINES.items():
            with self.subTest(name):
                response = self.client.post(url, {"menu_item_id": self.wrap.id, "quantity": 1, **line}, format="json", **auth(self.token))
                self.assertEqual(response.status_code, 400)
        line_id = self.client.post(url, {"menu_item_id": self.wrap.id, "quantity": 1}, format="json", **auth(self.token)).data["lines"][0]["id"]
        detail = reverse("group-item-detail", args=[code, line_id])
        for payload in ({"quantity": 3_000_000_000}, {"quantity": 21}, {"notes": "x" * 201}):
            with self.subTest(payload=list(payload)):
                self.assertEqual(self.client.patch(detail, payload, format="json", **auth(self.token)).status_code, 400)

    def test_group_checkout_bad_payment_intent_id_is_400_not_500(self):
        code = self.create(items=self.items()).data["code"]
        self.client.post(reverse("group-lock", args=[code]), **auth(self.token))
        response = self.client.post(
            reverse("group-checkout", args=[code]), {"payment_method": "cash", "payment_intent_id": "pi_" + "x" * 1000},
            format="json", **auth(self.token),
        )
        self.assertEqual(response.status_code, 400)


# --- M3 ----------------------------------------------------------------------

@override_settings(**STRIPE_ON)
class ReferralFarmingTests(OnlinePaymentTestBase):
    def setUp(self):
        super().setUp()
        self.referrer, _ = make_student("Ref")
        Referral.objects.create(referrer=self.referrer, referee=self.student)
        self.driver = Driver.objects.create(restaurant=self.restaurant, name="Dana")

    def credits(self):
        self.student.refresh_from_db()
        self.referrer.refresh_from_db()
        return self.student.free_service_fee_credits, self.referrer.free_service_fee_credits

    def place_cash(self):
        response = self.place("cash", self.authorized("service_fee"))
        self.assertEqual(response.status_code, 201, response.data)
        return Order.objects.get(pk=response.data["id"])

    def deliver(self, order):
        self.accept(order)
        services.assign_order_to_driver(order_id=order.id, driver_id=self.driver.id, restaurant=self.restaurant)
        services.batch_dispatch(driver_id=self.driver.id, restaurant=self.restaurant)
        services.transition_order_status(order_id=order.id, to_status=OrderStatus.DELIVERED, actor=OrderActor.DRIVER)

    def test_place_then_cancel_grants_nothing(self):
        order = self.place_cash()
        self.assertEqual(self.credits(), (0, 0))
        self.client.post(reverse("order-cancel", args=[order.id]), **auth(self.token))
        self.assertEqual(self.credits(), (0, 0))
        self.assertFalse(Referral.objects.get().reward_granted)

    def test_refused_and_expired_grant_nothing(self):
        refused = self.place_cash()
        services.transition_order_status(order_id=refused.id, to_status=OrderStatus.REFUSED, actor=OrderActor.RESTAURANT)
        expired = self.place_cash()
        services.transition_order_status(order_id=expired.id, to_status=OrderStatus.EXPIRED, actor=OrderActor.SYSTEM)
        self.assertEqual(self.credits(), (0, 0))

    def test_first_delivered_order_grants_one_each_exactly_once(self):
        first = self.place_cash()
        second = self.place_cash()
        self.deliver(first)
        self.assertEqual(self.credits(), (1, 1))
        self.deliver(second)
        self.assertEqual(self.credits(), (1, 1))
        self.assertTrue(Referral.objects.get().reward_granted)

    def test_consumed_credit_is_restored_on_refuse_cancel_expire(self):
        for to_status, actor in (
            (OrderStatus.REFUSED, OrderActor.RESTAURANT),
            (OrderStatus.CANCELLED, OrderActor.STUDENT),
            (OrderStatus.EXPIRED, OrderActor.SYSTEM),
        ):
            with self.subTest(to_status):
                self.student.free_service_fee_credits = 1
                self.student.save()
                response = self.place("cash")  # credit covers the fee, no intent
                self.assertEqual(response.status_code, 201, response.data)
                order = Order.objects.get(pk=response.data["id"])
                self.assertTrue(order.referral_credit_used)
                self.assertEqual(self.credits()[0], 0)
                services.transition_order_status(order_id=order.id, to_status=to_status, actor=actor)
                self.assertEqual(self.credits()[0], 1)
                # Idempotent repeat of the same transition: no second restore.
                services.transition_order_status(order_id=order.id, to_status=to_status, actor=actor)
                self.assertEqual(self.credits()[0], 1)

    def test_credit_covered_pay_now_cancel_releases_hold_and_restores_credit(self):
        self.student.free_service_fee_credits = 1
        self.student.save()
        intent = self.create_intent("pay_now").data
        self.assertEqual(intent["service_fee"], 0)
        self.fake.authorize(intent["payment_intent_id"])
        order = Order.objects.get(pk=self.place("online", intent["payment_intent_id"]).data["id"])
        self.assertEqual(order.application_fee_amount, 0)
        self.client.post(reverse("order-cancel", args=[order.id]), **auth(self.token))
        self.assertEqual(self.fake.intents[intent["payment_intent_id"]].status, "canceled")
        self.assertEqual(self.credits()[0], 1)

    def test_delivered_credit_order_keeps_the_credit_spent(self):
        self.student.free_service_fee_credits = 1
        self.student.save()
        order = Order.objects.get(pk=self.place("cash").data["id"])
        self.deliver(order)
        # Spent (−1), then the referral reward for the first delivery (+1).
        self.assertEqual(self.credits(), (1, 1))


# --- M9 ----------------------------------------------------------------------

@override_settings(**STRIPE_ON)
class NoProviderTextInResponsesTests(OnlinePaymentTestBase):
    def stripe_error(self):
        return stripe.error.InvalidRequestError(f"No such thing: {LEAK}", param="id")

    def test_intent_creation_error_is_generic(self):
        self.fake.fail_create = self.stripe_error()
        with self.assertLogs("apps.payments.stripe_client", level="WARNING"):
            response = self.create_intent("pay_now")
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.data["code"], "payment_provider_error")
        assert_no_leak(self, response)

    def test_verification_error_is_generic(self):
        intent_id = self.authorized("pay_now")
        self.fake.fail_retrieve = self.stripe_error()
        with self.assertLogs("apps.payments", level="WARNING"):
            response = self.place("online", intent_id)
        self.assertEqual(response.status_code, 402)
        assert_no_leak(self, response)

    def test_connect_errors_are_generic(self):
        restaurant = self.restaurant.__class__.objects.create(name="New Place")
        self.fake.fail_account_create = self.stripe_error()
        with self.assertLogs("apps.payments.stripe_client", level="WARNING"):
            response = self.client.post(
                reverse("dashboard-payments-onboarding"), HTTP_AUTHORIZATION=f"Bearer {restaurant.dashboard_token}",
            )
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.data["code"], "payment_provider_error")
        assert_no_leak(self, response)

    def test_capture_failure_reason_stays_admin_only(self):
        order = self.place_pay_now()
        self.fake.fail_capture = True
        with self.assertLogs("apps.orders.services", level="ERROR"):
            response = self.accept(order)
        assert_no_leak(self, response)
        order.refresh_from_db()
        self.assertEqual(order.payment_status, PaymentStatus.CAPTURE_FAILED)
        self.assertTrue(order.payment_failure_reason)  # kept for the admin
        detail = self.client.get(reverse("order-detail", args=[order.id]))
        self.assertNotIn("payment_failure_reason", detail.data)
        self.assertNotIn("payment_failure_reason", OrderDashboardSerializer(order).data)


# --- Webhooks + capture_review + admin ---------------------------------------

@override_settings(STRIPE_WEBHOOK_SECRET=SECRET, **STRIPE_ON)
class WebhookHardeningTests(OnlinePaymentTestBase):
    def post(self, payload):
        return self.client.generic(
            "POST", reverse("stripe-webhook"), payload, content_type="application/json", HTTP_STRIPE_SIGNATURE=signed(payload),
        )

    def intent_event(self, event_type, intent_id, event_id, account=None):
        return self.post(event(event_type, {"id": intent_id, "object": "payment_intent"}, event_id=event_id, account=account))

    def failed_capture_order(self):
        order = self.place_pay_now()
        self.fake.fail_capture = True
        with self.assertLogs("apps.orders.services", level="ERROR"):
            self.accept(order)
        order.refresh_from_db()
        self.assertEqual(order.payment_status, PaymentStatus.CAPTURE_FAILED)
        return order

    def test_late_success_after_capture_failure_is_flagged_for_review_not_captured(self):
        order = self.failed_capture_order()
        with self.assertLogs("apps.payments.webhooks", level="ERROR"):
            self.intent_event("payment_intent.succeeded", order.stripe_payment_reference, "evt_late")
        order.refresh_from_db()
        self.assertEqual(order.payment_status, PaymentStatus.CAPTURE_REVIEW)
        # The door collection that was announced stands.
        self.assertEqual(OrderDashboardSerializer(order).data["amount_to_collect"], "6.50")
        # The admin refunds the online charge.
        services.refund_captured_payment(order)
        order.refresh_from_db()
        self.assertEqual(order.refund_status, RefundStatus.SUCCEEDED)

    def test_success_still_reconciles_a_stuck_capture_pending(self):
        order = self.place_pay_now()
        Order.objects.filter(pk=order.pk).update(status="confirmed", payment_status=PaymentStatus.CAPTURE_PENDING)
        self.intent_event("payment_intent.succeeded", order.stripe_payment_reference, "evt_s")
        order.refresh_from_db()
        self.assertEqual(order.payment_status, PaymentStatus.CAPTURED)

    def test_payment_intent_events_in_a_connected_account_context_are_ignored(self):
        order = self.place_pay_now()
        Order.objects.filter(pk=order.pk).update(status="confirmed", payment_status=PaymentStatus.CAPTURE_PENDING)
        with self.assertLogs("apps.payments.webhooks", level="WARNING"):
            self.intent_event("payment_intent.succeeded", order.stripe_payment_reference, "evt_c", account="acct_rest")
            self.intent_event("payment_intent.canceled", order.stripe_payment_reference, "evt_d", account="acct_rest")
        order.refresh_from_db()
        self.assertEqual(order.payment_status, PaymentStatus.CAPTURE_PENDING)

    def test_unknown_intent_is_ignored(self):
        response = self.intent_event("payment_intent.succeeded", "pi_not_ours", "evt_u")
        self.assertEqual(response.status_code, 200)

    def test_account_updated_rereads_stripe_and_cannot_target_another_restaurant(self):
        other = self.restaurant.__class__.objects.create(name="Other", stripe_account_id="acct_other")
        self.fake.accounts["acct_other"] = mock.Mock(
            get=lambda k, d=None: {"id": "acct_other", "charges_enabled": False, "payouts_enabled": False, "details_submitted": True}.get(k, d),
        )
        # Payload claims charges_enabled, Stripe's current state says no.
        payload = event(
            "account.updated", {"id": "acct_other", "object": "account", "charges_enabled": True, "payouts_enabled": True},
            event_id="evt_a1", account="acct_other",
        )
        self.post(payload)
        other.refresh_from_db()
        self.assertFalse(other.stripe_charges_enabled)
        self.assertTrue(other.stripe_details_submitted)
        # Object/account context mismatch → ignored entirely.
        payload = event(
            "account.updated", {"id": "acct_other", "object": "account", "charges_enabled": True},
            event_id="evt_a2", account="acct_rest",
        )
        with self.assertLogs("apps.payments.webhooks", level="WARNING"):
            self.post(payload)
        self.restaurant.refresh_from_db()
        self.assertTrue(self.restaurant.stripe_charges_enabled)  # untouched

    def test_handler_crash_is_a_bare_500_and_retry_reprocesses(self):
        order = self.place_pay_now()
        Order.objects.filter(pk=order.pk).update(status="confirmed", payment_status=PaymentStatus.CAPTURE_PENDING)
        with mock.patch("apps.payments.webhooks._update_order", side_effect=RuntimeError(LEAK)):
            with self.assertLogs("apps.payments.views", level="ERROR"):
                response = self.intent_event("payment_intent.succeeded", order.stripe_payment_reference, "evt_r")
        self.assertEqual(response.status_code, 500)
        self.assertNotIn(LEAK, response.content.decode())
        self.assertFalse(ProcessedStripeEvent.objects.filter(event_id="evt_r").exists())
        self.intent_event("payment_intent.succeeded", order.stripe_payment_reference, "evt_r")
        order.refresh_from_db()
        self.assertEqual(order.payment_status, PaymentStatus.CAPTURED)

    def test_malformed_body_is_400(self):
        payload = "{not json"
        response = self.post(payload)
        self.assertEqual(response.status_code, 400)


class AdminActionPermissionTests(TestCase):
    def actions_for(self, user):
        request = RequestFactory().get("/admin/orders/order/")
        request.user = user
        return set(OrderAdmin(Order, AdminSite()).get_actions(request))

    def test_view_only_staff_gets_no_money_actions(self):
        viewer = User.objects.create_user("viewer", is_staff=True)
        viewer.user_permissions.add(Permission.objects.get(codename="view_order"))
        self.assertFalse({"retry_capture", "refund_online_payment"} & self.actions_for(viewer))

    def test_change_staff_can_retry_but_not_refund(self):
        editor = User.objects.create_user("editor", is_staff=True)
        editor.user_permissions.add(*Permission.objects.filter(codename__in=["view_order", "change_order"]))
        actions = self.actions_for(editor)
        self.assertIn("retry_capture", actions)
        self.assertNotIn("refund_online_payment", actions)

    def test_superuser_can_refund(self):
        admin_user = User.objects.create_superuser("root", password="x")
        self.assertIn("refund_online_payment", self.actions_for(admin_user))
