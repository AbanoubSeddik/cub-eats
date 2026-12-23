"""Server-rendered SVG line chart for "orders per day" — no JavaScript, no
CDN, so it works under any CSP and prints. Colours are CSS custom
properties defined in the dashboard template (light + dark steps of the
same two categorical hues); text uses the admin's own text colours.
Hover: each day has a full-height invisible hit band with a native
<title> tooltip; the table view underneath carries every number too."""

import math

from django.utils.html import escape
from django.utils.safestring import mark_safe

WIDTH, HEIGHT = 760, 240
PAD_LEFT, PAD_RIGHT, PAD_TOP, PAD_BOTTOM = 40, 92, 14, 30

SERIES = (
    ("placed", "Placed", "var(--fm-series-1)"),
    ("delivered", "Delivered", "var(--fm-series-2)"),
)


def _nice_max(value: int) -> tuple[int, int]:
    """(axis max, tick step) with 3–5 integer ticks."""
    if value <= 4:
        return 4, 1
    raw = value / 4
    magnitude = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        step = m * magnitude
        if step >= raw:
            break
    step = max(1, int(math.ceil(step)))
    return int(math.ceil(value / step) * step), step


def orders_per_day_svg(series: list[dict]) -> str:
    n = len(series)
    if not n:
        return ""
    plot_w = WIDTH - PAD_LEFT - PAD_RIGHT
    plot_h = HEIGHT - PAD_TOP - PAD_BOTTOM
    peak = max(max(d["placed"], d["delivered"]) for d in series)
    y_max, step = _nice_max(peak)

    def x(i):
        return PAD_LEFT + (plot_w / 2 if n == 1 else plot_w * i / (n - 1))

    def y(v):
        return PAD_TOP + plot_h - plot_h * v / y_max

    parts = [
        f'<svg class="fm-chart" viewBox="0 0 {WIDTH} {HEIGHT}" role="img" '
        f'aria-labelledby="fm-chart-title fm-chart-desc" preserveAspectRatio="xMidYMid meet">',
        '<title id="fm-chart-title">Orders per day, placed vs delivered</title>',
        f'<desc id="fm-chart-desc">{n} days, {sum(d["placed"] for d in series)} placed, '
        f'{sum(d["delivered"] for d in series)} delivered. Full numbers in the table below the chart.</desc>',
    ]
    # Gridlines + y labels (hairline, recessive).
    for v in range(0, y_max + 1, step):
        yy = y(v)
        parts.append(f'<line class="fm-grid" x1="{PAD_LEFT}" x2="{PAD_LEFT + plot_w}" y1="{yy:.1f}" y2="{yy:.1f}"/>')
        parts.append(f'<text class="fm-axis" x="{PAD_LEFT - 8}" y="{yy + 4:.1f}" text-anchor="end">{v}</text>')
    # X labels: ~7 evenly spaced dates, always the first and last.
    label_every = max(1, math.ceil(n / 7))
    for i, d in enumerate(series):
        if i % label_every == 0 or i == n - 1:
            if i != n - 1 and n - 1 - i < label_every / 2:
                continue  # would collide with the last label
            parts.append(
                f'<text class="fm-axis" x="{x(i):.1f}" y="{HEIGHT - 10}" text-anchor="middle">'
                f'{d["day"].strftime("%d %b")}</text>'
            )
    # Lines (2px, round joins) + markers when there are few enough points.
    show_dots = n <= 31
    for key, _label, color in SERIES:
        points = " ".join(f"{x(i):.1f},{y(d[key]):.1f}" for i, d in enumerate(series))
        if n > 1:
            parts.append(
                f'<polyline fill="none" stroke="{color}" stroke-width="2" stroke-linejoin="round" '
                f'stroke-linecap="round" points="{points}"/>'
            )
        for i, d in enumerate(series):
            if show_dots or i == n - 1:
                parts.append(
                    f'<circle cx="{x(i):.1f}" cy="{y(d[key]):.1f}" r="4" fill="{color}" class="fm-dot"/>'
                )
    # Direct end labels (text in text colour; the dot beside it carries identity),
    # nudged apart if the two end values are close.
    last = series[-1]
    ys = {key: y(last[key]) for key, _l, _c in SERIES}
    if abs(ys["placed"] - ys["delivered"]) < 14:
        mid = (ys["placed"] + ys["delivered"]) / 2
        ys["placed"], ys["delivered"] = mid - 7, mid + 7
        if last["delivered"] > last["placed"]:
            ys["placed"], ys["delivered"] = ys["delivered"], ys["placed"]
    for key, label, _color in SERIES:
        parts.append(
            f'<text class="fm-endlabel" x="{x(n - 1) + 10:.1f}" y="{ys[key] + 4:.1f}">{label} {last[key]}</text>'
        )
    # Hover hit bands (wider than the marks), native tooltip.
    band = plot_w / max(n - 1, 1) if n > 1 else plot_w
    for i, d in enumerate(series):
        left = max(PAD_LEFT, x(i) - band / 2)
        width = min(PAD_LEFT + plot_w, x(i) + band / 2) - left
        tip = escape(f'{d["day"].strftime("%a %d %b %Y")}: {d["placed"]} placed, {d["delivered"]} delivered')
        parts.append(
            f'<rect class="fm-hit" x="{left:.1f}" y="{PAD_TOP}" width="{max(width, 1):.1f}" height="{plot_h}">'
            f"<title>{tip}</title></rect>"
        )
    parts.append("</svg>")
    return mark_safe("".join(parts))
