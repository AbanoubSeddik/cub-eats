from apps.orders.models import Order


class FounderMetrics(Order):
    """No table of its own — a proxy over Order that exists only so the
    founder metrics dashboard (apps/metrics/admin.py) gets a Django admin
    entry: an admin-index link, the admin's own staff login, and a
    `metrics.view_foundermetrics` permission to grant to non-superuser
    staff. Nothing ever reads or writes orders through this class."""

    class Meta:
        proxy = True
        verbose_name = "Founder metrics dashboard"
        verbose_name_plural = "Founder metrics dashboard"
        # Only the view permission is meaningful; add/change/delete are
        # refused by the ModelAdmin regardless.
        default_permissions = ("view",)
