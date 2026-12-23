"""Online payment: authorize at checkout, capture on acceptance, release
otherwise — for both the service-fee-only intent (cash/card on delivery)
and the Stripe Connect "Pay now" destination charge.

Stripe is never called: fake_stripe.FakeStripe replaces the SDK's class
methods, so stripe_client, checkout, services and views all run for real.
A non-placeholder key is set per class so stripe_client doesn't fail fast.
"""

import datetime
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.groups.models import GroupOrder
from apps.orders import services
from apps.orders.models import Order, OrderActor, OrderStatus, PaymentMethod, PaymentStatus, RefundStatus
from apps.orders.reports import build_daily_report, today_in_report_timezone
from apps.orders.tests.helpers import LOCMEM_CACHES, auth, make_drop_point, make_menu_item, make_restaurant, make_student
from apps.payments import stripe_client
from apps.payments.checkout import release_abandoned_authorizations
from apps.payments.models import PaymentAttempt, PaymentAttemptOutcome
from apps.restaurants.models import Deal, DiscountType, Driver

from .fake_stripe import FakeIntent, FakeStripe

IN_MEMORY_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
STRIPE_ON = dict(STRIPE_SECRET_KEY="sk_test_fake_for_tests", CACHES=LOCMEM_CACHES, CHANNEL_LAYERS=IN_MEMORY_LAYERS)


