"""Per-student order stats — backs GET /api/students/me/stats/ (the student
app's Stats screen) and is shaped to be reused as-is by a future year-end
"CUB Eats Wrapped" (call with year=<that year>; see CLAUDE.md's "Student
stats" section).

Rules, all deliberate:
- **Delivered orders only.** A refused/cancelled/expired order was never
  eaten, and a placed/confirmed/out_for_delivery one isn't finished yet —
  counting either would make "you spent €X" untrue.
- **Strictly one student.** The only entry point takes the Student object
  the view resolved from the session token; there's no id parameter to
  tamper with.
- **Money via apps/orders/totals.py** (snapshotted prices only).
- **Time is local campus time** (settings.TIME_ZONE, Europe/Berlin) and is
  the order's `placed_at` — "when do I order food" is what a student
  recognises, not when the driver happened to arrive. The `year` filter
  uses the same local-time basis, so an order placed at 00:30 on Jan 1
  Berlin time counts toward the new year.
- Computed in Python over the student's own delivered orders (one query +
  two prefetches). A heavy student has maybe a few hundred orders; SQL
  aggregation would buy nothing here and would duplicate the totals logic.
"""

from collections import Counter
from datetime import timedelta

from django.utils import timezone

from .models import Order, OrderStatus
from .totals import ZERO_DECIMAL as ZERO, food_net, service_fee

TOP_DISHES_LIMIT = 3
CUSTOM_DROP_OFF_LABEL = "Custom address"


def _money(value):
    # String, not float — same convention as every DecimalField DRF
    # serializes elsewhere in this API (e.g. OrderItem.price), so the
    # frontend parses all money the same way.
    return f"{value.quantize(ZERO)}"


def _longest_weekly_streak(local_dates):
    """Longest run of consecutive ISO weeks (Mon–Sun) with ≥1 delivered
    order. Weeks are keyed by their Monday, so a run crossing New Year
    (ISO week 52 → week 1) is still consecutive."""
    mondays = sorted({d - timedelta(days=d.weekday()) for d in local_dates})
    longest = current = 0
    previous = None
    for monday in mondays:
        current = current + 1 if previous is not None and monday - previous == timedelta(weeks=1) else 1
        longest = max(longest, current)
        previous = monday
    return longest


def _top(counter):
    """Most common key, ties broken by the smaller key — deterministic, so
    the same data always renders the same "your hour" (the frontend and the
    tests can rely on it)."""
    if not counter:
        return None
    key, count = min(counter.items(), key=lambda kv: (-kv[1], kv[0]))
    return key, count


def compute_student_stats(student, *, year=None):
    """`year=None` means all time. Returns a plain JSON-ready dict."""
    orders = (
        Order.objects.filter(student=student, status=OrderStatus.DELIVERED)
        .select_related("restaurant", "drop_point__college")
        .prefetch_related("items")
        .order_by("placed_at")
    )
    if year is not None:
        orders = orders.filter(placed_at__year=year)
    orders = list(orders)

    food_total = ZERO
    fees_total = ZERO
    restaurant_counts = Counter()
    restaurant_last_order = {}
    restaurants = {}
    dish_quantity = Counter()
    dish_orders = Counter()
    hours = Counter()
    weekdays = Counter()
    drop_offs = Counter()
    drop_off_meta = {}
    local_dates = []

    for order in orders:
        food_total += food_net(order)
        fees_total += service_fee(order)

        restaurants[order.restaurant_id] = order.restaurant
        restaurant_counts[order.restaurant_id] += 1
        restaurant_last_order[order.restaurant_id] = order.placed_at  # orders are ascending

        # A bundle counts as the dish the student actually ordered ("Buddy
        # Menu"), unlike the restaurant Analytics tab which expands bundles
        # into constituents for stock planning — different question.
        # Grouped by the frozen name, same reason as Analytics (menu_item
        # FK is SET_NULL on delete).
        seen_in_order = set()
        for item in order.items.all():
            dish_quantity[item.name] += item.quantity
            if item.name not in seen_in_order:
                dish_orders[item.name] += 1
                seen_in_order.add(item.name)

        local = timezone.localtime(order.placed_at)
        hours[local.hour] += 1
        weekdays[local.isoweekday()] += 1  # 1 = Monday … 7 = Sunday
        local_dates.append(local.date())

        if order.drop_point_id:
            college = order.drop_point.college
            key = ("college", college.id)
            drop_off_meta[key] = {"kind": "college", "label": college.name, "color": college.primary_color}
        else:
            key = ("custom", 0)
            drop_off_meta[key] = {"kind": "custom", "label": CUSTOM_DROP_OFF_LABEL, "color": None}
        drop_offs[key] += 1

    favourite = None
    if restaurant_counts:
        # Most delivered orders; a tie goes to the one ordered from most
        # recently (the "current" favourite), then by name for determinism.
        fav_id = min(
            restaurant_counts,
            key=lambda rid: (-restaurant_counts[rid], -restaurant_last_order[rid].timestamp(), restaurants[rid].name),
        )
        fav = restaurants[fav_id]
        favourite = {"id": fav.id, "name": fav.name, "slug": fav.slug, "orders": restaurant_counts[fav_id]}

    top_dishes = [
        {"name": name, "quantity": dish_quantity[name], "orders": dish_orders[name]}
        for name in sorted(dish_quantity, key=lambda n: (-dish_quantity[n], -dish_orders[n], n))[:TOP_DISHES_LIMIT]
    ]

    top_hour = _top(hours)
    top_weekday = _top(weekdays)

    return {
        "period": {"kind": "year" if year is not None else "all", "year": year},
        "delivered_orders": len(orders),
        # Food is paid cash/card to the restaurant on delivery; only the
        # service fee went through the platform (Stripe). Kept as separate
        # fields so the UI can label them honestly, with the sum alongside.
        "spent": {
            "food_net": _money(food_total),
            "service_fees": _money(fees_total),
            "total": _money(food_total + fees_total),
            "currency": "EUR",
        },
        "favourite_restaurant": favourite,
        "top_dishes": top_dishes,
        "most_common_hour": {"hour": top_hour[0], "orders": top_hour[1]} if top_hour else None,
        "most_common_weekday": {"weekday": top_weekday[0], "orders": top_weekday[1]} if top_weekday else None,
        "drop_offs": [
            {**drop_off_meta[key], "orders": count}
            for key, count in sorted(drop_offs.items(), key=lambda kv: (-kv[1], drop_off_meta[kv[0]]["label"]))
        ],
        "first_order_at": timezone.localtime(orders[0].placed_at).isoformat() if orders else None,
        "longest_weekly_streak": _longest_weekly_streak(local_dates),
    }
