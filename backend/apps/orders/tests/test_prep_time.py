"""Prep time on accept → ready_at, restaurant adjustments, estimated
arrival (see CLAUDE.md "Prep time & estimated arrival", apps/orders/eta.py).

Hand-computed travel fixture: the drop point is Krupp A (53.167241,
8.652965); the restaurant's pickup point is exactly 0.02° of latitude
north on the same meridian (53.187241, 8.652965). Haversine on one
meridian is just R·Δφ = 6371 km × 0.02 × π/180 = 2.2239 km; at 12 km/h
that is 11.12 min → **11 min** travel. A driver 0.01° north of the drop
point is 1.1119 km → 5.56 min → **6 min** away. Without a pickup point the
flat ETA_DEFAULT_TRAVEL_MINUTES (**10**) applies.
"""

import datetime
from decimal import Decimal
from unittest import mock

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.orders import eta, services
from apps.orders.models import Order, OrderActor, OrderReadyTimeEvent, OrderStatus
from apps.orders.realtime import driver_group_name, order_group_name
from apps.payments.tests.test_online_payment import OnlinePaymentTestBase, STRIPE_ON
from apps.restaurants.models import Driver

from .helpers import LOCMEM_CACHES, auth, berlin, frozen_now, make_drop_point, make_menu_item, make_restaurant, make_slot, make_student

IN_MEMORY_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
PICKUP = {"pickup_lat": Decimal("53.187241"), "pickup_lng": Decimal("8.652965")}
MINUTE = datetime.timedelta(minutes=1)


def place(restaurant, student, drop_point=None, scheduled_for=None, slot=None, custom=None):
    if not restaurant.menu_items.exists():
        make_menu_item(restaurant)
    item = restaurant.menu_items.first()
    custom = custom or (None, None)
    return services.place_order(
        student=student, restaurant_id=restaurant.id, drop_point_id=drop_point.id if drop_point else None,
        custom_lat=custom[0], custom_lng=custom[1], custom_address="Pin" if custom[0] is not None else "",
        payment_method="cash", items=[(item, 1, None)], stripe_payment_reference=None,
        service_fee_amount=Decimal("0.75"), delivery_slot=slot, scheduled_for=scheduled_for,
    )


