"""Group-order lifecycle — the only place GroupOrder.status changes and
the only place the shared cart is written. Mirrors the orders app's
conventions: every mutation runs in a transaction holding the group's row
lock (so two members racing — or the host locking while someone adds —
serialize cleanly), and the realtime broadcast is deferred to on_commit.

Errors are raised as GroupError(detail, status_code) so the views stay
thin HTTP wrappers, same split as orders.services/orders.views.
"""

import logging
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework import status

from apps.orders import services as order_services
from apps.restaurants.models import Bundle

from .models import ACTIVE_GROUP_STATUSES, GroupCartItem, GroupMember, GroupOrder, GroupStatus
from .realtime import broadcast_group_state

logger = logging.getLogger(__name__)


class GroupError(Exception):
    def __init__(self, detail, status_code=status.HTTP_409_CONFLICT):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def expires_at(group):
    return group.last_activity_at + timedelta(minutes=settings.GROUP_IDLE_EXPIRY_MINUTES)


def _broadcast_on_commit(group_id):
    def send():
        group = GroupOrder.objects.select_related("restaurant", "drop_point__college").get(pk=group_id)
        broadcast_group_state(group)

    transaction.on_commit(send)


def _locked(group_id):
    """Re-reads the group under a row lock, applying lazy idle-expiry first
    — so every mutation sees (and acts on) the group's real current
    state, never a stale one read before the lock."""
    group = GroupOrder.objects.select_for_update().get(pk=group_id)
    _expire_if_idle(group)
    return group


def _touch(group, *fields):
    group.last_activity_at = timezone.now()
    group.save(update_fields=["last_activity_at", *fields])
    _broadcast_on_commit(group.id)


def _require_open(group):
    if group.status == GroupStatus.LOCKED:
        raise GroupError("The host has locked this cart for checkout — ask them to unlock it to make changes.")
    if group.status != GroupStatus.OPEN:
        raise GroupError("This group order has ended.")


def _expire_if_idle(group, now=None):
    now = now or timezone.now()
    if group.status in ACTIVE_GROUP_STATUSES and expires_at(group) < now:
        group.status = GroupStatus.EXPIRED
        group.save(update_fields=["status"])
        _broadcast_on_commit(group.id)
        return True
    return False


@transaction.atomic
def expire_if_idle(group_id):
    """Lazy expiry on read (GET), so a group is shown as ended even
    between background sweeps."""
    return _expire_if_idle(GroupOrder.objects.select_for_update().get(pk=group_id))


def expire_idle_groups():
    """Background sweep counterpart (scheduler.py / the expire_idle_groups
    command). Returns how many groups were expired."""
    cutoff = timezone.now() - timedelta(minutes=settings.GROUP_IDLE_EXPIRY_MINUTES)
    ids = list(
        GroupOrder.objects.filter(status__in=ACTIVE_GROUP_STATUSES, last_activity_at__lt=cutoff).values_list("id", flat=True)
    )
    return sum(1 for group_id in ids if expire_if_idle(group_id))


@transaction.atomic
def create_group(*, host, restaurant, drop_point_id, custom_lat, custom_lng, custom_address, delivery_slot, scheduled_for, items):
    open_hosted = GroupOrder.objects.filter(host=host, status__in=ACTIVE_GROUP_STATUSES).count()
    if open_hosted >= settings.GROUP_MAX_OPEN_HOSTED:
        raise GroupError(
            f"You already have {open_hosted} group orders in progress — finish or cancel one first.",
            status.HTTP_429_TOO_MANY_REQUESTS,
        )
    if len(items) > settings.GROUP_MAX_CART_LINES:
        raise GroupError("Too many items.", status.HTTP_400_BAD_REQUEST)
    group = GroupOrder.objects.create(
        host=host, restaurant=restaurant,
        drop_point_id=drop_point_id, custom_lat=custom_lat, custom_lng=custom_lng, custom_address=custom_address or "",
        delivery_slot=delivery_slot, scheduled_for=scheduled_for,
    )
    member = GroupMember.objects.create(group=group, student=host, position=1)
    for sellable, quantity, notes in items:
        _add_line(group, member, sellable, quantity, notes)
    return group


@transaction.atomic
def join_group(*, group_id, student):
    """Idempotent for an existing member. Rejected once the cart is locked
    or the group has ended, and at GROUP_MAX_MEMBERS."""
    group = _locked(group_id)
    existing = group.members.filter(student=student).first()
    if existing:
        return existing
    if group.status == GroupStatus.LOCKED:
        raise GroupError("The host is already checking out — you can't join this group order any more.")
    if group.status != GroupStatus.OPEN:
        raise GroupError("This group order has ended.")
    count = group.members.count()
    if count >= settings.GROUP_MAX_MEMBERS:
        raise GroupError(f"This group order is full ({settings.GROUP_MAX_MEMBERS} people).")
    last_position = group.members.order_by("-position").values_list("position", flat=True).first() or 0
    member = GroupMember.objects.create(group=group, student=student, position=last_position + 1)
    _touch(group)
    return member


@transaction.atomic
def leave_group(*, group_id, member):
    group = _locked(group_id)
    if member.student_id == group.host_id:
        raise GroupError("The host can't leave — cancel the group order instead.", status.HTTP_400_BAD_REQUEST)
    _require_open(group)
    member.delete()  # CASCADE removes their cart lines
    _touch(group)


