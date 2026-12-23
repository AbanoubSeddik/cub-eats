from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.orders.models import Order
from apps.restaurants.slots import SlotUnavailableError, resolve_slot_occurrence, upcoming_slot_occurrences

from .helpers import (
    LOCMEM_CACHES, auth, berlin, frozen_now, make_drop_point, make_menu_item, make_restaurant, make_slot, make_student,
    stripe_ok,
)


class SlotOccurrenceMathTests(TestCase):
    def setUp(self):
        self.restaurant = make_restaurant()

    def test_offers_today_and_tomorrow_until_cutoff(self):
        make_slot(self.restaurant, 19, 0, cutoff_minutes=30)
        # 18:29 local: today's 19:00 still open (cutoff 18:30), plus tomorrow's.
        occurrences = upcoming_slot_occurrences(self.restaurant.id, now=berlin(2026, 12, 23, 18, 29))
        self.assertEqual([o.scheduled_for for o in occurrences], [berlin(2026, 12, 23, 19), berlin(2026, 12, 24, 19)])

    def test_past_cutoff_not_offered(self):
        make_slot(self.restaurant, 19, 0, cutoff_minutes=30)
        occurrences = upcoming_slot_occurrences(self.restaurant.id, now=berlin(2026, 12, 23, 18, 31))
        self.assertEqual([o.scheduled_for for o in occurrences], [berlin(2026, 12, 24, 19)])

    def test_inactive_and_other_restaurant_slots_excluded(self):
        make_slot(self.restaurant, 19, is_active=False)
        make_slot(make_restaurant("Other Place"), 20)
        self.assertEqual(upcoming_slot_occurrences(self.restaurant.id, now=berlin(2026, 12, 23, 12)), [])

    def test_wall_clock_time_survives_dst_change(self):
        # Berlin leaves DST on 2026-10-25: 19:00 local must stay 19:00
        # local (18:00 UTC after the change, 17:00 UTC before).
        make_slot(self.restaurant, 19)
        occurrences = upcoming_slot_occurrences(self.restaurant.id, now=berlin(2026, 10, 24, 12))
        self.assertEqual([o.scheduled_for.astimezone(berlin(2026, 1, 1, 0).tzinfo).hour for o in occurrences], [19, 19])
        self.assertEqual([o.scheduled_for.utcoffset().total_seconds() / 3600 for o in occurrences], [2, 1])

    def test_resolve_rejects_cutoff_other_restaurant_and_inactive(self):
        slot = make_slot(self.restaurant, 19)
        now = berlin(2026, 12, 23, 18, 45)
        with self.assertRaises(SlotUnavailableError):  # past today's cutoff
            resolve_slot_occurrence(restaurant_id=self.restaurant.id, slot_id=slot.id, scheduled_for=berlin(2026, 12, 23, 19), now=now)
        other = make_restaurant("Other Place")
        with self.assertRaises(SlotUnavailableError):  # another restaurant's slot
            resolve_slot_occurrence(restaurant_id=other.id, slot_id=slot.id, scheduled_for=berlin(2026, 12, 24, 19), now=now)
        with self.assertRaises(SlotUnavailableError):  # not an occurrence of the slot
            resolve_slot_occurrence(restaurant_id=self.restaurant.id, slot_id=slot.id, scheduled_for=berlin(2026, 12, 24, 19, 5), now=now)
        slot.is_active = False
        slot.save()
        with self.assertRaises(SlotUnavailableError):  # inactive
            resolve_slot_occurrence(restaurant_id=self.restaurant.id, slot_id=slot.id, scheduled_for=berlin(2026, 12, 24, 19), now=now)


