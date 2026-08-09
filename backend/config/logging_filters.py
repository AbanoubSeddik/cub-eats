import logging
import re

_UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_REDACTED = "<redacted>"


class RedactTokensFilter(logging.Filter):
    """Scrubs UUID-shaped tokens (e.g. Restaurant.dashboard_token, which
    rides in the WebSocket URL since browsers can't set custom headers on a
    WS handshake) out of log records before they reach any handler.

    Daphne's connection logger (django.channels.server) logs full paths like
    "WebSocket CONNECT /ws/restaurant/<token>/ [...]" via %(path)s — this
    catches that dict-args case, plus any plain string message as a
    fallback.
    """

    def filter(self, record):
        if isinstance(record.args, dict):
            record.args = {
                key: (_UUID_RE.sub(_REDACTED, value) if isinstance(value, str) else value)
                for key, value in record.args.items()
            }
        elif isinstance(record.msg, str):
            record.msg = _UUID_RE.sub(_REDACTED, record.msg)
        return True
