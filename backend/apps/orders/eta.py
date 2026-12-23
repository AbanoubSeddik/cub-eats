"""Prep time & estimated arrival — the one place the "when will it arrive?"
math lives (see CLAUDE.md "Prep time & estimated arrival").

Two numbers:

- ``Order.ready_at`` (stored): when the kitchen expects the food ready for
  pickup. Snapshotted inside the placed→confirmed transition by
  ``compute_ready_at`` and only moved afterwards by
  ``services.adjust_ready_time``.
- ``estimated_delivery_at`` (derived, never stored): computed on read by
  ``estimated_delivery_at(order)``, so it follows ready-time adjustments,
  dispatch and the driver's live position without anything to keep in sync.

Travel is the same straight-line model as the student app's live driver
ETA (Haversine, ``ETA_ASSUMED_SPEED_KMH`` = 12 km/h, rounded to whole
minutes, at least 1) — no routing API. Origin = the restaurant's pickup
location (``Restaurant.pickup_lat/lng``); when that isn't set, a flat
``ETA_DEFAULT_TRAVEL_MINUTES`` is used rather than pretending to know.

Slot rule (scheduled orders): the food should be ready just in time for
the slot, not as soon as possible —

    ready_at = max(now + prep, scheduled_for − delivery_buffer)
    delivery_buffer = travel + SLOT_READY_SLACK_MINUTES

and the arrival estimate never goes before the slot itself:

    estimated_delivery_at = max(ready + travel, scheduled_for)
"""

from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from apps.locations.geo import haversine_km

from .models import OrderStatus


def drop_off_coords(order):
    """(lat, lng) of the order's drop-off — fixed drop point or custom pin."""
    if order.drop_point_id:
        return (order.drop_point.lat, order.drop_point.lng)
    if order.custom_lat is not None and order.custom_lng is not None:
        return (order.custom_lat, order.custom_lng)
    return None


def travel_minutes_between(origin, destination):
    """Straight-line minutes at ETA_ASSUMED_SPEED_KMH, rounded, at least 1."""
    km = haversine_km(origin, destination)
    return max(1, round(km / settings.ETA_ASSUMED_SPEED_KMH * 60))


def travel_minutes(order):
    """Restaurant pickup → drop-off, or the flat default when either end is
    unknown."""
    restaurant = order.restaurant
    destination = drop_off_coords(order)
    if restaurant.pickup_lat is None or restaurant.pickup_lng is None or destination is None:
        return settings.ETA_DEFAULT_TRAVEL_MINUTES
    return travel_minutes_between((restaurant.pickup_lat, restaurant.pickup_lng), destination)


def compute_ready_at(order, prep_minutes, now=None):
    """The ready_at snapshot taken at accept (see the module docstring for
    the slot rule)."""
    now = now or timezone.now()
    ready = now + timedelta(minutes=prep_minutes)
    if order.scheduled_for:
        buffer = timedelta(minutes=travel_minutes(order) + settings.SLOT_READY_SLACK_MINUTES)
        ready = max(ready, order.scheduled_for - buffer)
    return ready


def _fresh_driver_position(order, now):
    driver = order.driver if order.driver_id else None
    if driver is None or driver.last_lat is None or driver.last_lng is None or driver.last_location_at is None:
        return None
    if now - driver.last_location_at > timedelta(seconds=settings.ETA_DRIVER_POSITION_MAX_AGE_SECONDS):
        return None
    return (driver.last_lat, driver.last_lng)


def estimated_delivery_at(order, now=None):
    """Derived arrival estimate, or None when there is nothing to estimate
    (not accepted yet, refused/cancelled/expired). Delivered → delivered_at.

    - confirmed: max(ready_at, now) + travel — an overdue kitchen pushes the
      estimate later instead of showing a time already in the past; for a
      scheduled order never before scheduled_for.
    - out_for_delivery: the driver's fresh live position takes over (now +
      straight-line minutes from there); without one, dispatch time +
      travel (never in the past).
    """
    now = now or timezone.now()
    if order.status == OrderStatus.DELIVERED:
        return order.delivered_at
    if order.status == OrderStatus.OUT_FOR_DELIVERY:
        destination = drop_off_coords(order)
        position = _fresh_driver_position(order, now)
        if position is not None and destination is not None:
            return now + timedelta(minutes=travel_minutes_between(position, destination))
        start = order.out_for_delivery_at or now
        return max(start + timedelta(minutes=travel_minutes(order)), now)
    if order.status == OrderStatus.CONFIRMED and order.ready_at:
        estimate = max(order.ready_at, now) + timedelta(minutes=travel_minutes(order))
        if order.scheduled_for:
            estimate = max(estimate, order.scheduled_for)
        return estimate
    return None


def eta_fields(order, now=None):
    """The two fields every authorized order payload carries (REST + WS)."""
    from rest_framework.fields import DateTimeField

    estimate = estimated_delivery_at(order, now)
    # Same representation as the REST serializers (local time + offset).
    field = DateTimeField()
    return {
        "ready_at": field.to_representation(order.ready_at) if order.ready_at else None,
        "estimated_delivery_at": field.to_representation(estimate) if estimate else None,
    }