@override_settings(CACHES=LOCMEM_CACHES, CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class PrepTimeTestBase(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.restaurant = make_restaurant(**PICKUP)
        self.dash = {"HTTP_AUTHORIZATION": f"Bearer {self.restaurant.dashboard_token}"}
        self.drop_point = make_drop_point()
        self.student, self.token = make_student()

    def new_order(self, **kwargs):
        kwargs.setdefault("drop_point", self.drop_point)
        return place(self.restaurant, self.student, **kwargs)

    def accept(self, order, body=None, dash=None):
        return self.client.post(reverse("order-accept", args=[order.id]), body or {}, format="json", **(self.dash if dash is None else dash))

    def adjust(self, order, body, dash=None):
        return self.client.post(reverse("order-ready-time", args=[order.id]), body, format="json", **(self.dash if dash is None else dash))


class AcceptWithPrepTimeTests(PrepTimeTestBase):
    def test_accept_with_prep_minutes_sets_ready_at_and_arrival(self):
        now = berlin(2026, 12, 24, 19, 10)
        order = self.new_order()
        with frozen_now(now):
            response = self.accept(order, {"prep_minutes": 30})
        self.assertEqual(response.status_code, 200, response.data)
        order.refresh_from_db()
        self.assertEqual(order.status, OrderStatus.CONFIRMED)
        self.assertEqual(order.ready_at, berlin(2026, 12, 24, 19, 40))  # 19:10 + 30
        self.assertEqual(response.data["ready_at"], "2026-12-24T19:40:00+01:00")
        # 19:40 + 11 min travel (hand-computed, module docstring).
        with frozen_now(now):
            self.assertEqual(eta.estimated_delivery_at(order), berlin(2026, 12, 24, 19, 51))
        self.assertEqual(response.data["estimated_delivery_at"], "2026-12-24T19:51:00+01:00")
        event = OrderReadyTimeEvent.objects.get(order=order)
        self.assertEqual((event.kind, event.prep_minutes, event.ready_at), ("accepted", 30, order.ready_at))

    def test_accept_without_prep_uses_restaurant_default(self):
        self.restaurant.default_prep_minutes = 25
        self.restaurant.save()
        order = self.new_order()
        now = berlin(2026, 12, 24, 12, 0)
        with frozen_now(now):
            self.assertEqual(self.accept(order).status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.ready_at, berlin(2026, 12, 24, 12, 25))
        self.assertEqual(OrderReadyTimeEvent.objects.get(order=order).prep_minutes, 25)

    def test_default_default_is_20_and_null_means_default(self):
        order = self.new_order()
        now = berlin(2026, 12, 24, 12, 0)
        with frozen_now(now):
            self.assertEqual(self.accept(order, {"prep_minutes": None}).status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.ready_at, now + 20 * MINUTE)

    def test_bounds(self):
        for bad in (4, 121, 0, -5, "abc", True, 12.5, [], {}):
            order = self.new_order()
            response = self.accept(order, {"prep_minutes": bad})
            self.assertEqual(response.status_code, 400, bad)
            self.assertIn("prep_minutes", response.data)
            order.refresh_from_db()
            self.assertEqual(order.status, OrderStatus.PLACED, bad)
            self.assertIsNone(order.ready_at)
        for edge in (5, 120, "45"):
            order = self.new_order()
            now = timezone.now()
            with frozen_now(now):
                self.assertEqual(self.accept(order, {"prep_minutes": edge}).status_code, 200, edge)
            order.refresh_from_db()
            self.assertEqual(order.ready_at, now + int(edge) * MINUTE)

    def test_other_restaurant_cannot_accept(self):
        other = make_restaurant("Other Place")
        order = self.new_order()
        response = self.accept(order, {"prep_minutes": 10}, dash={"HTTP_AUTHORIZATION": f"Bearer {other.dashboard_token}"})
        self.assertEqual(response.status_code, 404)

    def test_re_accept_keeps_first_ready_at(self):
        order = self.new_order()
        self.accept(order, {"prep_minutes": 10})
        order.refresh_from_db()
        first = order.ready_at
        self.assertEqual(self.accept(order, {"prep_minutes": 60}).status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.ready_at, first)
        self.assertEqual(OrderReadyTimeEvent.objects.filter(order=order).count(), 1)

    def test_status_changed_ws_payload_carries_eta(self):
        layer = get_channel_layer()
        channel = async_to_sync(layer.new_channel)()
        order = self.new_order()
        async_to_sync(layer.group_add)(order_group_name(order.id), channel)
        now = berlin(2026, 12, 24, 19, 0)
        with frozen_now(now), self.captureOnCommitCallbacks(execute=True):
            self.accept(order, {"prep_minutes": 15})
        with frozen_now(now):
            message = async_to_sync(layer.receive)(channel)
        payload = message["payload"]
        self.assertEqual(payload["event"], "order.status_changed")
        self.assertEqual(payload["ready_at"], berlin(2026, 12, 24, 19, 15).isoformat())
        self.assertEqual(payload["estimated_delivery_at"], berlin(2026, 12, 24, 19, 26).isoformat())


class SlotRuleTests(PrepTimeTestBase):
    def setUp(self):
        super().setUp()
        self.slot = make_slot(self.restaurant, 20, 0)

    def test_ready_targets_the_slot(self):
        # 18:00, slot 20:00, prep 15: max(18:15, 20:00 − (11 travel + 5 slack)) = 19:44.
        order = self.new_order(slot=self.slot, scheduled_for=berlin(2026, 12, 24, 20, 0))
        now = berlin(2026, 12, 24, 18, 0)
        with frozen_now(now):
            response = self.accept(order, {"prep_minutes": 15})
        order.refresh_from_db()
        self.assertEqual(order.ready_at, berlin(2026, 12, 24, 19, 44))
        # Arrival never before the slot: max(19:44 + 11 = 19:55, 20:00) = 20:00.
        self.assertEqual(response.data["estimated_delivery_at"], "2026-12-24T20:00:00+01:00")

    def test_long_prep_wins_over_slot(self):
        # 18:30 + 120 = 20:30 > 19:44 → 20:30; arrival 20:41 (late for the slot, honestly shown).
        order = self.new_order(slot=self.slot, scheduled_for=berlin(2026, 12, 24, 20, 0))
        now = berlin(2026, 12, 24, 18, 30)
        with frozen_now(now):
            response = self.accept(order, {"prep_minutes": 120})
        order.refresh_from_db()
        self.assertEqual(order.ready_at, berlin(2026, 12, 24, 20, 30))
        self.assertEqual(response.data["estimated_delivery_at"], "2026-12-24T20:41:00+01:00")

    @override_settings(SLOT_READY_SLACK_MINUTES=0)
    def test_slack_is_configurable(self):
        order = self.new_order(slot=self.slot, scheduled_for=berlin(2026, 12, 24, 20, 0))
        with frozen_now(berlin(2026, 12, 24, 18, 0)):
            self.accept(order, {"prep_minutes": 15})
        order.refresh_from_db()
        self.assertEqual(order.ready_at, berlin(2026, 12, 24, 19, 49))  # 20:00 − 11


class EstimatedArrivalTests(PrepTimeTestBase):
    def test_travel_minutes_hand_computed(self):
        order = self.new_order()
        self.assertEqual(eta.travel_minutes(order), 11)
        self.assertEqual(eta.travel_minutes_between((Decimal("53.177241"), Decimal("8.652965")), (self.drop_point.lat, self.drop_point.lng)), 6)
        self.assertEqual(eta.travel_minutes_between((1, 1), (1, 1)), 1)  # floored at 1, never "0 min"

    def test_custom_location_drop_off(self):
        # Custom pin 0.01° south of the pickup point → 1.112 km → 6 min.
        order = self.new_order(drop_point=None, custom=(53.177241, 8.652965))
        self.assertEqual(eta.travel_minutes(order), 6)

    @override_settings(ETA_DEFAULT_TRAVEL_MINUTES=10)
    def test_no_pickup_location_uses_flat_default(self):
        self.restaurant.pickup_lat = self.restaurant.pickup_lng = None
        self.restaurant.save()
        order = self.new_order()
        with frozen_now(berlin(2026, 12, 24, 19, 0)):
            response = self.accept(order, {"prep_minutes": 20})
        self.assertEqual(response.data["estimated_delivery_at"], "2026-12-24T19:30:00+01:00")

    def test_overdue_kitchen_moves_estimate_from_now(self):
        order = self.new_order()
        with frozen_now(berlin(2026, 12, 24, 19, 0)):
            self.accept(order, {"prep_minutes": 10})
        order.refresh_from_db()
        # Still not dispatched at 19:30 (ready was 19:10): now + 11.
        self.assertEqual(eta.estimated_delivery_at(order, now=berlin(2026, 12, 24, 19, 30)), berlin(2026, 12, 24, 19, 41))

    def test_out_for_delivery_live_driver_takes_over(self):
        driver = Driver.objects.create(restaurant=self.restaurant, name="Dana")
        order = self.new_order()
        with frozen_now(berlin(2026, 12, 24, 19, 0)):
            services.transition_order_status(order_id=order.id, to_status=OrderStatus.CONFIRMED, actor=OrderActor.RESTAURANT, prep_minutes=10)
            services.assign_order_to_driver(order_id=order.id, driver_id=driver.id, restaurant=self.restaurant)
        with frozen_now(berlin(2026, 12, 24, 19, 12)):
            services.batch_dispatch(driver_id=driver.id, restaurant=self.restaurant)
        order.refresh_from_db()
        # No position yet: dispatched 19:12 + 11.
        self.assertEqual(eta.estimated_delivery_at(order, now=berlin(2026, 12, 24, 19, 13)), berlin(2026, 12, 24, 19, 23))
        # Fresh position 0.01° north of the drop point: now + 6.
        driver.last_lat, driver.last_lng = Decimal("53.177241"), Decimal("8.652965")
        driver.last_location_at = berlin(2026, 12, 24, 19, 15)
        driver.save()
        order.refresh_from_db()
        self.assertEqual(eta.estimated_delivery_at(order, now=berlin(2026, 12, 24, 19, 16)), berlin(2026, 12, 24, 19, 22))
        # Position older than ETA_DRIVER_POSITION_MAX_AGE_SECONDS (120 s) → back to the dispatch estimate, never in the past.
        self.assertEqual(eta.estimated_delivery_at(order, now=berlin(2026, 12, 24, 19, 30)), berlin(2026, 12, 24, 19, 30))

    def test_nothing_to_estimate_before_accept_or_after_refusal(self):
        order = self.new_order()
        self.assertIsNone(eta.estimated_delivery_at(order))
        services.transition_order_status(order_id=order.id, to_status=OrderStatus.REFUSED, actor=OrderActor.RESTAURANT, reason="x")
        order.refresh_from_db()
        self.assertIsNone(eta.estimated_delivery_at(order))
        self.assertIsNone(order.ready_at)


class AdjustReadyTimeTests(PrepTimeTestBase):
    def accepted(self, prep=20, at=None):
        order = self.new_order()
        with frozen_now(at or berlin(2026, 12, 24, 19, 0)):
            self.accept(order, {"prep_minutes": prep})
        order.refresh_from_db()
        return order

    def test_plus_ten_and_ready_now(self):
        order = self.accepted()  # ready 19:20
        with frozen_now(berlin(2026, 12, 24, 19, 5)):
            response = self.adjust(order, {"action": "delay", "minutes": 10})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["ready_at"], "2026-12-24T19:30:00+01:00")
        self.assertEqual(response.data["estimated_delivery_at"], "2026-12-24T19:41:00+01:00")
        with frozen_now(berlin(2026, 12, 24, 19, 12)):
            response = self.adjust(order, {"action": "ready_now"})
        self.assertEqual(response.data["ready_at"], "2026-12-24T19:12:00+01:00")
        kinds = list(OrderReadyTimeEvent.objects.filter(order=order).values_list("kind", "previous_ready_at", "ready_at"))
        self.assertEqual(kinds, [
            ("accepted", None, berlin(2026, 12, 24, 19, 20)),
            ("delayed", berlin(2026, 12, 24, 19, 20), berlin(2026, 12, 24, 19, 30)),
            ("ready_now", berlin(2026, 12, 24, 19, 30), berlin(2026, 12, 24, 19, 12)),
        ])

    def test_delay_on_overdue_order_counts_from_now(self):
        order = self.accepted(prep=10)  # ready 19:10
        with frozen_now(berlin(2026, 12, 24, 19, 25)):
            response = self.adjust(order, {"action": "delay"})  # default +10
        self.assertEqual(response.data["ready_at"], "2026-12-24T19:35:00+01:00")

    def test_ready_now_when_already_due_is_a_noop(self):
        order = self.accepted(prep=10)
        with frozen_now(berlin(2026, 12, 24, 19, 30)):
            self.assertEqual(self.adjust(order, {"action": "ready_now"}).status_code, 200)
        self.assertEqual(OrderReadyTimeEvent.objects.filter(order=order).count(), 1)

    def test_other_restaurant_gets_404(self):
        order = self.accepted()
        other = make_restaurant("Other Place")
        response = self.adjust(order, {"action": "delay"}, dash={"HTTP_AUTHORIZATION": f"Bearer {other.dashboard_token}"})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.adjust(order, {"action": "delay"}, dash={}).status_code, 401)
        self.assertEqual(self.client.post(reverse("order-ready-time", args=[order.id]), {"action": "delay"}, format="json", **auth(self.token)).status_code, 401)

    def test_not_confirmed_gets_400(self):
        placed = self.new_order()
        self.assertEqual(self.adjust(placed, {"action": "delay"}).status_code, 400)
        order = self.accepted()
        services.transition_order_status(order_id=order.id, to_status=OrderStatus.OUT_FOR_DELIVERY, actor=OrderActor.RESTAURANT)
        self.assertEqual(self.adjust(order, {"action": "ready_now"}).status_code, 400)

    def test_input_validation(self):
        order = self.accepted()
        for body in ({"action": "later"}, {}, {"action": "delay", "minutes": 0}, {"action": "delay", "minutes": 61}):
            self.assertEqual(self.adjust(order, body).status_code, 400, body)

    def test_cannot_push_past_max_prep(self):
        order = self.accepted(prep=115, at=berlin(2026, 12, 24, 19, 0))  # ready 20:55
        with frozen_now(berlin(2026, 12, 24, 19, 0)):
            self.assertEqual(self.adjust(order, {"action": "delay", "minutes": 10}).status_code, 400)

    @override_settings(READY_TIME_MAX_ADJUSTMENTS_PER_ORDER=3)
    def test_per_order_adjustment_limit(self):
        order = self.accepted(prep=10)
        with frozen_now(berlin(2026, 12, 24, 19, 1)):
            codes = [self.adjust(order, {"action": "delay", "minutes": 5}).status_code for _ in range(4)]
        self.assertEqual(codes, [200, 200, 200, 429])
        order.refresh_from_db()
        self.assertEqual(order.ready_at, berlin(2026, 12, 24, 19, 25))  # 19:10 + 3 × 5

    def test_per_restaurant_throttle(self):
        rates = {"ready_time_adjust": "2/min"}
        from rest_framework.settings import api_settings

        order = self.accepted(at=timezone.now())
        with mock.patch.dict(api_settings.DEFAULT_THROTTLE_RATES, rates), \
                mock.patch("apps.orders.throttling.ReadyTimeAdjustThrottle.THROTTLE_RATES", {**api_settings.DEFAULT_THROTTLE_RATES, **rates}):
            codes = [self.adjust(order, {"action": "delay", "minutes": 1}).status_code for _ in range(3)]
        self.assertEqual(codes, [200, 200, 429])

    def test_student_push_is_rate_limited_and_respects_prefs(self):
        order = self.accepted()
        with mock.patch("apps.orders.services.send_push_to_students") as push:
            with frozen_now(berlin(2026, 12, 24, 19, 1)), self.captureOnCommitCallbacks(execute=True):
                self.adjust(order, {"action": "delay", "minutes": 10})
            with frozen_now(berlin(2026, 12, 24, 19, 3)), self.captureOnCommitCallbacks(execute=True):
                self.adjust(order, {"action": "delay", "minutes": 5})  # within 5 min → WS only
            self.assertEqual(push.call_count, 1)
            title, body = push.call_args.args[1], push.call_args.args[2]
            self.assertEqual(title, "New ready time")
            self.assertIn("ready around 19:30", body)
            with frozen_now(berlin(2026, 12, 24, 19, 7)), self.captureOnCommitCallbacks(execute=True):
                self.adjust(order, {"action": "ready_now"})  # 6 min after the last push → allowed
            self.assertEqual(push.call_count, 2)
            self.student.order_status_notifications = False
            self.student.save()
            with frozen_now(berlin(2026, 12, 24, 19, 20)), self.captureOnCommitCallbacks(execute=True):
                self.adjust(order, {"action": "delay", "minutes": 5})
            self.assertEqual(push.call_count, 2)
        notified = list(OrderReadyTimeEvent.objects.filter(order=order).values_list("student_notified", flat=True))
        self.assertEqual(notified, [False, True, False, True, False])

    def test_adjustment_reaches_student_and_driver_channels(self):
        driver = Driver.objects.create(restaurant=self.restaurant, name="Dana")
        order = self.accepted()
        services.assign_order_to_driver(order_id=order.id, driver_id=driver.id, restaurant=self.restaurant)
        layer = get_channel_layer()
        student_channel = async_to_sync(layer.new_channel)()
        driver_channel = async_to_sync(layer.new_channel)()
        async_to_sync(layer.group_add)(order_group_name(order.id), student_channel)
        async_to_sync(layer.group_add)(driver_group_name(driver.id), driver_channel)
        with frozen_now(berlin(2026, 12, 24, 19, 2)), self.captureOnCommitCallbacks(execute=True):
            self.adjust(order, {"action": "delay", "minutes": 10})
        with frozen_now(berlin(2026, 12, 24, 19, 2)):
            payload = async_to_sync(layer.receive)(student_channel)["payload"]
        self.assertEqual(payload["event"], "order.eta_changed")
        self.assertEqual(payload["ready_at"], berlin(2026, 12, 24, 19, 30).isoformat())
        self.assertEqual(payload["estimated_delivery_at"], berlin(2026, 12, 24, 19, 41).isoformat())
        self.assertEqual(async_to_sync(layer.receive)(driver_channel)["payload"], {"event": "order.upcoming_changed"})


