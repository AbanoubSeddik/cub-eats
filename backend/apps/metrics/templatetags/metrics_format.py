from decimal import Decimal

from django import template

register = template.Library()


@register.filter
def pct(value, digits=0):
    """0.4567 → "46%"; None (nothing to divide by) → "—"."""
    if value is None:
        return "—"
    return f"{value * 100:.{int(digits)}f}%"


@register.filter
def duration(seconds):
    """Seconds → "4m 05s" / "1h 02m"; None → "—"."""
    if seconds is None:
        return "—"
    seconds = int(round(float(seconds)))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}h {minutes:02d}m"
    return f"{minutes}m {secs:02d}s"


@register.filter
def eur(value):
    if value is None:
        return "—"
    value = Decimal(value).quantize(Decimal("0.01"))
    sign = "−" if value < 0 else ""
    return f"{sign}€{abs(value)}"


@register.filter
def avg(value, digits=1):
    if value is None:
        return "—"
    return f"{float(value):.{int(digits)}f}"
