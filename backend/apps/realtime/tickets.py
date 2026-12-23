"""Single-use, short-lived WebSocket tickets.

Browsers can't set an Authorization header on a WebSocket handshake, so the
bearer tokens used to ride in the socket URL path (and therefore in every
access log, proxy log and browser history entry that recorded it). Now a
client first calls an ordinary authenticated HTTP endpoint
(apps/realtime/views.py, `Authorization: Bearer <token>`) and receives a
ticket, then opens `wss://…/ws/<kind>/…?ticket=<ticket>`.

A ticket is:
- **signed**, with Django's `TimestampSigner` (HMAC-SHA256 over SECRET_KEY,
  own salt) — nothing home-grown. It is not encrypted: its payload is only
  ids, a nonce and a keyed credential fingerprint, nothing secret;
- **short-lived**: rejected after WS_TICKET_MAX_AGE_SECONDS (default 30,
  hard-capped at 60);
- **single-use**: a random nonce is stored in the cache at issue time and
  atomically deleted at redemption (`cache.delete` returns whether the key
  existed — one Redis DEL, so two concurrent redemptions can't both win);
- **bound** to its socket kind, its principal (restaurant / driver /
  student), its resource (order id, group id) and the credential it was
  minted with (a fingerprint of the token hash, or the student session id),
  so it can't be replayed against another socket type, another order, or
  after the token was regenerated.

A leaked ticket (e.g. from an access log) is therefore useless: by the time
anyone reads the log it has been used and/or expired.

Why a query parameter rather than first-message auth: the handshake can be
refused before `accept()` (no unauthenticated socket is ever held open, no
"pending auth" state in every consumer, OriginValidator and the ticket
check compose as plain ASGI layers), and every browser/Capacitor WebView
supports it with no protocol changes. The cost — the ticket appears in the
URL — is exactly what single-use + ≤60 s + RedactTokensFilter's `ticket=`
scrubbing neutralise.
"""

import secrets

from django.conf import settings
from django.core import signing
from django.core.cache import cache

SALT = "cubeats.ws-ticket.v1"
KINDS = ("restaurant", "driver", "order", "group")
_NONCE_PREFIX = "ws-ticket-nonce:"


class TicketError(Exception):
    """Any reason a ticket is not acceptable. Deliberately one exception: the
    consumer refuses the handshake the same way whatever the reason, so the
    socket can't be used to probe which part was wrong."""


def max_age():
    return max(1, min(int(getattr(settings, "WS_TICKET_MAX_AGE_SECONDS", 30)), 60))


def _signer():
    return signing.TimestampSigner(salt=SALT)


def issue_ticket(kind, principal_id, resource=None, credential=""):
    if kind not in KINDS:
        raise ValueError(f"unknown ticket kind {kind!r}")
    nonce = secrets.token_urlsafe(16)
    cache.set(_NONCE_PREFIX + nonce, "1", timeout=max_age())
    payload = {"k": kind, "p": principal_id, "r": resource, "c": str(credential), "n": nonce}
    return _signer().sign_object(payload)


def redeem_ticket(ticket, kind, resource=None):
    """Validate and consume a ticket for socket `kind` (and, for orders,
    the order id in the socket path). Returns the payload dict
    ({"p": principal_id, "r": resource, "c": credential}). Raises TicketError."""
    if not ticket or not isinstance(ticket, str) or len(ticket) > 512:
        raise TicketError("missing ticket")
    try:
        data = _signer().unsign_object(ticket, max_age=max_age())
    except signing.SignatureExpired as exc:
        raise TicketError("expired") from exc
    except signing.BadSignature as exc:
        raise TicketError("bad signature") from exc
    if not isinstance(data, dict) or data.get("k") != kind:
        raise TicketError("wrong kind")
    if resource is not None and str(data.get("r")) != str(resource):
        raise TicketError("wrong resource")
    nonce = data.get("n")
    if not nonce or not cache.delete(_NONCE_PREFIX + str(nonce)):
        # Already used (or the nonce expired from the cache).
        raise TicketError("reused")
    return data