class ExposureTests(PrepTimeTestBase):
    def setUp(self):
        super().setUp()
        self.order = self.new_order()
        self.accept(self.order, {"prep_minutes": 15})

    def test_owner_sees_eta_others_do_not(self):
        url = reverse("order-detail", args=[self.order.id])
        response = self.client.get(url, **auth(self.token))
        self.assertEqual(response.status_code, 200)
        self.assertIsNotNone(response.data["ready_at"])
        self.assertIsNotNone(response.data["estimated_delivery_at"])
        _, other_token = make_student("Sam")
        self.assertEqual(self.client.get(url, **auth(other_token)).status_code, 404)
        self.assertEqual(self.client.get(url).status_code, 401)
        self.assertEqual(self.client.get(url, **self.dash).status_code, 401)

    def test_dashboard_queue_has_eta_other_restaurant_does_not_see_order(self):
        rows = self.client.get(reverse("dashboard-queue"), **self.dash).data
        self.assertEqual([r["id"] for r in rows], [self.order.id])
        self.assertIsNotNone(rows[0]["ready_at"])
        other = make_restaurant("Other Place")
        self.assertEqual(self.client.get(reverse("dashboard-queue"), HTTP_AUTHORIZATION=f"Bearer {other.dashboard_token}").data, [])

    def test_public_restaurant_endpoints_do_not_leak_settings(self):
        for url in (reverse("restaurant-list"), f"/api/restaurants/by-slug/{self.restaurant.slug}/"):
            body = self.client.get(url).content.decode()
            self.assertNotIn("pickup_lat", body, url)
            self.assertNotIn("default_prep_minutes", body, url)
            self.assertNotIn("ready_at", body, url)

    def test_driver_upcoming_is_own_assigned_confirmed_only(self):
        dana = Driver.objects.create(restaurant=self.restaurant, name="Dana")
        emil = Driver.objects.create(restaurant=self.restaurant, name="Emil")
        dana_client, emil_client = APIClient(), APIClient()
        dana_client.credentials(HTTP_AUTHORIZATION=f"Bearer {dana.token}")
        emil_client.credentials(HTTP_AUTHORIZATION=f"Bearer {emil.token}")
        self.assertEqual(dana_client.get(reverse("driver-upcoming")).data, [])
        services.assign_order_to_driver(order_id=self.order.id, driver_id=dana.id, restaurant=self.restaurant)
        rows = dana_client.get(reverse("driver-upcoming")).data
        self.assertEqual([r["order_number"] for r in rows], [self.order.order_number])
        self.assertIsNotNone(rows[0]["ready_at"])
        self.assertEqual(rows[0]["item_count"], 1)
        self.assertNotIn("student_phone_number", rows[0])
        self.assertEqual(emil_client.get(reverse("driver-upcoming")).data, [])
        self.assertEqual(self.client.get(reverse("driver-upcoming"), **self.dash).status_code, 401)
        # Dispatched → leaves "upcoming", and the driver's active order carries the ETA.
        services.batch_dispatch(driver_id=dana.id, restaurant=self.restaurant)
        self.assertEqual(dana_client.get(reverse("driver-upcoming")).data, [])
        active = dana_client.get(reverse("driver-my-orders")).data
        self.assertIn("ready_at", active[0])
        self.assertIsNotNone(active[0]["estimated_delivery_at"])


