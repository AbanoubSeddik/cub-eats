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

from .models import OrderItem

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
