"""Delivery-slot occurrence math — the one place a recurring DeliverySlot
("19:00 every day") turns into concrete, timezone-aware datetimes.

Everything that cares about slots goes through upcoming_slot_occurrences():
the public "which slots can I pick" endpoint, order-placement validation,
and the group-order checkout. Keeping the math in one function is what
guarantees that a slot the student was *offered* is exactly a slot the
server will *accept* (modulo the clock moving past the cutoff in between,
which is the one legitimate reason for a rejection).

Scope, deliberately: today and tomorrow only (local calendar days in
settings.TIME_ZONE). Batched campus delivery is a same-day/next-day
convenience, not advance meal planning — a longer horizon would just be
more ways for a restaurant's plans to change under an order.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from django.utils import timezone

from .models import DeliverySlot

SLOT_HORIZON_DAYS = 2  # today + tomorrow


@dataclass(frozen=True)
class SlotOccurrence:
    slot: DeliverySlot
    scheduled_for: datetime  # aware
    cutoff_at: datetime  # aware


def _occurrence(slot, day):
    # make_aware (not datetime.replace(tzinfo=...)) — zoneinfo-correct
    # wall-clock → instant conversion, including across a DST change.
    scheduled_for = timezone.make_aware(datetime.combine(day, slot.time), timezone.get_current_timezone())
    return SlotOccurrence(slot=slot, scheduled_for=scheduled_for, cutoff_at=scheduled_for - timedelta(minutes=slot.cutoff_minutes))


def upcoming_slot_occurrences(restaurant_id, *, now=None, slots=None):
    """Every still-orderable occurrence (cutoff not yet passed) of the
    restaurant's active slots, today and tomorrow, soonest first.

    `slots` lets a caller pass an already-filtered queryset (e.g. a single
    slot id) — it is still constrained to this restaurant and to active
    slots here, so a caller can never widen it to another restaurant's or
    an inactive slot by accident."""
    now = now or timezone.now()
    queryset = DeliverySlot.objects.filter(restaurant_id=restaurant_id, is_active=True)
    if slots is not None:
        queryset = queryset.filter(pk__in=slots.values("pk"))
    today = timezone.localtime(now).date()
    occurrences = [
        _occurrence(slot, today + timedelta(days=offset))
        for slot in queryset
        for offset in range(SLOT_HORIZON_DAYS)
    ]
    return sorted((o for o in occurrences if now <= o.cutoff_at), key=lambda o: o.scheduled_for)


class SlotUnavailableError(Exception):
    pass


def resolve_slot_occurrence(*, restaurant_id, slot_id, scheduled_for, now=None):
    """Server-side re-validation of a client-chosen (slot, datetime) pair:
    the slot must belong to this restaurant, be active, and
    `scheduled_for` must be one of its currently-orderable occurrences
    (i.e. today/tomorrow and not past cutoff). Returns the SlotOccurrence
    (whose scheduled_for is the server's own canonical value — the one
    that gets snapshotted, never the raw client string). Raises
    SlotUnavailableError with a student-readable message otherwise.

    Deliberately one generic "not available" message for "no such slot",
    "another restaurant's slot" and "inactive" alike — same not-found-vs-
    forbidden reasoning as the rest of the codebase (don't confirm another
    restaurant's slot ids exist)."""
    occurrences = upcoming_slot_occurrences(
        restaurant_id, now=now, slots=DeliverySlot.objects.filter(pk=slot_id),
    )
    if not occurrences:
        raise SlotUnavailableError("That delivery slot isn't available any more — pick another time or ASAP.")
    for occurrence in occurrences:
        # Compare instants, not strings — the client may send any ISO
        # offset representation of the same moment.
        if occurrence.scheduled_for == scheduled_for:
            return occurrence
    raise SlotUnavailableError("Orders for that delivery time have closed — pick another time or ASAP.")
