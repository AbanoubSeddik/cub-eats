"""Aggregates over ratings/reports, shared by the restaurant dashboard
(Analytics + History) and the founder metrics page.

Definitions (one place, so dashboard and founder page agree):
- "order rating" = the payer's rating (OrderRating.student == Order.student).
  Group members' own ratings are stored (admin) but never counted here.
- satisfaction = 👍 order ratings / all order ratings.
- coverage = delivered orders with an order rating / delivered orders.
- complaints = problem reports that were not rejected (a rejected report
  was judged unfounded — it shouldn't count against the restaurant).
"""

from datetime import timedelta

from django.conf import settings
from django.db.models import Count, F, Q
from django.utils import timezone

from apps.orders.models import Order, OrderStatus

from .models import OrderRating, ProblemReport, ProblemStatus, RatingValue


def payer_ratings():
    return OrderRating.objects.filter(student_id=F("order__student_id"))


def counted_reports():
    return ProblemReport.objects.exclude(status=ProblemStatus.REJECTED)


def _rate(part, whole):
    return round(part / whole, 4) if whole else None


def restaurant_feedback_summary(restaurant, now=None):
    """Restaurant Analytics: last FEEDBACK_ANALYTICS_WINDOW_DAYS days, by
    the order's delivered_at (ratings/reports only exist for delivered or
    out-for-delivery orders; a report filed on an order that was never
    marked delivered is counted by its report date)."""
    now = now or timezone.now()
    days = settings.FEEDBACK_ANALYTICS_WINDOW_DAYS
    since = now - timedelta(days=days)

    delivered = Order.objects.filter(restaurant=restaurant, status=OrderStatus.DELIVERED, delivered_at__gte=since)
    ratings = payer_ratings().filter(order__in=delivered)
    counts = ratings.aggregate(total=Count("id"), up=Count("id", filter=Q(value=RatingValue.UP)))
    delivered_count = delivered.count()

    down_tags = {}
    for tags in ratings.filter(value=RatingValue.DOWN).values_list("tags", flat=True):
        for tag in tags:
            down_tags[tag] = down_tags.get(tag, 0) + 1

    reports = counted_reports().filter(order__restaurant=restaurant, created_at__gte=since)
    categories = list(reports.values("category").annotate(count=Count("id")).order_by("-count", "category"))

    return {
        "window_days": days,
        "delivered_orders": delivered_count,
        "rated_orders": counts["total"],
        "thumbs_up": counts["up"],
        "thumbs_down": counts["total"] - counts["up"],
        "thumbs_up_rate": _rate(counts["up"], counts["total"]),
        "rating_coverage": _rate(counts["total"], delivered_count),
        "problem_reports": sum(c["count"] for c in categories),
        "top_complaints": categories[:5],
        "top_down_tags": [
            {"tag": tag, "count": n} for tag, n in sorted(down_tags.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
        ],
    }


def order_feedback_for_restaurant(restaurant, order_ids):
    """History tab: per order, the order rating (value + tags — never the
    comment) and the most recent problem report's category/status (never
    the description or photo)."""
    orders = Order.objects.filter(restaurant=restaurant, pk__in=order_ids).values_list("pk", flat=True)
    result = {pk: {"rating": None, "problem": None} for pk in orders}
    for rating in payer_ratings().filter(order_id__in=result.keys()).only("order_id", "value", "tags"):
        result[rating.order_id]["rating"] = {"value": rating.value, "tags": rating.tags}
    for report in ProblemReport.objects.filter(order_id__in=result.keys()).order_by("created_at"):
        # Later reports overwrite earlier ones → the latest wins.
        result[report.order_id]["problem"] = {"category": report.category, "status": report.status}
    return result


def founder_satisfaction(orders_qs):
    """Per restaurant for the founder metrics page, over the period's
    orders (`orders_qs` = orders placed in the period). Returns
    {restaurant_id: {...}} and a totals dict."""
    delivered = orders_qs.filter(status=OrderStatus.DELIVERED)
    per = {}

    def row(rid):
        return per.setdefault(rid, {"delivered": 0, "rated": 0, "up": 0, "reports": 0, "categories": {}})

    for r in delivered.values("restaurant_id").annotate(n=Count("id")).order_by():
        row(r["restaurant_id"])["delivered"] = r["n"]
    for r in (
        payer_ratings().filter(order__in=delivered).values("order__restaurant_id")
        .annotate(n=Count("id"), up=Count("id", filter=Q(value=RatingValue.UP))).order_by()
    ):
        target = row(r["order__restaurant_id"])
        target["rated"], target["up"] = r["n"], r["up"]
    for r in (
        counted_reports().filter(order__in=orders_qs).values("order__restaurant_id", "category")
        .annotate(n=Count("id")).order_by()
    ):
        target = row(r["order__restaurant_id"])
        target["reports"] += r["n"]
        target["categories"][r["category"]] = r["n"]

    totals = {"delivered": 0, "rated": 0, "up": 0, "reports": 0, "categories": {}}
    for data in per.values():
        for key in ("delivered", "rated", "up", "reports"):
            totals[key] += data[key]
        for cat, n in data["categories"].items():
            totals["categories"][cat] = totals["categories"].get(cat, 0) + n
    for data in [*per.values(), totals]:
        data["thumbs_up_rate"] = _rate(data["up"], data["rated"])
        data["coverage"] = _rate(data["rated"], data["delivered"])
        data["report_rate"] = _rate(data["reports"], data["delivered"])
        data["top_categories"] = sorted(data["categories"].items(), key=lambda kv: (-kv[1], kv[0]))[:3]
    return per, totals