def _add_line(group, member, sellable, quantity, notes):
    lookup = {"bundle": sellable} if isinstance(sellable, Bundle) else {"menu_item": sellable}
    existing = GroupCartItem.objects.filter(group=group, member=member, notes=notes, **lookup).first()
    if existing:
        existing.quantity = min(existing.quantity + quantity, settings.GROUP_MAX_LINE_QUANTITY)
        existing.save(update_fields=["quantity"])
        return existing
    if group.cart_items.count() >= settings.GROUP_MAX_CART_LINES:
        raise GroupError("This shared cart is full.", status.HTTP_400_BAD_REQUEST)
    return GroupCartItem.objects.create(
        group=group, member=member, quantity=min(quantity, settings.GROUP_MAX_LINE_QUANTITY), notes=notes, **lookup,
    )


@transaction.atomic
def add_line(*, group_id, member, sellable, quantity, notes):
    group = _locked(group_id)
    _require_open(group)
    line = _add_line(group, member, sellable, quantity, notes)
    _touch(group)
    return line


@transaction.atomic
def update_line(*, group_id, member, line_id, quantity=None, notes=None):
    """A member edits only their own lines (quantity/notes)."""
    group = _locked(group_id)
    _require_open(group)
    line = GroupCartItem.objects.filter(pk=line_id, group=group, member=member).first()
    if line is None:
        raise GroupError("Not found.", status.HTTP_404_NOT_FOUND)
    if quantity == 0:
        line.delete()
    else:
        if quantity is not None:
            line.quantity = min(quantity, settings.GROUP_MAX_LINE_QUANTITY)
        if notes is not None:
            line.notes = notes.strip()
        line.save(update_fields=["quantity", "notes"])
    _touch(group)


@transaction.atomic
def remove_line(*, group_id, member, line_id):
    """Own line, or — host only — anyone's line."""
    group = _locked(group_id)
    _require_open(group)
    lines = GroupCartItem.objects.filter(pk=line_id, group=group)
    if member.student_id != group.host_id:
        lines = lines.filter(member=member)
    if not lines.exists():
        raise GroupError("Not found.", status.HTTP_404_NOT_FOUND)
    lines.delete()
    _touch(group)


def _require_host(group, member):
    if member.student_id != group.host_id:
        raise GroupError("Only the host can do that.", status.HTTP_403_FORBIDDEN)


@transaction.atomic
def lock_group(*, group_id, member):
    group = _locked(group_id)
    _require_host(group, member)
    if group.status == GroupStatus.LOCKED:
        return group
    _require_open(group)
    if not group.cart_items.exists():
        raise GroupError("The cart is empty.", status.HTTP_400_BAD_REQUEST)
    group.status = GroupStatus.LOCKED
    group.locked_at = timezone.now()
    _touch(group, "status", "locked_at")
    return group


@transaction.atomic
def unlock_group(*, group_id, member):
    group = _locked(group_id)
    _require_host(group, member)
    if group.status == GroupStatus.OPEN:
        return group
    if group.status != GroupStatus.LOCKED:
        raise GroupError("This group order has ended.")
    group.status = GroupStatus.OPEN
    group.locked_at = None
    _touch(group, "status", "locked_at")
    return group


@transaction.atomic
def cancel_group(*, group_id, member):
    group = _locked(group_id)
    _require_host(group, member)
    if group.status == GroupStatus.CANCELLED:
        return group
    if group.status not in ACTIVE_GROUP_STATUSES:
        raise GroupError("This group order has already ended.")
    group.status = GroupStatus.CANCELLED
    _touch(group, "status")
    return group


@transaction.atomic
def update_slot(*, group_id, member, delivery_slot, scheduled_for):
    group = _locked(group_id)
    _require_host(group, member)
    if group.status not in ACTIVE_GROUP_STATUSES:
        raise GroupError("This group order has ended.")
    group.delivery_slot = delivery_slot
    group.scheduled_for = scheduled_for
    _touch(group, "delivery_slot", "scheduled_for")
    return group


def cart_lines_for_checkout(group):
    return list(group.cart_items.select_related("member__student", "menu_item", "bundle"))


@transaction.atomic
def finalize_checkout(*, group_id, host, place_order_kwargs, expected_line_ids):
    """Creates the Order (via the one place orders are created,
    orders.services.place_order) and links it to the group, atomically
    with flipping the group to checked_out. The caller (GroupCheckoutView)
    has already run the cart through OrderCreateSerializer (item/bundle
    availability, slot, geofence) and verified the service-fee payment.

    Re-checks under the row lock that the group is still locked and its
    cart is exactly the one that was validated (it can't change while
    locked, but this makes the invariant explicit rather than assumed) —
    a concurrent double-submit by the host loses here instead of placing
    two orders."""
    group = _locked(group_id)
    if group.host_id != host.id:
        raise GroupError("Only the host can check out.", status.HTTP_403_FORBIDDEN)
    if group.status != GroupStatus.LOCKED:
        raise GroupError("Lock the cart before checking out." if group.status == GroupStatus.OPEN else "This group order has ended.")
    current_ids = list(group.cart_items.order_by("created_at", "id").values_list("id", flat=True))
    if current_ids != expected_line_ids:
        raise GroupError("The cart changed — please review it and try again.")

    order = order_services.place_order(**place_order_kwargs)
    group.order = order
    group.status = GroupStatus.CHECKED_OUT
    group.checked_out_at = timezone.now()
    group.delivery_slot = place_order_kwargs["delivery_slot"]
    group.scheduled_for = place_order_kwargs["scheduled_for"]
    _touch(group, "order", "status", "checked_out_at", "delivery_slot", "scheduled_for")
    return order