class OnlinePaymentTestBase(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.restaurant = make_restaurant(stripe_account_id="acct_rest", stripe_charges_enabled=True)
        self.wrap = make_menu_item(self.restaurant, price="6.50")
        self.drop_point = make_drop_point()
        self.student, self.token = make_student()
        self.fake = FakeStripe()
        patcher = self.fake.patch()
        patcher.__enter__()
        self.addCleanup(patcher.__exit__, None, None, None)
        self.dash = {"HTTP_AUTHORIZATION": f"Bearer {self.restaurant.dashboard_token}"}

    def items(self, quantity=1):
        return [{"menu_item_id": self.wrap.id, "quantity": quantity}]

    def create_intent(self, mode, quantity=1, token=None):
        payload = {"mode": mode, "restaurant_id": self.restaurant.id}
        if mode == "pay_now":
            payload["items"] = self.items(quantity)
        return self.client.post(reverse("payment-create-intent"), payload, format="json", **auth(token or self.token))

    def place(self, method, payment_intent_id=None, quantity=1, token=None, **extra):
        payload = {
            "restaurant_id": self.restaurant.id, "drop_point_id": self.drop_point.id, "payment_method": method,
            "payment_intent_id": payment_intent_id, "items": self.items(quantity), **extra,
        }
        return self.client.post(reverse("order-create"), payload, format="json", **auth(token or self.token))

    def authorized(self, mode, quantity=1):
        response = self.create_intent(mode, quantity)
        self.assertEqual(response.status_code, 200, response.data)
        self.fake.authorize(response.data["payment_intent_id"])
        return response.data["payment_intent_id"]

    def place_pay_now(self, quantity=1):
        intent_id = self.authorized("pay_now", quantity)
        response = self.place("online", intent_id, quantity)
        self.assertEqual(response.status_code, 201, response.data)
        return Order.objects.get(pk=response.data["id"])

    def accept(self, order):
        return self.client.post(reverse("order-accept", args=[order.id]), **self.dash)


@override_settings(**STRIPE_ON)
class PaymentIntentCreationTests(OnlinePaymentTestBase):
    def test_pay_now_is_a_manual_capture_destination_charge_for_food_net_plus_fee(self):
        response = self.create_intent("pay_now", quantity=2)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual((response.data["amount"], response.data["food_net"], response.data["service_fee"]), (1375, 1300, 75))
        params = self.fake.calls[0][1]
        self.assertEqual(params["amount"], 1375)
        self.assertEqual(params["capture_method"], "manual")
        self.assertEqual(params["on_behalf_of"], "acct_rest")
        self.assertEqual(params["transfer_data"], {"destination": "acct_rest"})
        self.assertEqual(params["application_fee_amount"], 75)
        attempt = PaymentAttempt.objects.get()
        self.assertEqual((attempt.kind, attempt.amount_cents, attempt.student, attempt.outcome), ("order_total", 1375, self.student, "open"))

    def test_pay_now_amount_applies_the_active_deal(self):
        now = timezone.now()
        Deal.objects.create(
            restaurant=self.restaurant, title="10% off", discount_type=DiscountType.PERCENTAGE, discount_value=10,
            starts_at=now - datetime.timedelta(hours=1), ends_at=now + datetime.timedelta(hours=1),
        )
        response = self.create_intent("pay_now", quantity=2)  # 13.00 − 1.30 = 11.70 + 0.75
        self.assertEqual(response.data["amount"], 1245)

    def test_service_fee_intent_is_manual_capture_platform_only(self):
        response = self.create_intent("service_fee")
        self.assertEqual(response.status_code, 200)
        params = self.fake.calls[0][1]
        self.assertEqual((params["amount"], params["capture_method"]), (75, "manual"))
        self.assertNotIn("on_behalf_of", params)
        self.assertNotIn("transfer_data", params)

    def test_service_fee_is_identical_for_every_method(self):
        fee_intent = self.create_intent("service_fee").data
        pay_now = self.create_intent("pay_now").data
        self.assertEqual(fee_intent["service_fee"], pay_now["service_fee"])
        self.assertEqual(pay_now["amount"] - pay_now["food_net"], fee_intent["amount"])
        cash = self.place("cash", self.authorized("service_fee")).data
        card = self.place("card", self.authorized("service_fee")).data
        online = self.place("online", self.authorized("pay_now")).data
        self.assertEqual({cash["service_fee_amount"], card["service_fee_amount"], online["service_fee_amount"]}, {"0.75"})

    def test_pay_now_refused_when_restaurant_charges_not_enabled(self):
        self.restaurant.stripe_charges_enabled = False
        self.restaurant.save()
        response = self.create_intent("pay_now")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.fake.count("pi.create"), 0)
        public = self.client.get(reverse("restaurant-menu", args=[self.restaurant.id])).data
        self.assertFalse(public["accepts_online_payment"])

    def test_requires_student_auth(self):
        response = self.client.post(reverse("payment-create-intent"), {"restaurant_id": self.restaurant.id}, format="json")
        self.assertIn(response.status_code, (401, 403))

    def test_pay_now_needs_items_and_validates_them(self):
        no_items = self.client.post(reverse("payment-create-intent"), {"mode": "pay_now", "restaurant_id": self.restaurant.id}, format="json", **auth(self.token))
        self.assertEqual(no_items.status_code, 400)
        other = make_menu_item(make_restaurant("Other"), name="Pizza")
        foreign = self.client.post(
            reverse("payment-create-intent"),
            {"mode": "pay_now", "restaurant_id": self.restaurant.id, "items": [{"menu_item_id": other.id, "quantity": 1}]},
            format="json", **auth(self.token),
        )
        self.assertEqual(foreign.status_code, 400)
        self.assertEqual(self.fake.count("pi.create"), 0)

    def test_placeholder_key_fails_fast_without_network(self):
        with override_settings(STRIPE_SECRET_KEY="sk_test_placeholder"):
            response = self.create_intent("service_fee")
        self.assertEqual(response.status_code, 502)
        self.assertEqual(self.fake.count("pi.create"), 0)


