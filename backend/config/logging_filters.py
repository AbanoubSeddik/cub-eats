import logging
import re

_UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_REDACTED = "<redacted>"
# Group-order share codes (apps.groups) in request/WS paths — a code is a
# join credential, so it's kept out of access logs like the tokens are.
_GROUP_CODE_RE = re.compile(r"(/groups/)[A-Za-z0-9_-]{8,16}")


def _redact(value):
    return _GROUP_CODE_RE.sub(r"\1" + _REDACTED, _UUID_RE.sub(_REDACTED, value))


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
                key: (_redact(value) if isinstance(value, str) else value)
                for key, value in record.args.items()
            }
        elif isinstance(record.msg, str):
            record.msg = _redact(record.msg)
        return True
