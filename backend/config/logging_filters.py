import logging
import re

_UUID_RE = re.compile(r"[0-9a-fA-F]{8}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{12}")
_REDACTED = "<redacted>"
# Group-order share codes (apps.groups) in request/WS paths — a code is a
# join credential, so it's kept out of access logs like the tokens are.
_GROUP_CODE_RE = re.compile(r"(/groups/)[A-Za-z0-9_-]{8,16}")
# WebSocket tickets (`?ticket=…`, apps/realtime/tickets.py). Single-use and
# ≤60 s, so a logged one is already worthless — redacted anyway as
# defence in depth — plus a legacy magic-link token in a query string.
# Restaurant invite links (`/join#i=<token>`, apps/onboarding) — the
# fragment never reaches a server, but a pasted link can end up in a log
# line; `i=` / `invite=` are scrubbed like `t=`. A value starting with `%`
# is a format placeholder (`"invite=%s"`), left alone so the record still
# formats — its argument is redacted separately.
_QUERY_SECRET_RE = re.compile(r"((?:[?&#]|\b)(?:ticket|token|t|invite|i)=)(?!%)[^&\s\"']+")


def _redact(value):
    value = _QUERY_SECRET_RE.sub(r"\1" + _REDACTED, value)
    return _GROUP_CODE_RE.sub(r"\1" + _REDACTED, _UUID_RE.sub(_REDACTED, value))


def _redact_arg(value):
    return _redact(value) if isinstance(value, str) else value


class RedactTokensFilter(logging.Filter):
    """Scrubs secrets out of log records before they reach any handler:
    UUID-shaped tokens (restaurant/driver/student tokens, e.g. in legacy
    /login/<token> paths), group share codes, and `ticket=` / `token=`
    query values.

    Covers every place a secret can sit in a LogRecord: the format string
    itself (`record.msg`), a dict of args (Daphne's connection logger,
    django.channels.server, logs "WebSocket CONNECT %(path)s"), and a tuple
    of positional args (e.g. Django's runserver logger, `"%s" % (request_line,)`
    — previously missed, which let a full path through unredacted).
    """

    def filter(self, record):
        if isinstance(record.msg, str):
            record.msg = _redact(record.msg)
        if isinstance(record.args, dict):
            record.args = {key: _redact_arg(value) for key, value in record.args.items()}
        elif isinstance(record.args, tuple):
            record.args = tuple(_redact_arg(value) for value in record.args)
        return True