@override_settings(**STRIPE_ON)
class VerificationTests(OnlinePaymentTestBase):
    """stripe_client.verify_authorized_intent checks every field that
    matters, and placement rejects (and releases) anything that doesn't
    match the order."""

    def intent(self, **overrides):
        fields = dict(
            id="pi_x", status="requires_capture", capture_method="manual", amount=725, currency="eur",
            on_behalf_of="acct_rest", transfer_data={"destination": "acct_rest"}, application_fee_amount=75,
        )
        fields.update(overrides)
        self.fake.intents["pi_x"] = FakeIntent(**fields)

    def verify(self):
        return stripe_client.verify_authorized_intent("pi_x", amount_cents=725, application_fee_cents=75, connected_account_id="acct_rest")

    def test_accepts_exact_match(self):
        self.intent()
        self.assertEqual(self.verify().id, "pi_x")

    def test_rejects_each_mismatch(self):
        for overrides in [
            {"amount": 724},
            {"currency": "usd"},
            {"status": "succeeded"},
            {"status": "requires_payment_method"},
            {"capture_method": "automatic"},
            {"transfer_data": {"destination": "acct_other"}},
            {"on_behalf_of": "acct_other"},
            {"on_behalf_of": None},
            {"application_fee_amount": 0},
        ]:
            with self.subTest(**{k: str(v) for k, v in overrides.items()}):
                self.intent(**overrides)
                with self.assertRaises(stripe_client.PaymentNotConfirmedError):
                    self.verify()

    def test_fee_only_intent_must_not_have_a_destination(self):
        self.intent(amount=75)
        with self.assertRaises(stripe_client.PaymentNotConfirmedError):
            stripe_client.verify_authorized_intent("pi_x", amount_cents=75)

    def test_fee_only_intent_cannot_pay_for_a_pay_now_order(self):
        intent_id = self.authorized("service_fee")
        response = self.place("online", intent_id)
        self.assertEqual(response.status_code, 402)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(self.fake.intents[intent_id].status, "canceled")  # released

    def test_unauthorized_intent_rejected_and_released(self):
        response = self.create_intent("pay_now")  # never confirmed client-side
        placed = self.place("online", response.data["payment_intent_id"])
        self.assertEqual(placed.status_code, 402)
        self.assertEqual(Order.objects.count(), 0)

    def test_price_changed_since_authorization_is_rejected_and_released(self):
        intent_id = self.authorized("pay_now")
        self.wrap.price = Decimal("7.00")
        self.wrap.save()
        response = self.place("online", intent_id)
        self.assertEqual(response.status_code, 402)
        self.assertIn("nothing was charged", response.data["detail"])
        self.assertEqual(self.fake.intents[intent_id].status, "canceled")

    def test_destination_tampered_at_stripe_is_rejected(self):
        intent_id = self.authorized("pay_now")
        self.fake.intents[intent_id].transfer_data = {"destination": "acct_evil"}
        self.assertEqual(self.place("online", intent_id).status_code, 402)
        self.assertEqual(Order.objects.count(), 0)

    def test_another_students_intent_is_rejected_and_left_alone(self):
        intent_id = self.authorized("pay_now")
        _, other_token = make_student("Eve")
        response = self.place("online", intent_id, token=other_token)
        self.assertEqual(response.status_code, 402)
        self.assertEqual(self.fake.intents[intent_id].status, "requires_capture")  # not cancelled

    def test_replay_is_rejected_without_touching_the_used_intent(self):
        # Same student re-submitting: idempotent — their existing order back
        # (security hardening L6), never a second order, intent untouched.
        order = self.place_pay_now()
        replay = self.place("online", order.stripe_payment_reference)
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.data["id"], order.id)
        self.assertEqual(self.fake.count("pi.cancel"), 0)
        self.assertEqual(Order.objects.count(), 1)

    def test_pay_now_rejected_server_side_when_charges_disabled_after_authorization(self):
        intent_id = self.authorized("pay_now")
        self.restaurant.stripe_charges_enabled = False
        self.restaurant.save()
        response = self.place("online", intent_id)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(self.fake.intents[intent_id].status, "canceled")


