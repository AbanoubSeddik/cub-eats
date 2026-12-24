"""Founder metrics — "is the pilot working?". The numbers behind the staff-only
admin page in apps/metrics/admin.py (see CLAUDE.md's "Founder metrics
dashboard" section for the product-level definitions).

Rules, shared with the restaurant end-of-day report (apps/orders/reports.py)
so the two never disagree:

- **An order belongs to the Europe/Berlin day it was placed on** (`placed_at`),
  for every period-scoped number here — counts, money, students, funnels. A
  period is [local midnight of `start`, local midnight after `end`), so DST
  days are 23h/25h long.
- **Food money (GMV) = food net of delivered orders only**, from the order's
  own snapshot via apps/orders/totals.with_totals() — never live menu prices.
- **Students = the paying student on Order.student** (for a group order that's
  the host; group members who only added food aren't customers of record).

Everything is aggregated in Postgres (GROUP BY / FILTER / percentile_cont);
Python only reshapes the handful of grouped rows that come back. At pilot
scale (thousands of orders) every query is a sub-millisecond-to-few-ms scan,
so no extra index was added — Order already has FK indexes on student and
restaurant; add `Index(fields=["placed_at"])` on Order if this ever gets slow.

Estimated Stripe fees (real fees aren't stored on our side — they live on
the Stripe balance transaction): for every order whose charge was actually
captured (`payment_status=captured`), estimate

    fee = round(online_amount × STRIPE_FEE_PERCENT / 100 + STRIPE_FEE_FIXED, 2)

with Stripe's standard EEA-card price for Germany (1.5 % + €0.25). The
platform pays this on both kinds of charge: the fee-only PaymentIntent of a
cash/card order (the platform is merchant) and the "Pay now" destination
charge (on destination charges the platform's balance pays Stripe's fee).
Refunds don't return Stripe's fee, so refunded captures stay in the estimate.
Not included: non-EEA/premium card surcharges, Connect Express account fees
(per active account per month) and per-payout fees — check the Stripe
dashboard for the real figure.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from django.conf import settings
from django.db.models import (
    Aggregate,
    Avg,
    Count,
    DateTimeField,
    DecimalField,
    DurationField,
    Exists,
    ExpressionWrapper,
    F,
    OuterRef,
    Q,
    Subquery,
    Sum,
    Value,
)
from django.db.models.functions import Coalesce, Round, TruncDate, TruncWeek
from django.utils import timezone

from apps.groups.models import GroupOrder, GroupStatus
from apps.orders.models import Order, OrderSource, OrderStatus, PaymentMethod, PaymentStatus, RefundStatus
from apps.orders.reports import REPORT_TIMEZONE, day_bounds, today_in_report_timezone
from apps.orders.totals import MONEY_FIELD, with_totals
from apps.payments.models import PaymentAttempt, PaymentAttemptOutcome
from apps.restaurants.models import Restaurant
from apps.students.models import Student

TZ = REPORT_TIMEZONE
ZERO = Decimal("0.00")

PRESET_DAYS = (7, 30, 90)
DEFAULT_PRESET_DAYS = 30
MAX_RANGE_DAYS = 366

RETENTION_WINDOW_DAYS = 14

# Stripe's standard price for EEA cards in Germany — see module docstring.
STRIPE_FEE_PERCENT = Decimal("1.5")
STRIPE_FEE_FIXED = Decimal("0.25")

# Health thresholds (minutes). Overridable from settings without a code
# change; the defaults sit above the escalation SMS (2 min) and below
# auto-expiry (ORDER_EXPIRY_MINUTES, 8) for `placed`, so a row here means
# "a student is waiting and the restaurant has ignored the alarm and SMS".
def _threshold(name, default):
    return int(getattr(settings, name, default))


def stuck_thresholds():
    return {
        OrderStatus.PLACED: _threshold("METRICS_STUCK_PLACED_MINUTES", 5),
        OrderStatus.CONFIRMED: _threshold("METRICS_STUCK_CONFIRMED_MINUTES", 60),
        OrderStatus.OUT_FOR_DELIVERY: _threshold("METRICS_STUCK_OUT_FOR_DELIVERY_MINUTES", 60),
    }


# A *_pending payment/refund state normally resolves within seconds of the
# transition; older than this means the process died mid-way.
PENDING_PAYMENT_GRACE_MINUTES = 5
HEALTH_ROW_LIMIT = 50


class Median(Aggregate):
    """Postgres `percentile_cont(0.5) WITHIN GROUP (ORDER BY …)` — works on
    intervals directly; NULLs (orders that never reached the milestone) are
    ignored, exactly like Avg."""

    function = "percentile_cont"
    template = "%(function)s(0.5) WITHIN GROUP (ORDER BY %(expressions)s)"
    output_field = DurationField()
    allow_distinct = False


def _delta(end_field, start_field="placed_at"):
    return ExpressionWrapper(F(end_field) - F(start_field), output_field=DurationField())


# --- Period -----------------------------------------------------------------


@dataclass(frozen=True)
class Period:
    start: date  # inclusive, Berlin calendar day
    end: date  # inclusive
    preset: int | None  # 7/30/90, or None for a custom range

    @property
    def bounds(self) -> tuple[datetime, datetime]:
        return day_bounds(self.start)[0], day_bounds(self.end)[1]

    @property
    def days(self) -> list[date]:
        return [self.start + timedelta(days=i) for i in range((self.end - self.start).days + 1)]

    def as_query(self) -> str:
        if self.preset:
            return f"days={self.preset}"
        return f"start={self.start.isoformat()}&end={self.end.isoformat()}"


def preset_period(days: int, today: date | None = None) -> Period:
    today = today or today_in_report_timezone()
    return Period(start=today - timedelta(days=days - 1), end=today, preset=days)


def parse_period(params, today: date | None = None) -> tuple[Period, str | None]:
    """`?days=7|30|90` (default 30, ending today) or `?start=YYYY-MM-DD&end=YYYY-MM-DD`
    (inclusive, Berlin days). Anything invalid falls back to the default with a
    message — this is an internal page, a 400 would only get in the way."""
    today = today or today_in_report_timezone()
    default = preset_period(DEFAULT_PRESET_DAYS, today)
    start_raw, end_raw = (params.get("start") or "").strip(), (params.get("end") or "").strip()
    if start_raw or end_raw:
        try:
            start, end = date.fromisoformat(start_raw), date.fromisoformat(end_raw)
            if len(start_raw) != 10 or len(end_raw) != 10:
                raise ValueError
        except ValueError:
            return default, "Custom range needs both dates as YYYY-MM-DD — showing the last 30 days."
        if start > end:
            return default, "Start date is after end date — showing the last 30 days."
        if (end - start).days + 1 > MAX_RANGE_DAYS:
            return default, f"Custom range is limited to {MAX_RANGE_DAYS} days — showing the last 30 days."
        return Period(start=start, end=end, preset=None), None
    days_raw = params.get("days")
    if days_raw is None:
        return default, None
    try:
        days = int(days_raw)
    except (TypeError, ValueError):
        days = None
    if days not in PRESET_DAYS:
        return default, "Unknown period — showing the last 30 days."
    return preset_period(days, today), None


# --- Helpers ----------------------------------------------------------------


def _rate(part, whole):
    return None if not whole else part / whole


def _money(value) -> Decimal:
    return (value or ZERO).quantize(Decimal("0.01"))


def period_orders(period: Period):
    start, end = period.bounds
    return Order.objects.filter(placed_at__gte=start, placed_at__lt=end)


def _first_order_at():
    return Subquery(
        Order.objects.filter(student=OuterRef("pk")).order_by("placed_at").values("placed_at")[:1],
        output_field=DateTimeField(),
    )


# --- Sections ---------------------------------------------------------------


def daily_series(period: Period) -> list[dict]:
    rows = (
        period_orders(period)
        .annotate(day=TruncDate("placed_at", tzinfo=TZ))
        .values("day")
        .annotate(placed=Count("id"), delivered=Count("id", filter=Q(status=OrderStatus.DELIVERED)))
        .order_by()
    )
    by_day = {r["day"]: r for r in rows}
    return [
        {"day": d, "placed": by_day.get(d, {}).get("placed", 0), "delivered": by_day.get(d, {}).get("delivered", 0)}
        for d in period.days
    ]


def overview(period: Period) -> dict:
    qs = period_orders(period)
    counts = qs.aggregate(
        orders=Count("id"),
        delivered=Count("id", filter=Q(status=OrderStatus.DELIVERED)),
        in_progress=Count(
            "id", filter=Q(status__in=[OrderStatus.PLACED, OrderStatus.CONFIRMED, OrderStatus.OUT_FOR_DELIVERY])
        ),
    )
    gmv = with_totals(qs.filter(status=OrderStatus.DELIVERED)).aggregate(gmv=Sum("net_total"))["gmv"]
    counts["delivered_rate"] = _rate(counts["delivered"], counts["orders"])
    counts["gmv"] = _money(gmv)
    counts["avg_basket"] = _money(gmv / counts["delivered"]) if counts["delivered"] else None
    return counts


def student_metrics(period: Period, now: datetime | None = None) -> dict:
    now = now or timezone.now()
    start, end = period.bounds
    qs = period_orders(period)

    active = (
        Student.objects.filter(pk__in=qs.values("student_id"))
        .annotate(first_at=_first_order_at())
        .aggregate(active=Count("id"), new=Count("id", filter=Q(first_at__gte=start)))
    )
    active["returning"] = active["active"] - active["new"]

    # Repeat rate: of students with ≥1 delivered order in the period, how
    # many had ≥2. Aggregating over an aggregate annotation — Django wraps
    # the GROUP BY in a subquery.
    delivered_per_student = (
        Student.objects.filter(orders__in=qs.filter(status=OrderStatus.DELIVERED))
        .annotate(n=Count("orders"))
        .aggregate(with_delivery=Count("id"), repeaters=Count("id", filter=Q(n__gte=2)))
    )
    repeat = {
        "with_delivery": delivered_per_student["with_delivery"],
        "repeaters": delivered_per_student["repeaters"],
        "rate": _rate(delivered_per_student["repeaters"], delivered_per_student["with_delivery"]),
    }

    # Retention: students whose first-ever order (any status) falls in the
    # period, grouped by the Berlin ISO week (Mon–Sun) of that first order;
    # "retained" = placed another order (any status) within 14 days after it.
    window = timedelta(days=RETENTION_WINDOW_DAYS)
    ordered_again = Order.objects.filter(
        student=OuterRef("pk"),
        placed_at__gt=OuterRef("first_at"),
        placed_at__lte=ExpressionWrapper(OuterRef("first_at") + window, output_field=DateTimeField()),
    )
    cohorts = (
        Student.objects.annotate(first_at=_first_order_at())
        .filter(first_at__gte=start, first_at__lt=end)
        .annotate(came_back=Exists(ordered_again), week=TruncWeek("first_at", tzinfo=TZ))
        .values("week")
        .annotate(
            students=Count("id"),
            retained=Count("id", filter=Q(came_back=True)),
        )
        .order_by("week")
    )
    rows = []
    for c in cohorts:
        week_start = c["week"].astimezone(TZ).date()
        week_end_bound = day_bounds(week_start + timedelta(days=6))[1]
        rows.append(
            {
                "week_start": week_start,
                "students": c["students"],
                "retained": c["retained"],
                "rate": _rate(c["retained"], c["students"]),
                # The last possible first order of the week still has its
                # 14-day window open → the number can still go up.
                "maturing": week_end_bound + window > now,
            }
        )
    return {"active": active, "repeat": repeat, "cohorts": rows}


RESTAURANT_COLUMNS = [
    # (key, CSV header)
    ("orders", "orders"),
    ("delivered", "delivered"),
    ("refused", "refused"),
    ("cancelled", "cancelled"),
    ("expired", "expired"),
    ("in_progress", "in_progress"),
    ("refused_rate", "refused_rate"),
    ("cancelled_rate", "cancelled_rate"),
    ("expired_rate", "expired_rate"),
    ("median_accept_seconds", "median_accept_seconds"),
    ("median_delivery_seconds", "median_delivery_seconds"),
    ("gmv", "gmv_food_net_eur"),
    ("pay_now", "pay_now_orders"),
    ("pay_now_share", "pay_now_share"),
    ("on_delivery", "on_delivery_orders"),
    ("escalation_sms", "escalation_sms"),
    ("wa_orders", "whatsapp_link_orders"),
    ("wa_delivered", "whatsapp_link_delivered"),
    ("other_orders", "other_orders"),
    ("other_delivered", "other_delivered"),
]


def restaurants_by_name(qs=None):
    """Restaurants in a machine-independent name order. Postgres ORDER BY
    uses the OS collation (glibc's en_US ignores punctuation, macOS's
    doesn't), so the same data would sort differently in CI and locally."""
    qs = Restaurant.objects.all() if qs is None else qs
    return sorted(qs, key=lambda x: (x.name.casefold(), x.id))


def restaurant_table(period: Period) -> list[dict]:
    qs = period_orders(period)
    wa = Q(source=OrderSource.WHATSAPP)
    delivered = Q(status=OrderStatus.DELIVERED)
    rows = {
        r["restaurant_id"]: r
        for r in qs.values("restaurant_id")
        .annotate(
            orders=Count("id"),
            delivered=Count("id", filter=delivered),
            refused=Count("id", filter=Q(status=OrderStatus.REFUSED)),
            cancelled=Count("id", filter=Q(status=OrderStatus.CANCELLED)),
            expired=Count("id", filter=Q(status=OrderStatus.EXPIRED)),
            pay_now=Count("id", filter=Q(payment_method=PaymentMethod.ONLINE)),
            escalation_sms=Count("id", filter=Q(escalation_sms_sent_at__isnull=False)),
            wa_orders=Count("id", filter=wa),
            wa_delivered=Count("id", filter=wa & delivered),
            median_accept=Median(_delta("confirmed_at")),
            median_delivery=Median(_delta("delivered_at")),
        )
        .order_by()
    }
    gmv = {
        r["restaurant_id"]: r["gmv"]
        for r in with_totals(qs.filter(delivered)).values("restaurant_id").annotate(gmv=Sum("net_total")).order_by()
    }

    table = []
    for restaurant in restaurants_by_name(Restaurant.objects.only("id", "name")):
        r = rows.get(restaurant.id) or {}
        orders = r.get("orders", 0)
        row = {
            "restaurant_id": restaurant.id,
            "name": restaurant.name,
            "orders": orders,
            "delivered": r.get("delivered", 0),
            "refused": r.get("refused", 0),
            "cancelled": r.get("cancelled", 0),
            "expired": r.get("expired", 0),
            "pay_now": r.get("pay_now", 0),
            "escalation_sms": r.get("escalation_sms", 0),
            "wa_orders": r.get("wa_orders", 0),
            "wa_delivered": r.get("wa_delivered", 0),
            "median_accept_seconds": _seconds(r.get("median_accept")),
            "median_delivery_seconds": _seconds(r.get("median_delivery")),
            "gmv": _money(gmv.get(restaurant.id)),
        }
        row["in_progress"] = orders - row["delivered"] - row["refused"] - row["cancelled"] - row["expired"]
        row["on_delivery"] = orders - row["pay_now"]
        row["other_orders"] = orders - row["wa_orders"]
        row["other_delivered"] = row["delivered"] - row["wa_delivered"]
        for key in ("refused", "cancelled", "expired"):
            row[f"{key}_rate"] = _rate(row[key], orders)
        row["pay_now_share"] = _rate(row["pay_now"], orders)
        row["wa_delivered_rate"] = _rate(row["wa_delivered"], row["wa_orders"])
        row["other_delivered_rate"] = _rate(row["other_delivered"], row["other_orders"])
        table.append(row)
    return table


def restaurant_totals(table: list[dict]) -> dict:
    keys = ["orders", "delivered", "refused", "cancelled", "expired", "in_progress", "pay_now", "on_delivery",
            "escalation_sms", "wa_orders", "wa_delivered", "other_orders", "other_delivered"]
    totals = {k: sum(r[k] for r in table) for k in keys}
    totals["gmv"] = sum((r["gmv"] for r in table), ZERO)
    totals["wa_delivered_rate"] = _rate(totals["wa_delivered"], totals["wa_orders"])
    totals["other_delivered_rate"] = _rate(totals["other_delivered"], totals["other_orders"])
    return totals


def _seconds(duration: timedelta | None) -> int | None:
    return None if duration is None else round(duration.total_seconds())


def group_metrics(period: Period) -> dict:
    start, end = period.bounds
    qs = period_orders(period)
    total = qs.count()
    linked = GroupOrder.objects.filter(order__in=qs)
    stats = linked.annotate(m=Count("members")).aggregate(n=Count("id"), avg_members=Avg("m"))
    sessions = {
        r["status"]: r["n"]
        for r in GroupOrder.objects.filter(created_at__gte=start, created_at__lt=end)
        .values("status").annotate(n=Count("id")).order_by()
    }
    return {
        "orders": stats["n"],
        "avg_members": stats["avg_members"],
        "share": _rate(stats["n"], total),
        "sessions_started": sum(sessions.values()),
        "sessions": {s.value: sessions.get(s.value, 0) for s in GroupStatus},
        "session_labels": {s.value: s.label for s in GroupStatus},
    }


def slot_metrics(period: Period) -> dict:
    c = period_orders(period).aggregate(
        orders=Count("id"), scheduled=Count("id", filter=Q(scheduled_for__isnull=False))
    )
    asap = c["orders"] - c["scheduled"]
    return {
        "scheduled": c["scheduled"],
        "asap": asap,
        "scheduled_share": _rate(c["scheduled"], c["orders"]),
        "asap_share": _rate(asap, c["orders"]),
    }


# Within this many minutes after ready_at counts as "on time".
READY_ON_TIME_MINUTES = 5


def ready_time_metrics(period: Period) -> dict:
    """Prep-time accuracy (see CLAUDE.md "Prep time & estimated arrival"):
    how late food actually left (out_for_delivery_at) versus the ready time.
    Two baselines: the **promised** ready time chosen at accept (the first
    OrderReadyTimeEvent) — the honest one, "+10 min" can't hide misses — and
    the **final** Order.ready_at after any adjustments. Medians in minutes,
    negative = early. Only orders placed in the period that were accepted
    with a ready time and dispatched."""
    from apps.orders.models import OrderReadyTimeEvent, ReadyTimeEventKind

    promised = OrderReadyTimeEvent.objects.filter(
        order=OuterRef("pk"), kind=ReadyTimeEventKind.ACCEPTED,
    ).order_by("created_at").values("ready_at")[:1]
    qs = period_orders(period).filter(ready_at__isnull=False, out_for_delivery_at__isnull=False).annotate(
        promised_ready_at=Subquery(promised),
    )
    late_final = ExpressionWrapper(F("out_for_delivery_at") - F("ready_at"), output_field=DurationField())
    late_promised = ExpressionWrapper(F("out_for_delivery_at") - F("promised_ready_at"), output_field=DurationField())
    on_time = timedelta(minutes=READY_ON_TIME_MINUTES)
    c = qs.aggregate(
        orders=Count("id"),
        median_late_promised=Median(late_promised),
        median_late_final=Median(late_final),
        on_time=Count("id", filter=Q(out_for_delivery_at__lte=F("promised_ready_at") + on_time)),
        adjusted=Count("id", filter=~Q(ready_at=F("promised_ready_at"))),
    )

    def minutes(duration):
        return None if duration is None else round(duration.total_seconds() / 60, 1)

    return {
        "orders": c["orders"],
        "median_late_promised_minutes": minutes(c["median_late_promised"]),
        "median_late_final_minutes": minutes(c["median_late_final"]),
        "on_time": c["on_time"],
        "on_time_share": _rate(c["on_time"], c["orders"]),
        "adjusted": c["adjusted"],
        "on_time_minutes": READY_ON_TIME_MINUTES,
    }


def stripe_fee_expression():
    pct = Value(STRIPE_FEE_PERCENT / 100, output_field=DecimalField(max_digits=6, decimal_places=4))
    fixed = Value(STRIPE_FEE_FIXED, output_field=MONEY_FIELD)
    return Round(
        ExpressionWrapper(Coalesce(F("online_amount"), Value(ZERO)) * pct + fixed, output_field=MONEY_FIELD),
        2,
        output_field=MONEY_FIELD,
    )


def money_metrics(period: Period) -> dict:
    start, end = period.bounds
    qs = period_orders(period)
    captured = Q(payment_status=PaymentStatus.CAPTURED)
    not_refunded = ~Q(refund_status=RefundStatus.SUCCEEDED)
    online_captured = captured & Q(payment_method=PaymentMethod.ONLINE)
    agg = qs.annotate(stripe_fee=stripe_fee_expression()).aggregate(
        fee_revenue=Sum("service_fee_amount", filter=captured & not_refunded),
        fee_refunded=Sum("service_fee_amount", filter=captured & Q(refund_status=RefundStatus.SUCCEEDED)),
        captured_charges=Count("id", filter=captured),
        stripe_fees=Sum("stripe_fee", filter=captured),
        pay_now_volume=Sum("online_amount", filter=online_captured),
        pay_now_food=Sum(
            ExpressionWrapper(
                F("online_amount") - Coalesce(F("application_fee_amount"), Value(ZERO)), output_field=MONEY_FIELD
            ),
            filter=online_captured,
        ),
        credits_used=Count("id", filter=Q(service_fee_amount=0)),
        capture_failed=Count("id", filter=Q(payment_status=PaymentStatus.CAPTURE_FAILED)),
        cancel_failed=Count("id", filter=Q(payment_status=PaymentStatus.CANCEL_FAILED)),
        holds_released=Count("id", filter=Q(payment_status=PaymentStatus.CANCELLED)),
        refund_failed=Count("id", filter=Q(refund_status=RefundStatus.FAILED)),
    )
    attempts = {
        r["outcome"]: r["n"]
        for r in PaymentAttempt.objects.filter(created_at__gte=start, created_at__lt=end)
        .values("outcome").annotate(n=Count("id")).order_by()
    }
    fee_revenue = _money(agg["fee_revenue"])
    stripe_fees = _money(agg["stripe_fees"])
    return {
        "fee_revenue": fee_revenue,
        "fee_refunded": _money(agg["fee_refunded"]),
        "captured_charges": agg["captured_charges"],
        "stripe_fees_estimate": stripe_fees,
        "net_after_stripe": fee_revenue - stripe_fees,
        "pay_now_volume": _money(agg["pay_now_volume"]),
        "pay_now_food": _money(agg["pay_now_food"]),
        "credits_used": agg["credits_used"],
        "credits_value": _money(Decimal(settings.SERVICE_FEE_CENTS) / 100 * agg["credits_used"]),
        "capture_failed": agg["capture_failed"],
        "cancel_failed": agg["cancel_failed"],
        "holds_released": agg["holds_released"],
        "refund_failed": agg["refund_failed"],
        "attempts_abandoned": attempts.get(PaymentAttemptOutcome.RELEASED, 0),
        "attempts_release_failed": attempts.get(PaymentAttemptOutcome.RELEASE_FAILED, 0),
        "fee_formula": f"{STRIPE_FEE_PERCENT}% + €{STRIPE_FEE_FIXED} per captured charge",
    }


def health(now: datetime | None = None) -> dict:
    """Current state, independent of the selected period."""
    now = now or timezone.now()
    thresholds = stuck_thresholds()
    since_field = {
        OrderStatus.PLACED: "placed_at",
        OrderStatus.CONFIRMED: "confirmed_at",
        OrderStatus.OUT_FOR_DELIVERY: "out_for_delivery_at",
    }
    stuck_q = Q()
    for status, minutes in thresholds.items():
        stuck_q |= Q(status=status, **{f"{since_field[status]}__lt": now - timedelta(minutes=minutes)})
    stuck = []
    for o in (
        Order.objects.filter(stuck_q).select_related("restaurant").only(
            "id", "order_number", "status", "placed_at", "confirmed_at", "out_for_delivery_at", "restaurant__name"
        ).order_by("placed_at")[:HEALTH_ROW_LIMIT]
    ):
        since = getattr(o, since_field[o.status])
        stuck.append({
            "order": o, "restaurant": o.restaurant.name, "status": o.get_status_display(),
            "minutes": int((now - since).total_seconds() // 60), "threshold": thresholds[o.status],
        })

    grace = now - timedelta(minutes=PENDING_PAYMENT_GRACE_MINUTES)
    payment_q = (
        Q(payment_status__in=[PaymentStatus.CAPTURE_FAILED, PaymentStatus.CANCEL_FAILED])
        | Q(refund_status=RefundStatus.FAILED)
        | (Q(payment_status__in=[PaymentStatus.CAPTURE_PENDING, PaymentStatus.CANCEL_PENDING]) & Q(placed_at__lt=grace))
        | (Q(refund_status=RefundStatus.PENDING) & Q(placed_at__lt=grace))
    )
    payment_qs = Order.objects.filter(payment_q)
    payment_issues = [
        {
            "order": o, "restaurant": o.restaurant.name, "status": o.get_status_display(),
            "payment_status": o.get_payment_status_display(), "refund_status": o.get_refund_status_display(),
            "refund_failed": o.refund_status == RefundStatus.FAILED,
            "reason": o.payment_failure_reason,
        }
        for o in payment_qs.select_related("restaurant").order_by("-placed_at")[:HEALTH_ROW_LIMIT]
    ]
    release_failed = PaymentAttempt.objects.filter(outcome=PaymentAttemptOutcome.RELEASE_FAILED)

    onboarding = []
    for r in restaurants_by_name():
        complete = bool(r.stripe_account_id) and r.stripe_charges_enabled and r.stripe_payouts_enabled and r.stripe_details_submitted
        if complete:
            continue
        missing = [label for ok, label in (
            (r.stripe_details_submitted, "details not submitted"),
            (r.stripe_charges_enabled, "charges disabled"),
            (r.stripe_payouts_enabled, "payouts disabled"),
        ) if not ok]
        onboarding.append({
            "restaurant": r,
            "state": "Not started" if not r.stripe_account_id else "Incomplete",
            "missing": missing if r.stripe_account_id else [],
            "accepts_online_payment": r.accepts_online_payment,
        })

    return {
        "thresholds": [(OrderStatus(k).label, v) for k, v in thresholds.items()],
        "stuck": stuck,
        "stuck_total": Order.objects.filter(stuck_q).count(),
        "payment_issues": payment_issues,
        "payment_issues_total": payment_qs.count(),
        "attempts_release_failed": release_failed.count(),
        "onboarding": onboarding,
        "row_limit": HEALTH_ROW_LIMIT,
    }


def satisfaction_metrics(period: Period) -> dict:
    """Ratings & problem reports per restaurant (apps.feedback): % 👍 of
    payer ratings, rating coverage of delivered orders, report rate and top
    categories — over orders placed in the period. Definitions live in
    apps.feedback.analytics so the restaurant dashboard agrees."""
    from apps.feedback.analytics import founder_satisfaction
    from apps.feedback.models import ProblemCategory

    labels = dict(ProblemCategory.choices)
    per, totals = founder_satisfaction(period_orders(period))
    empty = {"delivered": 0, "rated": 0, "up": 0, "reports": 0, "thumbs_up_rate": None, "coverage": None,
             "report_rate": None, "top_categories": []}
    rows = []
    for restaurant in restaurants_by_name(Restaurant.objects.only("id", "name")):
        data = {**empty, **per.get(restaurant.id, {})}
        data["top_categories"] = [(labels.get(c, c), n) for c, n in data["top_categories"]]
        rows.append({"name": restaurant.name, **data})
    totals["top_categories"] = [(labels.get(c, c), n) for c, n in totals["top_categories"]]
    return {"rows": rows, "totals": totals}


def build_dashboard(period: Period, now: datetime | None = None) -> dict:
    now = now or timezone.now()
    table = restaurant_table(period)
    return {
        "period": period,
        "overview": overview(period),
        "daily": daily_series(period),
        "students": student_metrics(period, now=now),
        "restaurants": table,
        "restaurant_totals": restaurant_totals(table),
        "groups": group_metrics(period),
        "slots": slot_metrics(period),
        "ready_time": ready_time_metrics(period),
        "money": money_metrics(period),
        "satisfaction": satisfaction_metrics(period),
        "health": health(now=now),
        "generated_at": now,
    }
