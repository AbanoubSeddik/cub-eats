"""Group orders / shared cart — the scoped-down design from CLAUDE.md:
one host, a shared live cart that every member edits for themselves, items
tagged by contributor, and exactly one payer (the host) who checks out like
a normal order. No payment splitting — members settle up among
themselves using the per-person subtotals the group screen shows.

Lifecycle (GroupOrder.status):

    open ──lock──► locked ──checkout──► checked_out   (terminal)
     ▲               │
     └────unlock─────┘
    open/locked ──host cancels──► cancelled           (terminal)
    open/locked ──idle GROUP_IDLE_EXPIRY_MINUTES──► expired (terminal)

The cart is only mutable while `open` — locking freezes exactly what the
host is about to pay for, so nobody can sneak an item in between the
host's review and the Stripe step. Joining is likewise only possible while
`open`.

Deliberately its own app rather than more fields on Order: a group is a
pre-order coordination object (most never become an order at all —
cancelled/expired/abandoned), and the link to the resulting Order lives
here (GroupOrder.order, a OneToOne) so the orders app stays unaware of
groups except for the per-line contributor snapshot on OrderItem.
"""

import secrets

from django.db import models
from django.utils import timezone

from apps.locations.models import DropPoint
from apps.orders.models import Order
from apps.restaurants.models import Bundle, DeliverySlot, MenuItem, Restaurant
from apps.students.models import Student


def generate_group_code():
    """Share-link code. Unguessable on purpose — secrets.token_urlsafe(9)
    is 72 bits of CSPRNG output (12 URL-safe chars), unlike the 6-hex
    order number, because *possessing* the code is the join credential.
    Knowing it only ever lets an authenticated student join (subject to
    the member cap, lock and expiry) — it never exposes anyone's phone
    number."""
    return secrets.token_urlsafe(9)


class GroupStatus(models.TextChoices):
    OPEN = "open", "Open"
    LOCKED = "locked", "Locked"
    CHECKED_OUT = "checked_out", "Checked out"
    CANCELLED = "cancelled", "Cancelled"
    EXPIRED = "expired", "Expired"


ACTIVE_GROUP_STATUSES = (GroupStatus.OPEN, GroupStatus.LOCKED)


class GroupOrder(models.Model):
    code = models.CharField(max_length=16, unique=True, default=generate_group_code, editable=False)
    host = models.ForeignKey(Student, on_delete=models.PROTECT, related_name="hosted_group_orders")
    restaurant = models.ForeignKey(Restaurant, on_delete=models.PROTECT, related_name="group_orders")

    # Drop-off chosen by the host at creation — same "exactly one of
    # drop_point or the custom_* trio" discriminated choice as Order
    # (validated by GroupCreateSerializer, then re-validated through the
    # normal OrderCreateSerializer at checkout).
    drop_point = models.ForeignKey(DropPoint, on_delete=models.PROTECT, null=True, blank=True, related_name="group_orders")
    custom_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    custom_lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    custom_address = models.CharField(max_length=255, blank=True, default="")

    # Optional batched delivery slot the host picked (null = ASAP). Only a
    # *proposal* shown to members — the authoritative value is whatever
    # the host submits at checkout, re-validated there and snapshotted
    # onto the Order like any other order.
    delivery_slot = models.ForeignKey(DeliverySlot, on_delete=models.SET_NULL, null=True, blank=True, related_name="group_orders")
    scheduled_for = models.DateTimeField(null=True, blank=True)

    status = models.CharField(max_length=20, choices=GroupStatus.choices, default=GroupStatus.OPEN)
    created_at = models.DateTimeField(auto_now_add=True)
    # Bumped by every join/cart change/lock (services._touch). Idle expiry
    # keys on this, not created_at — a group that's actively being filled
    # never times out mid-conversation.
    last_activity_at = models.DateTimeField(default=timezone.now)
    locked_at = models.DateTimeField(null=True, blank=True)
    checked_out_at = models.DateTimeField(null=True, blank=True)

    # The order this group became (set atomically with status=checked_out).
    # SET_NULL, not CASCADE/PROTECT — the group is coordination history,
    # the Order is the real record and must never depend on this row.
    order = models.OneToOneField(Order, on_delete=models.SET_NULL, null=True, blank=True, related_name="group_order")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Group {self.code} ({self.restaurant.name}, {self.status})"


class GroupMember(models.Model):
    group = models.ForeignKey(GroupOrder, on_delete=models.CASCADE, related_name="members")
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="group_memberships")
    # 1 for the host, then 2, 3, … in join order — only used for the
    # fallback label of a student with no name set ("Friend 3"), never
    # their phone number.
    position = models.PositiveSmallIntegerField()
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position"]
        constraints = [models.UniqueConstraint(fields=["group", "student"], name="unique_group_member")]

    @property
    def display_name(self):
        return (self.student.name or "").strip() or f"Friend {self.position}"

    def __str__(self):
        return f"{self.display_name} in {self.group.code}"


class GroupCartItem(models.Model):
    """One line in the shared cart, owned by the member who added it.
    Live data, not history — price is read from the live MenuItem/Bundle
    whenever the cart is shown, and only snapshotted (into OrderItem) at
    checkout. Exactly one of menu_item/bundle (same discriminated choice
    as OrderItem), enforced by the input serializer. CASCADE on both: if
    the restaurant deletes the item, the line simply disappears from an
    in-progress cart, same as BundleItem's live-definition reasoning."""

    group = models.ForeignKey(GroupOrder, on_delete=models.CASCADE, related_name="cart_items")
    member = models.ForeignKey(GroupMember, on_delete=models.CASCADE, related_name="cart_items")
    menu_item = models.ForeignKey(MenuItem, on_delete=models.CASCADE, null=True, blank=True, related_name="group_cart_items")
    bundle = models.ForeignKey(Bundle, on_delete=models.CASCADE, null=True, blank=True, related_name="group_cart_items")
    quantity = models.PositiveSmallIntegerField(default=1)
    notes = models.CharField(max_length=200, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]

    @property
    def sellable(self):
        return self.bundle if self.bundle_id else self.menu_item