@override_settings(**STRIPE_ON)
class OrderCreationFailureTests(OnlinePaymentTestBase):
    def test_invalid_cart_after_authorization_releases_the_intent(self):
        intent_id = self.authorized("pay_now")
        self.wrap.is_available = False
        self.wrap.save()
        response = self.place("online", intent_id)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.fake.intents[intent_id].status, "canceled")
        self.assertEqual(PaymentAttempt.objects.get().outcome, PaymentAttemptOutcome.RELEASED)

    def test_error_inside_place_order_releases_the_intent(self):
        intent_id = self.authorized("service_fee")
        with mock.patch("apps.orders.services.OrderItem.objects.bulk_create", side_effect=RuntimeError("db down")):
            with self.assertRaises(RuntimeError):
                self.place("cash", intent_id)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(self.fake.intents[intent_id].status, "canceled")

    def test_credit_race_releases_the_intent(self):
        self.student.free_service_fee_credits = 1
        self.student.save()
        intent_id = self.authorized("pay_now")  # priced with the credit: food only
        with mock.patch("apps.orders.services.Student.objects.select_for_update") as locked:
            locked.return_value.get.return_value = mock.Mock(free_service_fee_credits=0)
            response = self.place("online", intent_id)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.fake.intents[intent_id].status, "canceled")

    def test_abandoned_authorization_is_released_by_the_sweep(self):
        intent_id = self.authorized("pay_now")
        self.assertEqual(release_abandoned_authorizations(), 0)  # too fresh
        later = timezone.now() + datetime.timedelta(minutes=16)
        self.assertEqual(release_abandoned_authorizations(now=later), 1)
        self.assertEqual(self.fake.intents[intent_id].status, "canceled")
        # The student comes back afterwards: the released intent can't be used.
        self.assertEqual(self.place("online", intent_id).status_code, 402)

    def test_sweep_never_touches_an_intent_an_order_used(self):
        order = self.place_pay_now()
        later = timezone.now() + datetime.timedelta(minutes=16)
        self.assertEqual(release_abandoned_authorizations(now=later), 0)
        self.assertEqual(self.fake.intents[order.stripe_payment_reference].status, "requires_capture")