@override_settings(CACHES=LOCMEM_CACHES)
class ScheduledOrderPlacementTests(TestCase):
    """End-to-end through POST /api/orders/ — only Stripe's network call is
    patched."""

    NOW = berlin(2026, 12, 23, 14, 0)

    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.restaurant = make_restaurant()
        self.item = make_menu_item(self.restaurant)
        self.drop_point = make_drop_point()
        self.slot = make_slot(self.restaurant, 19, cutoff_minutes=30)
        self.student, self.token = make_student()

    def _payload(self, **overrides):
        payload = {
            "restaurant_id": self.restaurant.id,
            "drop_point_id": self.drop_point.id,
            "payment_method": "cash",
            "payment_intent_id": f"pi_test_{Order.objects.count()}",
            "items": [{"menu_item_id": self.item.id, "quantity": 1}],
        }
        payload.update(overrides)
        return payload

    def _post(self, **overrides):
        with frozen_now(self.NOW), stripe_ok():
            return self.client.post(reverse("order-create"), self._payload(**overrides), format="json", **auth(self.token))

    def test_asap_is_default(self):
        response = self._post()
        self.assertEqual(response.status_code, 201, response.data)
        self.assertIsNone(response.data["scheduled_for"])
        self.assertIsNone(Order.objects.get().delivery_slot)

    def test_public_slots_endpoint_lists_orderable_occurrences(self):
        with frozen_now(self.NOW):
            response = self.client.get(reverse("restaurant-slots", args=[self.restaurant.id]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual([entry["slot_id"] for entry in response.data], [self.slot.id, self.slot.id])

    def test_scheduled_order_snapshots_slot_datetime(self):
        response = self._post(delivery_slot_id=self.slot.id, scheduled_for="2026-12-23T18:00:00Z")  # == 19:00 Berlin
        self.assertEqual(response.status_code, 201, response.data)
        order = Order.objects.get()
        self.assertEqual(order.scheduled_for, berlin(2026, 12, 23, 19))
        self.assertEqual(order.delivery_slot, self.slot)

        # Editing (and then deleting) the slot never rewrites the order.
        self.slot.time = self.slot.time.replace(hour=21)
        self.slot.save()
        self.slot.delete()
        order.refresh_from_db()
        self.assertEqual(order.scheduled_for, berlin(2026, 12, 23, 19))
        self.assertIsNone(order.delivery_slot)

    def test_rejects_past_cutoff(self):
        late = berlin(2026, 12, 23, 18, 40)
        with frozen_now(late), stripe_ok():
            response = self.client.post(
                reverse("order-create"),
                self._payload(delivery_slot_id=self.slot.id, scheduled_for=berlin(2026, 12, 23, 19).isoformat()),
                format="json", **auth(self.token),
            )
        self.assertEqual(response.status_code, 400)
        self.assertIn("delivery_slot_id", response.data)
        self.assertEqual(Order.objects.count(), 0)

    def test_rejects_other_restaurants_slot(self):
        other_slot = make_slot(make_restaurant("Other Place"), 19)
        response = self._post(delivery_slot_id=other_slot.id, scheduled_for=berlin(2026, 12, 23, 19).isoformat())
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Order.objects.count(), 0)

    def test_rejects_inactive_slot(self):
        self.slot.is_active = False
        self.slot.save()
        response = self._post(delivery_slot_id=self.slot.id, scheduled_for=berlin(2026, 12, 23, 19).isoformat())
        self.assertEqual(response.status_code, 400)

    def test_rejects_half_specified_slot(self):
        response = self._post(delivery_slot_id=self.slot.id)
        self.assertEqual(response.status_code, 400)

    def test_scheduled_order_still_expires_unanswered(self):
        """Documented decision: acceptance is still required within
        ORDER_EXPIRY_MINUTES; only delivery is deferred."""
        from apps.orders.models import OrderStatus
        from apps.orders.services import expire_stale_orders

        self._post(delivery_slot_id=self.slot.id, scheduled_for=berlin(2026, 12, 23, 19).isoformat())
        refund = mock.patch("apps.orders.services.stripe_client.refund_service_fee", return_value=mock.Mock(id="re_test"))
        with frozen_now(berlin(2026, 12, 23, 14, 30)), refund:
            self.assertEqual(expire_stale_orders(), 1)
        self.assertEqual(Order.objects.get().status, OrderStatus.EXPIRED)


@override_settings(CACHES=LOCMEM_CACHES)
class DashboardSlotCrudTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.restaurant = make_restaurant()
        self.other = make_restaurant("Other Place")
        self.headers = auth(self.restaurant.dashboard_token)

    def test_crud_and_scoping(self):
        created = self.client.post(reverse("dashboard-slots"), {"time": "12:30", "cutoff_minutes": 20}, format="json", **self.headers)
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.data["time"], "12:30")

        duplicate = self.client.post(reverse("dashboard-slots"), {"time": "12:30"}, format="json", **self.headers)
        self.assertEqual(duplicate.status_code, 400)

        slot_id = created.data["id"]
        patched = self.client.patch(reverse("dashboard-slot-detail", args=[slot_id]), {"is_active": False}, format="json", **self.headers)
        self.assertEqual(patched.status_code, 200)
        self.assertFalse(patched.data["is_active"])

        # Another restaurant's token gets a 404, not a 403.
        other_headers = auth(self.other.dashboard_token)
        self.assertEqual(self.client.patch(reverse("dashboard-slot-detail", args=[slot_id]), {"is_active": True}, format="json", **other_headers).status_code, 404)
        self.assertEqual(self.client.delete(reverse("dashboard-slot-detail", args=[slot_id]), **other_headers).status_code, 404)

        self.assertEqual(self.client.delete(reverse("dashboard-slot-detail", args=[slot_id]), **self.headers).status_code, 204)