class PrepSettingsTests(PrepTimeTestBase):
    def test_get_patch_and_whoami(self):
        url = reverse("dashboard-prep-settings")
        self.assertEqual(self.client.get(url, **self.dash).data, {"default_prep_minutes": 20})
        self.assertEqual(self.client.patch(url, {"default_prep_minutes": 30}, format="json", **self.dash).status_code, 200)
        self.restaurant.refresh_from_db()
        self.assertEqual(self.restaurant.default_prep_minutes, 30)
        self.assertEqual(self.client.get(reverse("dashboard-whoami"), **self.dash).data["default_prep_minutes"], 30)
        for bad in (4, 121, "x", None):
            response = self.client.patch(url, {"default_prep_minutes": bad}, format="json", **self.dash)
            self.assertEqual(response.status_code, 400, bad)
            self.assertIn("default_prep_minutes", response.data)
        self.assertEqual(self.client.patch(url, {}, format="json", **self.dash).status_code, 400)
        self.assertEqual(self.client.get(url).status_code, 401)


@override_settings(**STRIPE_ON)
class CaptureOnAcceptStillOnceTests(OnlinePaymentTestBase):
    def test_capture_once_with_prep_minutes(self):
        order = self.place_pay_now()
        first = self.client.post(reverse("order-accept", args=[order.id]), {"prep_minutes": 15}, format="json", **self.dash)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.data["payment_status"], "captured")
        second = self.client.post(reverse("order-accept", args=[order.id]), {"prep_minutes": 45}, format="json", **self.dash)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(self.fake.count("pi.capture"), 1)
        self.assertEqual(first.data["ready_at"], second.data["ready_at"])

    def test_invalid_prep_does_not_capture(self):
        order = self.place_pay_now()
        response = self.client.post(reverse("order-accept", args=[order.id]), {"prep_minutes": 500}, format="json", **self.dash)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.fake.count("pi.capture"), 0)
        order.refresh_from_db()
        self.assertEqual(order.status, OrderStatus.PLACED)