@override_settings(**STRIPE_ON)
class CaptureAndReleaseTests(OnlinePaymentTestBase):
    def test_pay_now_order_snapshot(self):
        order = self.place_pay_now(quantity=2)
        self.assertEqual(order.payment_method, PaymentMethod.ONLINE)
        self.assertEqual(order.payment_status, PaymentStatus.AUTHORIZED)
        self.assertEqual((order.online_amount, order.application_fee_amount, order.service_fee_amount), (Decimal("13.75"), Decimal("0.75"), Decimal("0.75")))
        self.assertEqual(order.stripe_connected_account_id, "acct_rest")
        self.assertEqual(PaymentAttempt.objects.get().outcome, PaymentAttemptOutcome.USED)
        self.assertEqual(self.fake.count("pi.capture"), 0)  # nothing taken before acceptance

    def test_capture_on_accept(self):
        order = self.place_pay_now()
        response = self.accept(order)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["payment_status"], "captured")
        self.assertEqual(response.data["amount_to_collect"], "0.00")
        order.refresh_from_db()
        self.assertEqual(order.payment_status, PaymentStatus.CAPTURED)
        self.assertIsNotNone(order.payment_captured_at)
        self.assertEqual(self.fake.intents[order.stripe_payment_reference].status, "succeeded")

    def test_double_accept_captures_once(self):
        order = self.place_pay_now()
        self.accept(order)
        self.accept(order)
        self.assertEqual(self.fake.count("pi.capture"), 1)

    def test_service_fee_intent_is_also_captured_on_accept(self):
        response = self.place("cash", self.authorized("service_fee"))
        order = Order.objects.get(pk=response.data["id"])
        self.assertEqual(order.payment_status, PaymentStatus.AUTHORIZED)
        self.accept(order)
        order.refresh_from_db()
        self.assertEqual(order.payment_status, PaymentStatus.CAPTURED)

    def test_cancel_on_refuse(self):
        order = self.place_pay_now()
        response = self.client.post(reverse("order-refuse", args=[order.id]), {"reason": "Closed"}, format="json", **self.dash)
        self.assertEqual(response.status_code, 200)
        order.refresh_from_db()
        self.assertEqual((order.status, order.payment_status, order.refund_status), ("refused", "cancelled", "not_applicable"))
        self.assertEqual(self.fake.intents[order.stripe_payment_reference].status, "canceled")
        self.assertEqual(self.fake.count("refund.create"), 0)
        self.assertEqual(self.fake.count("pi.capture"), 0)

    def test_cancel_on_student_cancel(self):
        order = self.place_pay_now()
        response = self.client.post(reverse("order-cancel", args=[order.id]), **auth(self.token))
        self.assertEqual(response.data["payment_status"], "cancelled")

    def test_cancel_on_expiry(self):
        order = self.place_pay_now()
        Order.objects.filter(pk=order.pk).update(placed_at=timezone.now() - datetime.timedelta(hours=1))
        self.assertEqual(services.expire_stale_orders(), 1)
        order.refresh_from_db()
        self.assertEqual((order.status, order.payment_status), ("expired", "cancelled"))

    def test_release_failure_is_recorded_not_raised(self):
        order = self.place_pay_now()
        self.fake.fail_cancel = True
        with self.assertLogs("apps.orders.services", level="ERROR"):
            services.transition_order_status(order_id=order.id, to_status=OrderStatus.REFUSED, actor=OrderActor.RESTAURANT)
        order.refresh_from_db()
        self.assertEqual((order.status, order.payment_status), ("refused", "cancel_failed"))

    def test_capture_failure_keeps_order_confirmed_and_flags_it(self):
        order = self.place_pay_now()
        self.fake.fail_capture = True
        with self.assertLogs("apps.orders.services", level="ERROR"):
            response = self.accept(order)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "confirmed")
        self.assertEqual(response.data["payment_status"], "capture_failed")
        # The restaurant collects the food net at the door instead.
        self.assertEqual(response.data["amount_to_collect"], "6.50")
        order.refresh_from_db()
        self.assertIn("could not be captured", order.payment_failure_reason)

        # Admin retry succeeds while still confirmed…
        self.fake.fail_capture = False
        services.retry_capture(order)
        self.assertEqual(order.payment_status, PaymentStatus.CAPTURED)

    def test_retry_capture_refused_once_out_for_delivery(self):
        order = self.place_pay_now()
        self.fake.fail_capture = True
        with self.assertLogs("apps.orders.services", level="ERROR"):
            self.accept(order)
        services.transition_order_status(order_id=order.id, to_status=OrderStatus.OUT_FOR_DELIVERY, actor=OrderActor.RESTAURANT)
        order.refresh_from_db()
        with self.assertRaises(services.PaymentActionError):
            services.retry_capture(order)

    def test_capture_that_actually_succeeded_is_not_reported_as_failed(self):
        order = self.place_pay_now()
        intent = self.fake.intents[order.stripe_payment_reference]

        def captured_but_errored(intent_id, **kw):
            intent.status = "succeeded"
            raise stripe_client.stripe.error.APIConnectionError("timeout")

        self.fake.pi_capture = captured_but_errored
        with mock.patch.object(stripe_client.stripe.PaymentIntent, "capture", side_effect=captured_but_errored):
            self.accept(order)
        order.refresh_from_db()
        self.assertEqual(order.payment_status, PaymentStatus.CAPTURED)

    def test_manual_refund_after_capture_reverses_transfer_and_fee(self):
        order = self.place_pay_now()
        self.accept(order)
        order.refresh_from_db()
        services.refund_captured_payment(order)
        self.assertEqual(order.refund_status, RefundStatus.SUCCEEDED)
        refund = self.fake.refunds[0]
        self.assertEqual(refund.payment_intent, order.stripe_payment_reference)
        self.assertTrue(refund.reverse_transfer)
        self.assertTrue(refund.refund_application_fee)
        with self.assertRaises(services.PaymentActionError):
            services.refund_captured_payment(order)  # not twice

    def test_legacy_captured_fee_is_still_refunded_on_refusal(self):
        response = self.place("cash", self.authorized("service_fee"))
        order = Order.objects.get(pk=response.data["id"])
        Order.objects.filter(pk=order.pk).update(payment_status=PaymentStatus.CAPTURED)  # as backfilled
        services.transition_order_status(order_id=order.id, to_status=OrderStatus.REFUSED, actor=OrderActor.RESTAURANT)
        order.refresh_from_db()
        self.assertEqual(order.refund_status, RefundStatus.SUCCEEDED)
        self.assertFalse(hasattr(self.fake.refunds[0], "reverse_transfer"))

    def test_driver_sees_nothing_to_collect_for_paid_order(self):
        order = self.place_pay_now()
        self.accept(order)
        driver = Driver.objects.create(restaurant=self.restaurant, name="Dana")
        services.assign_order_to_driver(order_id=order.id, driver_id=driver.id, restaurant=self.restaurant)
        services.batch_dispatch(driver_id=driver.id, restaurant=self.restaurant)
        data = self.client.get(reverse("driver-my-orders"), HTTP_AUTHORIZATION=f"Bearer {driver.token}").data
        self.assertEqual((data[0]["payment_method"], data[0]["payment_status"], data[0]["amount_to_collect"]), ("online", "captured", "0.00"))

    def test_source_is_persisted_and_unknown_values_dropped(self):
        wa = self.place("cash", self.authorized("service_fee"), source="wa").data
        junk = self.place("cash", self.authorized("service_fee"), source="<script>").data
        self.assertEqual(Order.objects.get(pk=wa["id"]).source, "wa")
        self.assertEqual(Order.objects.get(pk=junk["id"]).source, "")


