"""Tests for missed-order escalation (SMS half) — see CLAUDE.md's
"Missed-order escalation" section and services.escalate_unaccepted_orders.

Twilio is never called: every test patches either sms_client.send_sms (to
observe what the sweep asks for) or the Twilio Client class itself (to
exercise sms_client's own configured/unconfigured branches)."""

from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.locations.models import College, DropPoint
from apps.restaurants.models import Restaurant
from apps.students.models import Student

from .. import scheduler, services, sms_client
from ..checks import check_escalation_timing
from ..models import Order, OrderActor, OrderStatus

ALERT_PHONE = "+4915100000001"


def make_order(restaurant, student, drop_point, *, age_seconds, status=OrderStatus.PLACED):
    order = Order.objects.create(
        student=student,
        restaurant=restaurant,
        drop_point=drop_point,
        payment_method="cash",
        service_fee_amount=Decimal("0.75"),
    )
    # placed_at is auto_now_add, so backdate it with a queryset update.
    Order.objects.filter(pk=order.pk).update(
        placed_at=timezone.now() - timedelta(seconds=age_seconds), status=status,
    )
    order.refresh_from_db()
    return order


@override_settings(ESCALATION_SMS_SECONDS=120, ESCALATION_ALARM_SECONDS=60, ORDER_EXPIRY_MINUTES=8)
class EscalateUnacceptedOrdersTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        college = College.objects.create(name="Test College", mascot="Owl", primary_color="#000000")
        cls.drop_point = DropPoint.objects.create(college=college, lat=Decimal("53.1"), lng=Decimal("8.6"))
        cls.restaurant = Restaurant.objects.create(name="Alarmed Kebab", alert_phone=ALERT_PHONE)
        cls.silent_restaurant = Restaurant.objects.create(name="No Phone Pizza")
        cls.student = Student.objects.create(phone_number="+4915199999999")

    def order(self, **kwargs):
        restaurant = kwargs.pop("restaurant", self.restaurant)
        return make_order(restaurant, self.student, self.drop_point, **kwargs)

    @mock.patch("apps.orders.services.sms_client.send_sms", return_value=True)
    def test_sends_once_after_threshold(self, send_sms):
        order = self.order(age_seconds=130)

        self.assertEqual(services.escalate_unaccepted_orders(), 1)
        send_sms.assert_called_once()
        to, body = send_sms.call_args.args
        self.assertEqual(to, ALERT_PHONE)
        self.assertIn(f"#{order.order_number}", body)
        self.assertIn("2 min", body)
        order.refresh_from_db()
        self.assertIsNotNone(order.escalation_sms_sent_at)

        # Second (and third) sweep: already escalated, nothing more sent.
        self.assertEqual(services.escalate_unaccepted_orders(), 0)
        services.escalate_unaccepted_orders()
        send_sms.assert_called_once()

    @mock.patch("apps.orders.services.sms_client.send_sms", return_value=True)
    def test_not_sent_before_threshold(self, send_sms):
        order = self.order(age_seconds=100)
        self.assertEqual(services.escalate_unaccepted_orders(), 0)
        send_sms.assert_not_called()
        order.refresh_from_db()
        self.assertIsNone(order.escalation_sms_sent_at)

    @mock.patch("apps.orders.services.sms_client.send_sms", return_value=True)
    def test_not_sent_for_accepted_order(self, send_sms):
        order = self.order(age_seconds=130)
        services.transition_order_status(order_id=order.id, to_status=OrderStatus.CONFIRMED, actor=OrderActor.RESTAURANT)
        self.assertEqual(services.escalate_unaccepted_orders(), 0)
        send_sms.assert_not_called()

    @mock.patch("apps.orders.services.sms_client.send_sms", return_value=True)
    def test_not_sent_for_refused_order(self, send_sms):
        # No stripe_payment_reference on the fixture, so no refund attempt.
        order = self.order(age_seconds=130)
        services.transition_order_status(
            order_id=order.id, to_status=OrderStatus.REFUSED, actor=OrderActor.RESTAURANT, reason="Closed",
        )
        self.assertEqual(services.escalate_unaccepted_orders(), 0)
        send_sms.assert_not_called()

    @mock.patch("apps.orders.services.sms_client.send_sms", return_value=True)
    def test_not_sent_when_restaurant_has_no_alert_phone(self, send_sms):
        order = self.order(restaurant=self.silent_restaurant, age_seconds=300)
        self.assertEqual(services.escalate_unaccepted_orders(), 0)
        send_sms.assert_not_called()
        order.refresh_from_db()
        self.assertIsNone(order.escalation_sms_sent_at)

    @mock.patch("apps.orders.services.sms_client.send_sms", return_value=True)
    def test_disallowed_alert_phone_is_rechecked_at_send_time(self, send_sms):
        # Saved through a path that skipped validation (e.g. a data fix):
        # a UK premium-rate number must never be SMS'd.
        bad = Restaurant.objects.create(name="Bad Number Bistro", alert_phone="+449098790000")
        self.order(restaurant=bad, age_seconds=300)
        with self.assertLogs("apps.orders.services", level="WARNING") as logs:
            self.assertEqual(services.escalate_unaccepted_orders(), 0)
        send_sms.assert_not_called()
        self.assertIn("not an allowed number", logs.output[0])

    @mock.patch("apps.orders.services.sms_client.send_sms", return_value=True)
    def test_lost_claim_race_does_not_send(self, send_sms):
        """Simulates a concurrent sweep / accept landing between the
        candidate query and this sweep's claim: the conditional UPDATE
        matches zero rows, so nothing is sent."""
        order = self.order(age_seconds=130)
        real_filter = Order.objects.filter

        def racing_filter(*args, **kwargs):
            if "pk" in kwargs:  # the claim query
                real_filter(pk=order.pk).update(escalation_sms_sent_at=timezone.now())
            return real_filter(*args, **kwargs)

        with mock.patch.object(Order.objects, "filter", side_effect=racing_filter):
            self.assertEqual(services.escalate_unaccepted_orders(), 0)
        send_sms.assert_not_called()

    def test_failure_is_logged_and_does_not_break_batch(self):
        first = self.order(age_seconds=200)
        second = self.order(age_seconds=150)
        calls = []

        def flaky_send(to, body):
            calls.append(body)
            if len(calls) == 1:
                raise sms_client.SmsError("Twilio down")
            return True

        with mock.patch("apps.orders.services.sms_client.send_sms", side_effect=flaky_send), \
                self.assertLogs("apps.orders.services", level="ERROR") as logs:
            sent = services.escalate_unaccepted_orders()

        self.assertEqual(len(calls), 2)
        self.assertEqual(sent, 1)
        self.assertTrue(any("Escalation SMS failed" in line for line in logs.output))
        # At-most-once: the failed order stays claimed and is not retried.
        for order in (first, second):
            order.refresh_from_db()
            self.assertIsNotNone(order.escalation_sms_sent_at)
        with mock.patch("apps.orders.services.sms_client.send_sms") as send_again:
            services.escalate_unaccepted_orders()
            send_again.assert_not_called()

    def test_escalation_crash_does_not_stop_expiry_sweep(self):
        stale = self.order(age_seconds=9 * 60)
        with mock.patch("apps.orders.services.escalate_unaccepted_orders", side_effect=RuntimeError("boom")), \
                self.assertLogs("apps.orders.scheduler", level="ERROR"):
            scheduler.run_sweeps_once()
        stale.refresh_from_db()
        self.assertEqual(stale.status, OrderStatus.EXPIRED)

    @override_settings(TWILIO_ACCOUNT_SID="ACplaceholder", TWILIO_AUTH_TOKEN="placeholder", TWILIO_SMS_FROM="")
    def test_placeholder_creds_log_instead_of_sending(self):
        order = self.order(age_seconds=130)
        with mock.patch("apps.orders.sms_client.Client") as client_cls, \
                self.assertLogs("apps.orders.sms_client", level="WARNING") as logs:
            self.assertEqual(services.escalate_unaccepted_orders(), 0)
        client_cls.assert_not_called()
        self.assertTrue(any(order.order_number in line for line in logs.output))
        order.refresh_from_db()
        self.assertIsNotNone(order.escalation_sms_sent_at)  # still claimed — no log spam every sweep

    @override_settings(TWILIO_ACCOUNT_SID="AC123", TWILIO_AUTH_TOKEN="secret", TWILIO_SMS_FROM="+4915700000000")
    def test_configured_client_calls_twilio_messages_api(self):
        self.order(age_seconds=130)
        with mock.patch("apps.orders.sms_client.Client") as client_cls:
            self.assertEqual(services.escalate_unaccepted_orders(), 1)
        client_cls.assert_called_once_with("AC123", "secret")
        kwargs = client_cls.return_value.messages.create.call_args.kwargs
        self.assertEqual(kwargs["to"], ALERT_PHONE)
        self.assertEqual(kwargs["from_"], "+4915700000000")

    @mock.patch("apps.orders.services.sms_client.send_sms", return_value=True)
    def test_management_command(self, send_sms):
        self.order(age_seconds=130)
        call_command("escalate_unaccepted_orders", stdout=mock.MagicMock())
        send_sms.assert_called_once()


class EscalationTimingCheckTests(TestCase):
    @override_settings(ESCALATION_ALARM_SECONDS=60, ESCALATION_SMS_SECONDS=120, ORDER_EXPIRY_MINUTES=8)
    def test_defaults_pass(self):
        self.assertEqual(check_escalation_timing(None), [])

    @override_settings(ESCALATION_ALARM_SECONDS=60, ESCALATION_SMS_SECONDS=480, ORDER_EXPIRY_MINUTES=8)
    def test_sms_not_before_expiry_is_an_error(self):
        errors = check_escalation_timing(None)
        self.assertEqual([e.id for e in errors], ["orders.E001"])