class ReadyTimeAccuracyMetricTests(PrepTimeTestBase):
    """Promised 19:20 for both. A: dispatched 19:30 (+10 vs promised and
    final). B: delayed to 19:30, dispatched 19:24 (+4 vs promised, −6 vs
    final). Medians: promised (10+4)/2 = 7.0, final (10−6)/2 = 2.0; on time
    (≤ 5 min after promised): B only; adjusted: B only. C is still only
    confirmed → excluded."""

    def test_accuracy(self):
        from apps.metrics.metrics import preset_period, ready_time_metrics

        orders = []
        with frozen_now(berlin(2026, 12, 24, 19, 0)):
            for _ in range(3):
                order = self.new_order()
                services.transition_order_status(order_id=order.id, to_status=OrderStatus.CONFIRMED, actor=OrderActor.RESTAURANT, prep_minutes=20)
                orders.append(order)
        a, b, _c = orders
        with frozen_now(berlin(2026, 12, 24, 19, 5)):
            services.adjust_ready_time(order_id=b.id, restaurant=self.restaurant, action="delay", delay_minutes=10)
        with frozen_now(berlin(2026, 12, 24, 19, 24)):
            services.transition_order_status(order_id=b.id, to_status=OrderStatus.OUT_FOR_DELIVERY, actor=OrderActor.RESTAURANT)
        with frozen_now(berlin(2026, 12, 24, 19, 30)):
            services.transition_order_status(order_id=a.id, to_status=OrderStatus.OUT_FOR_DELIVERY, actor=OrderActor.RESTAURANT)
        result = ready_time_metrics(preset_period(7, today=datetime.date(2026, 12, 24)))
        self.assertEqual(result["orders"], 2)
        self.assertEqual(result["median_late_promised_minutes"], 7.0)
        self.assertEqual(result["median_late_final_minutes"], 2.0)
        self.assertEqual((result["on_time"], result["adjusted"]), (1, 1))
        self.assertEqual(result["on_time_share"], 0.5)