@override_settings(**STRIPE_ON)
class ReferralCreditTests(OnlinePaymentTestBase):
    def setUp(self):
        super().setUp()
        self.student.free_service_fee_credits = 1
        self.student.save()

    def test_cash_with_credit_needs_no_intent(self):
        self.assertEqual(self.create_intent("service_fee").status_code, 400)
        response = self.place("cash")
        self.assertEqual(response.status_code, 201, response.data)
        order = Order.objects.get()
        self.assertEqual((order.service_fee_amount, order.payment_status), (Decimal("0"), PaymentStatus.NOT_APPLICABLE))
        self.student.refresh_from_db()
        self.assertEqual(self.student.free_service_fee_credits, 0)

    def test_pay_now_with_credit_charges_food_only_and_consumes_the_credit(self):
        response = self.create_intent("pay_now")
        self.assertEqual((response.data["amount"], response.data["service_fee"]), (650, 0))
        self.assertNotIn("application_fee_amount", self.fake.calls[0][1])
        self.fake.authorize(response.data["payment_intent_id"])
        placed = self.place("online", response.data["payment_intent_id"])
        self.assertEqual(placed.status_code, 201, placed.data)
        order = Order.objects.get()
        self.assertEqual((order.online_amount, order.application_fee_amount, order.service_fee_amount), (Decimal("6.50"), Decimal("0.00"), Decimal("0.00")))
        self.student.refresh_from_db()
        self.assertEqual(self.student.free_service_fee_credits, 0)

    def test_credit_spent_elsewhere_invalidates_a_credit_priced_intent(self):
        intent_id = self.authorized("pay_now")
        self.student.free_service_fee_credits = 0
        self.student.save()
        response = self.place("online", intent_id)
        self.assertEqual(response.status_code, 402)
        self.assertEqual(self.fake.intents[intent_id].status, "canceled")


