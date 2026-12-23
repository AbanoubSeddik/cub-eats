"""Restaurant end-of-day report — the computation behind
GET /api/dashboard/report/daily/ (views.DashboardDailyReportView).

Kept out of views.py so the numbers can be tested directly and so the view
stays a thin "parse the date, scope to request.user, serialize" wrapper.

Scope decisions (also documented in CLAUDE.md's "Restaurant end-of-day
report" section):

- **Which orders belong to a day: by `placed_at`, in Europe/Berlin.** One
  rule for every number on the report (counts, money, per-driver, service
  times), so the sections always add up against each other. An order placed
  at 23:50 and delivered at 00:10 belongs to the day it was placed — the
  day the kitchen actually cooked it. Day boundaries are local midnights
  computed per date (not "start + 24h"), so the two DST-change days are
  23h/25h long, as they really are.
- **Money only counts `delivered` orders.** A refused/cancelled/expired
  order was never paid for at the door, and an in-progress one
  (placed/confirmed/out_for_delivery) hasn't been paid *yet* — the report
  shows those as a count only, so an owner closing up while a driver is
  still out sees why the cash doesn't match yet.
- **All money from the order's own snapshot** via totals.with_totals() —
  never live menu prices. See that module for the exact definition.
- **Payment methods are data-driven**: every known PaymentMethod choice is
  listed (zeros included, so the table shape is stable day to day), plus
  any stored value that isn't a known choice (defensive — a method removed
  from the choices later must never make money silently vanish from the
  report). Adding a new method (e.g. online "paid in app") to
  PaymentMethod needs no change here.
"""

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db.models import Avg, Case, CharField, Count, DurationField, ExpressionWrapper, F, Max, Q, Sum, Value, When

from .models import Order, OrderStatus, PaymentMethod, PaymentStatus
from .totals import with_totals

# Explicit rather than read from settings.TIME_ZONE (which is the same value
# today): a restaurant's "day" is a property of where the restaurant is,
# and must not silently shift if the server's default TZ setting is ever
# changed for some unrelated reason.
REPORT_TIMEZONE = ZoneInfo("Europe/Berlin")

# Statuses that are "still happening" — shown as a count so an owner
# closing up knows the day's money isn't final yet.
IN_PROGRESS_STATUSES = [OrderStatus.PLACED, OrderStatus.CONFIRMED, OrderStatus.OUT_FOR_DELIVERY]

# Methods where the driver physically collects the money at the door — the
# per-driver section's "to collect" figures only make sense for these. A
# future online/in-app method must NOT be added here (that money never
# passes through the driver's hands).
COLLECTED_ON_DELIVERY_METHODS = {PaymentMethod.CASH, PaymentMethod.CARD}

# A "Paid in app" order whose capture failed (see services._attempt_capture)
# was collected at the door after all — it gets its own row, counted as
# collected on delivery, so it never hides inside the online total the
# restaurant receives via Stripe. Not a PaymentMethod value: it's derived
# per report from (payment_method, payment_status).
ONLINE_CAPTURE_FAILED = "online_capture_failed"
COLLECTED_ON_DELIVERY_METHODS = COLLECTED_ON_DELIVERY_METHODS | {ONLINE_CAPTURE_FAILED}
EXTRA_METHOD_LABELS = {ONLINE_CAPTURE_FAILED: "Paid in app — payment failed, collected at the door"}

ZERO = Decimal("0.00")


def today_in_report_timezone() -> date:
    return datetime.now(REPORT_TIMEZONE).date()


def day_bounds(day: date) -> tuple[datetime, datetime]:
    """[start, end) of `day` as aware datetimes — local midnight to the
    next local midnight, so DST days come out 23h/25h long, correctly."""
    start = datetime.combine(day, time.min, tzinfo=REPORT_TIMEZONE)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=REPORT_TIMEZONE)
    return start, end


def _money(value) -> str:
    # Strings, not floats, on the wire — same as every DRF DecimalField
    # this dashboard already consumes (prices, discount_amount), so the
    # frontend renders them exactly as it renders those.
    return str((value or ZERO).quantize(Decimal("0.01")))


def _seconds(duration: timedelta | None) -> int | None:
    return None if duration is None else round(duration.total_seconds())


def _method_label(method: str) -> str:
    # English fallback label straight from the model's choices — the
    # dashboard prefers its own localized string per method, and only uses
    # this for a method it doesn't know yet.
    if method in EXTRA_METHOD_LABELS:
        return EXTRA_METHOD_LABELS[method]
    return PaymentMethod(method).label if method in PaymentMethod.values else method


def _ordered_methods(present: set[str]) -> list[str]:
    known = list(PaymentMethod.values)
    return known + sorted(present - set(known))


