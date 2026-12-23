"""Single source of truth for what an order's food total *is*.

Before this module the backend never needed an order's total anywhere
after placement — place_order() computes the food subtotal once (from the
live sellables, solely to feed Deal.compute_discount()) and only the
resulting discount is persisted; every frontend shows per-line prices and
the frozen discount line, never a server-computed total. The end-of-day
report (views.DashboardDailyReportView) is the first consumer that needs
money totals server-side, so the definition lives here — once — rather
than being re-derived inline in the report view and then again, slightly
differently, by whatever needs it next (e.g. an online "paid in app"
payment method that will need to know the amount to charge).

Definition (all from the order's own audit snapshot, never live menu
prices — a menu/bundle price edited after the order must never change
what that order was worth, same principle as OrderItem's own docstring):

    food_subtotal = Σ OrderItem.price × OrderItem.quantity
                    (a bundle line's `price` is the bundle's own frozen
                    fixed price, × how many bundles — never its
                    constituents' individual prices)
    net_total     = food_subtotal − Order.discount_amount
                    (the frozen deal discount, already capped at the
                    subtotal by Deal.compute_discount(), so never negative)

The platform service fee (Order.service_fee_amount) is deliberately NOT
part of either: it's paid online to the platform via Stripe, never to the
restaurant/driver at the door, so it doesn't belong in what the
restaurant collects or reconciles.

Two equivalent forms of the same definition live here, so there is still
exactly one place to change it:

- ORM expressions (`with_totals`, `food_subtotal_expression`) for callers
  that aggregate in the database, e.g. the end-of-day report.
- Python helpers (`food_subtotal`, `food_net`, `service_fee`) for callers
  that already hold prefetched orders, e.g. student stats (which, unlike
  the restaurant-side figures, also adds the service fee the student paid).

If the definition changes, change both forms together.
"""

from decimal import Decimal

from django.db.models import DecimalField, ExpressionWrapper, F, OuterRef, Subquery, Sum, Value
from django.db.models.functions import Coalesce

from .models import OrderItem, PaymentMethod, PaymentStatus

# Matches the widest money column involved (OrderItem.price is
# max_digits=6) with headroom for multiplication by quantity and summing
# across many lines — Postgres NUMERIC is arbitrary-precision anyway, this
# only tells Django which Python type (Decimal) to hand back.
MONEY_FIELD = DecimalField(max_digits=12, decimal_places=2)
ZERO = Value(Decimal("0.00"), output_field=MONEY_FIELD)


def food_subtotal_expression():
    """Correlated subquery: the food subtotal of the OuterRef'd order.
    Coalesced to 0 so an (abnormal) order with no items sums cleanly
    instead of propagating NULL through every aggregate above it."""
    line_totals = (
        OrderItem.objects.filter(order=OuterRef("pk"))
        .values("order")
        .annotate(subtotal=Sum(ExpressionWrapper(F("price") * F("quantity"), output_field=MONEY_FIELD)))
        .values("subtotal")
    )
    return Coalesce(Subquery(line_totals, output_field=MONEY_FIELD), ZERO, output_field=MONEY_FIELD)


def with_totals(queryset):
    """Annotates an Order queryset with `food_subtotal` and `net_total`
    (see this module's docstring for the exact definition)."""
    return queryset.annotate(food_subtotal=food_subtotal_expression()).annotate(
        net_total=ExpressionWrapper(F("food_subtotal") - F("discount_amount"), output_field=MONEY_FIELD)
    )


# --- Python-side helpers (see module docstring) ---------------------------

ZERO_DECIMAL = Decimal("0.00")


def food_subtotal(order) -> Decimal:
    """Sum of snapshotted line price × quantity, before any deal. Uses
    `order.items.all()` so a caller's prefetch_related("items") is honoured
    (no extra query per order)."""
    return sum((item.price * item.quantity for item in order.items.all()), ZERO_DECIMAL)


def food_net(order) -> Decimal:
    """What the student owed the restaurant for food: subtotal minus the
    frozen deal discount, never negative."""
    return max(food_subtotal(order) - (order.discount_amount or ZERO_DECIMAL), ZERO_DECIMAL)


def service_fee(order) -> Decimal:
    return order.service_fee_amount or ZERO_DECIMAL


def is_paid_online(order) -> bool:
    """A "Paid in app" order whose payment has actually been taken."""
    return order.payment_method == PaymentMethod.ONLINE and order.payment_status == PaymentStatus.CAPTURED


# "Paid in app" orders whose food money is nevertheless collected at the door.
DOOR_COLLECTION_PAYMENT_STATUSES = (PaymentStatus.CAPTURE_FAILED, PaymentStatus.CAPTURE_REVIEW)


def amount_to_collect(order) -> Decimal:
    """What the driver collects at the door: the food net for cash/card,
    nothing for "Paid in app" — except when its capture failed, where the
    restaurant collects the food net at the door instead (see
    services._attempt_capture). A capture still pending counts as paid:
    it resolves within seconds of acceptance, long before dispatch.
    capture_review (captured late, after the door collection was
    announced) keeps collecting at the door — the online charge is the one
    that gets refunded."""
    if order.payment_method == PaymentMethod.ONLINE and order.payment_status not in DOOR_COLLECTION_PAYMENT_STATUSES:
        return ZERO_DECIMAL
    return food_net(order)


# --- Pre-order pricing ------------------------------------------------------
#
# The same definition, evaluated *before* an order exists: from the live
# sellables (MenuItem/Bundle) the student is about to order, plus the
# restaurant's currently active deal. place_order() snapshots exactly these
# numbers onto the new order (OrderItem.price ← sellable.price,
# Order.discount_amount ← discount), so food_net(order) afterwards equals
# CartPricing.net to the cent. "Pay now" needs this before the order
# exists: the PaymentIntent is created for food net + service fee, and
# placement recomputes it and refuses an authorization for any other
# amount (e.g. a menu price edited in between).


class CartPricing:
    __slots__ = ("subtotal", "deal", "discount", "net")

    def __init__(self, subtotal, deal, discount):
        self.subtotal = subtotal
        self.deal = deal
        self.discount = discount
        self.net = max(subtotal - discount, ZERO_DECIMAL)

    @property
    def net_cents(self) -> int:
        return to_cents(self.net)


def to_cents(amount: Decimal) -> int:
    return int((amount * 100).quantize(Decimal("1")))


def price_cart(restaurant_id, items, now=None) -> CartPricing:
    """`items`: iterable of (sellable, quantity, ...) tuples — extra
    elements (notes, contributor) are ignored. A bundle line is its own
    fixed price × quantity, never its constituents'."""
    from django.utils import timezone

    from apps.restaurants.models import Deal

    now = now or timezone.now()
    subtotal = sum((entry[0].price * entry[1] for entry in items), Decimal("0"))
    deal = Deal.objects.filter(restaurant_id=restaurant_id, starts_at__lte=now, ends_at__gte=now).first()
    discount = deal.compute_discount(subtotal) if deal else Decimal("0")
    return CartPricing(subtotal, deal, discount)
