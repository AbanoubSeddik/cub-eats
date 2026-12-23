"""Founder metrics dashboard, mounted inside Django admin.

Registered as the (only) admin page of the FounderMetrics proxy model, so:
- it lives wherever admin.site is mounted (no new URL in config/urls.py,
  no DRF endpoint, nothing public);
- every view goes through `admin_site.admin_view` → the admin's own login
  (anonymous and non-staff users are redirected to the admin login page);
- on top of that, the user needs the `metrics.view_foundermetrics`
  permission (superusers have it implicitly) — a staff account given only
  "edit restaurants" can't see platform money. Deny by default.
- it shows up on the admin index under "Founder metrics" like any model.
"""

import csv

from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.template.response import TemplateResponse
from django.urls import path, reverse

from . import metrics
from .charts import orders_per_day_svg
from .models import FounderMetrics

# Cells a spreadsheet would evaluate as a formula (CSV injection) — a
# restaurant name is the only free text in the export.
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _csv_cell(value):
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:.4f}"
    text = str(value)
    if text.startswith(_FORMULA_PREFIXES):
        return "'" + text
    return text


@admin.register(FounderMetrics)
class FounderMetricsAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_urls(self):
        info = self.opts.app_label, self.opts.model_name
        return [
            path("", self.admin_site.admin_view(self.dashboard_view), name="%s_%s_changelist" % info),
            path("export.csv", self.admin_site.admin_view(self.export_csv_view), name="%s_%s_export" % info),
        ]

    def _check(self, request):
        if not self.has_view_permission(request):
            raise PermissionDenied

    def dashboard_view(self, request):
        self._check(request)
        period, error = metrics.parse_period(request.GET)
        data = metrics.build_dashboard(period)
        export_url = reverse("admin:metrics_foundermetrics_export") + "?" + period.as_query()
        context = {
            **self.admin_site.each_context(request),
            "title": "Founder metrics",
            "subtitle": None,
            "opts": self.opts,
            "has_view_permission": True,
            "period_error": error,
            "presets": metrics.PRESET_DAYS,
            "chart_svg": orders_per_day_svg(data["daily"]),
            "export_url": export_url,
            **data,
        }
        return TemplateResponse(request, "admin/metrics/dashboard.html", context)

    def export_csv_view(self, request):
        self._check(request)
        period, _error = metrics.parse_period(request.GET)
        table = metrics.restaurant_table(period)
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        filename = f"cubeats-restaurants-{period.start.isoformat()}-to-{period.end.isoformat()}.csv"
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        response["Cache-Control"] = "no-store"
        writer = csv.writer(response)
        writer.writerow(["period_start", "period_end", "restaurant"] + [h for _k, h in metrics.RESTAURANT_COLUMNS])
        for row in table:
            writer.writerow(
                [period.start.isoformat(), period.end.isoformat(), _csv_cell(row["name"])]
                + [_csv_cell(row[k]) for k, _h in metrics.RESTAURANT_COLUMNS]
            )
        return response
