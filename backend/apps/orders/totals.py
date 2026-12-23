"""Order money totals, computed only from an order's own snapshotted fields.

Every amount here comes from what was frozen at order time —
`OrderItem.price`/`quantity` (the snapshotted line price; for a bundle,
its fixed bundle price), `Order.discount_amount` (the deal's computed
discount, already capped at the subtotal by Deal.compute_discount) and
`Order.service_fee_amount` (what Stripe actually charged; 0 when a referral
credit covered it). Nothing reads a live MenuItem/Deal/Bundle, so a later
menu edit can never rewrite a past order's total.

This is the backend's one definition of "what an order cost" — reuse it
(student stats, a future year-end Wrapped, any founder metrics) instead of
re-deriving price*qty-minus-discount inline. Food is still paid
cash/card on delivery, so these are *recorded* amounts, not money the
platform processed (except the service fee).

`place_order()` computes the same subtotal from the not-yet-created
sellables before any OrderItem rows exist, so it can't call this
directly; the formula is identical (sum of price × quantity).
"""

from decimal import Decimal

ZERO = Decimal("0.00")


def food_subtotal(order) -> Decimal:
    """Sum of snapshotted line price × quantity, before any deal. Uses
    `order.items.all()` so a caller's prefetch_related("items") is honoured
    (no extra query per order)."""
    return sum((item.price * item.quantity for item in order.items.all()), ZERO)


def food_net(order) -> Decimal:
    """What the student owed the restaurant for food: subtotal minus the
    frozen deal discount, never negative."""
    return max(food_subtotal(order) - (order.discount_amount or ZERO), ZERO)


def service_fee(order) -> Decimal:
    return order.service_fee_amount or ZERO