def build_daily_report(restaurant, day: date) -> dict:
    start, end = day_bounds(day)
    day_orders = Order.objects.filter(restaurant=restaurant, placed_at__gte=start, placed_at__lt=end)

    # --- Order counts by status (one GROUP BY query) ---
    status_counts = {row["status"]: row["n"] for row in day_orders.values("status").annotate(n=Count("id"))}
    orders = {
        "delivered": status_counts.get(OrderStatus.DELIVERED, 0),
        "refused": status_counts.get(OrderStatus.REFUSED, 0),
        "cancelled": status_counts.get(OrderStatus.CANCELLED, 0),
        "expired": status_counts.get(OrderStatus.EXPIRED, 0),
        "in_progress": sum(status_counts.get(s, 0) for s in IN_PROGRESS_STATUSES),
        "total": sum(status_counts.values()),
    }

    # --- Money: delivered orders, grouped by (driver, payment method) in
    # one aggregate query; every other money figure below is a sum over
    # these groups, so the per-method, per-driver and overall totals are
    # guaranteed to reconcile with each other to the cent. ---
    effective_method = Case(
        When(
            Q(payment_method=PaymentMethod.ONLINE)
            & Q(payment_status__in=[PaymentStatus.CAPTURE_FAILED, PaymentStatus.CAPTURE_REVIEW]),
            then=Value(ONLINE_CAPTURE_FAILED),
        ),
        default=F("payment_method"),
        output_field=CharField(),
    )
    groups = list(
        with_totals(day_orders.filter(status=OrderStatus.DELIVERED))
        .annotate(report_method=effective_method)
        .values("driver_id", "driver__name", "report_method")
        .annotate(
            n=Count("id"),
            gross=Sum("food_subtotal"),
            discounts=Sum("discount_amount"),
            net=Sum("net_total"),
        )
        .order_by()
    )

    for g in groups:
        g["payment_method"] = g.pop("report_method")
    methods = _ordered_methods({g["payment_method"] for g in groups})

    by_method = {m: {"orders": 0, "gross": ZERO, "discounts": ZERO, "net": ZERO} for m in methods}
    drivers: dict[int | None, dict] = {}
    for g in groups:
        bucket = by_method[g["payment_method"]]
        bucket["orders"] += g["n"]
        bucket["gross"] += g["gross"] or ZERO
        bucket["discounts"] += g["discounts"] or ZERO
        bucket["net"] += g["net"] or ZERO

        driver = drivers.setdefault(
            g["driver_id"],
            {
                "driver_id": g["driver_id"],
                # None (not a translated "No driver" string) — the
                # dashboard localizes it; the API stays language-neutral.
                "name": g["driver__name"],
                "deliveries": 0,
                "net": ZERO,
                "by_method": {m: {"orders": 0, "net": ZERO} for m in methods},
            },
        )
        driver["deliveries"] += g["n"]
        driver["net"] += g["net"] or ZERO
        driver["by_method"][g["payment_method"]]["orders"] += g["n"]
        driver["by_method"][g["payment_method"]]["net"] += g["net"] or ZERO

    gross = sum((b["gross"] for b in by_method.values()), ZERO)
    discounts = sum((b["discounts"] for b in by_method.values()), ZERO)
    net = sum((b["net"] for b in by_method.values()), ZERO)

    # Named drivers alphabetically, then "No driver" last — it's the
    # exception row an owner should notice, not one to sort into the middle.
    driver_rows = sorted(drivers.values(), key=lambda d: (d["driver_id"] is None, (d["name"] or "").lower()))

    # --- Service times, over every order of the day that reached the
    # relevant milestone (whatever its final status — a confirmed order
    # still out for delivery says something real about acceptance speed). ---
    def _duration_stats(qs, start_field, end_field):
        delta = ExpressionWrapper(F(end_field) - F(start_field), output_field=DurationField())
        stats = qs.filter(**{f"{start_field}__isnull": False, f"{end_field}__isnull": False}).aggregate(
            n=Count("id"), avg=Avg(delta), max=Max(delta)
        )
        return {"orders": stats["n"], "avg_seconds": _seconds(stats["avg"]), "max_seconds": _seconds(stats["max"])}

    return {
        "date": day.isoformat(),
        "timezone": str(REPORT_TIMEZONE),
        "is_today": day == today_in_report_timezone(),
        "orders": orders,
        "money": {"gross": _money(gross), "discounts": _money(discounts), "net": _money(net)},
        "payment_methods": [
            {
                "method": m,
                "label": _method_label(m),
                "collected_on_delivery": m in COLLECTED_ON_DELIVERY_METHODS,
                "orders": by_method[m]["orders"],
                "gross": _money(by_method[m]["gross"]),
                "discounts": _money(by_method[m]["discounts"]),
                "net": _money(by_method[m]["net"]),
            }
            for m in methods
        ],
        "drivers": [
            {
                "driver_id": d["driver_id"],
                "name": d["name"],
                "deliveries": d["deliveries"],
                "net": _money(d["net"]),
                # Spelled out explicitly (not just left inside by_method)
                # because it's *the* closing-time reconciliation number.
                "cash_to_collect": _money(d["by_method"][PaymentMethod.CASH]["net"]),
                "by_method": [
                    {"method": m, "orders": d["by_method"][m]["orders"], "net": _money(d["by_method"][m]["net"])}
                    for m in methods
                ],
            }
            for d in driver_rows
        ],
        "service": {
            "placed_to_confirmed": _duration_stats(day_orders, "placed_at", "confirmed_at"),
            "confirmed_to_delivered": _duration_stats(day_orders, "confirmed_at", "delivered_at"),
        },
    }