@override_settings(**STRIPE_ON)
class ReportTests(OnlinePaymentTestBase):
    def deliver(self, order, driver):
        services.assign_order_to_driver(order_id=order.id, driver_id=driver.id, restaurant=self.restaurant)
        services.batch_dispatch(driver_id=driver.id, restaurant=self.restaurant)
        services.transition_order_status(order_id=order.id, to_status=OrderStatus.DELIVERED, actor=OrderActor.DRIVER)

    def test_pay_now_is_its_own_row_and_not_cash_to_collect(self):
        driver = Driver.objects.create(restaurant=self.restaurant, name="Dana")
        paid = self.place_pay_now(quantity=2)
        self.accept(paid)
        self.deliver(paid, driver)
        cash = Order.objects.get(pk=self.place("cash", self.authorized("service_fee")).data["id"])
        self.accept(cash)
        self.deliver(cash, driver)
        failed = self.place_pay_now()
        self.fake.fail_capture = True
        with self.assertLogs("apps.orders.services", level="ERROR"):
            self.accept(failed)
        self.deliver(failed, driver)

        report = build_daily_report(self.restaurant, today_in_report_timezone())
        rows = {m["method"]: m for m in report["payment_methods"]}
        self.assertEqual((rows["online"]["orders"], rows["online"]["net"]), (1, "13.00"))
        self.assertFalse(rows["online"]["collected_on_delivery"])
        self.assertEqual((rows["cash"]["net"], rows["online_capture_failed"]["net"]), ("6.50", "6.50"))
        self.assertTrue(rows["online_capture_failed"]["collected_on_delivery"])
        self.assertEqual(report["drivers"][0]["cash_to_collect"], "6.50")
        self.assertEqual(report["money"]["net"], "26.00")


@override_settings(**STRIPE_ON)
class GroupPayNowTests(OnlinePaymentTestBase):
    def setUp(self):
        super().setUp()
        self.friend, self.friend_token = make_student("Sam")
        response = self.client.post(
            reverse("group-create"),
            {"restaurant_id": self.restaurant.id, "drop_point_id": self.drop_point.id, "items": self.items(1)},
            format="json", **auth(self.token),
        )
        self.code = response.data["code"]
        self.client.post(reverse("group-join", args=[self.code]), **auth(self.friend_token))
        self.client.post(reverse("group-items", args=[self.code]), {"menu_item_id": self.wrap.id, "quantity": 2}, format="json", **auth(self.friend_token))
        self.client.post(reverse("group-lock", args=[self.code]), **auth(self.token))

    def group_intent(self, mode="pay_now", token=None):
        return self.client.post(reverse("group-payment-intent", args=[self.code]), {"mode": mode}, format="json", **auth(token or self.token))

    def checkout(self, intent_id, method="online"):
        return self.client.post(
            reverse("group-checkout", args=[self.code]), {"payment_method": method, "payment_intent_id": intent_id},
            format="json", **auth(self.token),
        )

    def test_host_pays_the_whole_group_order_online(self):
        intent = self.group_intent().data
        self.assertEqual(intent["amount"], 3 * 650 + 75)  # everyone's food + one fee
        self.fake.authorize(intent["payment_intent_id"])
        response = self.checkout(intent["payment_intent_id"])
        self.assertEqual(response.status_code, 201, response.data)
        order = Order.objects.get()
        self.assertEqual((order.payment_method, order.online_amount), ("online", Decimal("20.25")))
        self.assertEqual(GroupOrder.objects.get().status, "checked_out")
        self.accept(order)
        order.refresh_from_db()
        self.assertEqual(order.payment_status, PaymentStatus.CAPTURED)

    def test_only_host_can_start_payment(self):
        self.assertEqual(self.group_intent(token=self.friend_token).status_code, 403)

    def test_solo_intent_cannot_pay_for_the_group(self):
        solo = self.create_intent("pay_now", quantity=3)
        self.fake.authorize(solo.data["payment_intent_id"])
        response = self.checkout(solo.data["payment_intent_id"])
        self.assertEqual(response.status_code, 402)
        self.assertEqual(Order.objects.count(), 0)

    def test_group_checkout_failure_releases_authorization(self):
        intent = self.group_intent().data
        self.fake.authorize(intent["payment_intent_id"])
        self.wrap.is_available = False
        self.wrap.save()
        self.assertEqual(self.checkout(intent["payment_intent_id"]).status_code, 400)
        self.assertEqual(self.fake.intents[intent["payment_intent_id"]].status, "canceled")

    def test_group_on_delivery_still_pays_fee_only(self):
        intent = self.group_intent("service_fee").data
        self.assertEqual(intent["amount"], 75)
        self.fake.authorize(intent["payment_intent_id"])
        self.assertEqual(self.checkout(intent["payment_intent_id"], method="cash").status_code, 201)
