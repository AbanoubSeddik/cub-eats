"""Django system checks for order-timing settings.

Missed-order escalation only makes sense if it fires *before* the order
auto-expires — an ESCALATION_SMS_SECONDS of, say, 600 with the default
8-minute ORDER_EXPIRY_MINUTES would silently mean "never escalate", because
the expiry sweep gets there first. That's a pure configuration mistake, so
it's surfaced as a check Error (blocks runserver/migrate, shows in
`manage.py check`) rather than discovered in production by a missed order.
"""

from django.conf import settings
from django.core.checks import Error, register


@register()
def check_escalation_timing(app_configs, **kwargs):
    errors = []
    expiry_seconds = settings.ORDER_EXPIRY_MINUTES * 60
    for name in ("ESCALATION_ALARM_SECONDS", "ESCALATION_SMS_SECONDS"):
        value = getattr(settings, name)
        if value <= 0 or value >= expiry_seconds:
            errors.append(
                Error(
                    f"{name}={value} must be > 0 and less than ORDER_EXPIRY_MINUTES*60 ({expiry_seconds}s), "
                    "or the order expires before the restaurant is alerted.",
                    id="orders.E001",
                )
            )
    return errors
