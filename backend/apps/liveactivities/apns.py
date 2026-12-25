"""APNs sender for ActivityKit push-to-update (Live Activities).

Apple's contract (cited in CLAUDE.md "iOS Live Activity & widget"):

- ``POST https://api[.sandbox].push.apple.com/3/device/<activity push token>``
  over **HTTP/2** (APNs does not speak HTTP/1.1);
- headers ``apns-push-type: liveactivity``,
  ``apns-topic: <bundle id>.push-type.liveactivity``, ``apns-priority: 5|10``
  (5 doesn't count against the hourly Live Activity budget, 10 does),
  ``authorization: bearer <JWT>``;
- JWT: header ``{"alg": "ES256", "kid": <Key ID>}``, claims
  ``{"iss": <Team ID>, "iat": <now>}``, signed with the ``.p8`` key;
  refreshed no more than every 20 and no less than every 60 minutes;
- body ``{"aps": {"timestamp", "event": "update"|"end", "content-state",
  "stale-date"?, "dismissal-date"?, "alert"?}}``, ≤ 4 KB with attributes.

Structure: ``build_payload`` / ``build_headers`` / ``ProviderTokenCache``
are pure and fully tested. Network I/O sits behind the ``ApnsTransport``
interface. The only real transport, ``Http2Transport``, needs an HTTP/2
client — **none is installed in this project** (httpx2 is present only as
a transitive dependency of ``anthropic``, and without ``h2`` it can only
speak HTTP/1.1). Until ``httpx[http2]`` is added to requirements.txt (see
HANDOFF), ``get_transport()`` returns None and the sender logs and skips.
Everything is also off unless ``LIVE_ACTIVITY_PUSH_ENABLED`` and the key
settings are configured.
"""

import base64
import json
import logging
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import timedelta

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from django.conf import settings

from . import content

logger = logging.getLogger(__name__)

PRODUCTION_HOST = "api.push.apple.com"
SANDBOX_HOST = "api.sandbox.push.apple.com"

PRIORITY_IMMEDIATE = 10
PRIORITY_LOW = 5

# ActivityKit data (static + dynamic) must stay under 4 KB.
MAX_PAYLOAD_BYTES = 4096

# Apple: refresh no more than once per 20 min, no less than once per 60.
TOKEN_REFRESH_SECONDS = 30 * 60

# Responses that mean "this activity token is dead — stop using it".
DEAD_TOKEN_REASONS = {"BadDeviceToken", "Unregistered", "ExpiredToken", "DeviceTokenNotForTopic"}


class ApnsConfigError(Exception):
    pass


# --------------------------------------------------------------------------
# Provider token (JWT, ES256)
# --------------------------------------------------------------------------


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def load_signing_key(pem: str):
    try:
        key = serialization.load_pem_private_key(pem.encode() if isinstance(pem, str) else pem, password=None)
    except (ValueError, TypeError) as exc:
        raise ApnsConfigError("APNS auth key is not a valid PEM private key.") from exc
    if not isinstance(key, ec.EllipticCurvePrivateKey) or key.curve.name != "secp256r1":
        raise ApnsConfigError("APNS auth key must be a P-256 (ES256) key, as Apple's .p8 keys are.")
    return key


def make_provider_token(*, key_id: str, team_id: str, signing_key, issued_at: int) -> str:
    """A compact JWS (RFC 7515) with ES256 — the signature is the raw
    32-byte r || 32-byte s, not the DER that ``cryptography`` returns."""
    header = {"alg": "ES256", "kid": key_id}
    claims = {"iss": team_id, "iat": int(issued_at)}
    signing_input = (
        _b64url(json.dumps(header, separators=(",", ":")).encode())
        + "."
        + _b64url(json.dumps(claims, separators=(",", ":")).encode())
    )
    der = signing_key.sign(signing_input.encode("ascii"), ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der)
    signature = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    return signing_input + "." + _b64url(signature)


class ProviderTokenCache:
    """One JWT reused for TOKEN_REFRESH_SECONDS (Apple rejects tokens > 1 h
    old and dislikes a new one more often than every 20 min)."""

    def __init__(self, *, key_id, team_id, signing_key, clock=time.time):
        self.key_id, self.team_id, self.signing_key, self.clock = key_id, team_id, signing_key, clock
        self._token, self._issued_at = None, None
        self._lock = threading.Lock()

    def get(self) -> str:
        with self._lock:
            now = int(self.clock())
            if self._token is None or now - self._issued_at >= TOKEN_REFRESH_SECONDS:
                self._token = make_provider_token(
                    key_id=self.key_id, team_id=self.team_id, signing_key=self.signing_key, issued_at=now,
                )
                self._issued_at = now
            return self._token

    def invalidate(self):
        with self._lock:
            self._token = None


# --------------------------------------------------------------------------
# Payload + headers
# --------------------------------------------------------------------------


def build_payload(order, *, now, alert=None):
    """The ``aps`` body for an order's current state: ``update`` while it is
    active, ``end`` (with the final content-state and a dismissal date) once
    it is delivered / refused / cancelled / expired."""
    state = content.content_state(order, now)
    aps = {"timestamp": int(now.timestamp()), "content-state": state}
    if content.is_ending(order):
        aps["event"] = "end"
        minutes = (
            settings.LIVE_ACTIVITY_DISMISS_DELIVERED_MINUTES
            if order.status == "delivered"
            else settings.LIVE_ACTIVITY_DISMISS_FAILED_MINUTES
        )
        aps["dismissal-date"] = int((now + timedelta(minutes=minutes)).timestamp())
    else:
        aps["event"] = "update"
        anchor = max(filter(None, [state["etaAt"], int(now.timestamp())]))
        aps["stale-date"] = anchor + settings.LIVE_ACTIVITY_STALE_AFTER_MINUTES * 60
    if alert:
        aps["alert"] = alert
    return {"aps": aps}


def encode_payload(payload) -> bytes:
    body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode()
    if len(body) > MAX_PAYLOAD_BYTES:
        raise ValueError(f"Live Activity payload is {len(body)} bytes (limit {MAX_PAYLOAD_BYTES}).")
    return body


def build_headers(*, provider_token, topic, priority, expiration=None, apns_id=None):
    headers = {
        "authorization": f"bearer {provider_token}",
        "apns-push-type": "liveactivity",
        "apns-topic": topic,
        "apns-priority": str(priority),
        "apns-id": apns_id or str(uuid.uuid4()),
    }
    if expiration is not None:
        headers["apns-expiration"] = str(int(expiration))
    return headers


def topic_for(bundle_id: str) -> str:
    return f"{bundle_id}.push-type.liveactivity"


def host_for(use_sandbox: bool) -> str:
    return SANDBOX_HOST if use_sandbox else PRODUCTION_HOST


# --------------------------------------------------------------------------
# Transport
# --------------------------------------------------------------------------


@dataclass
class ApnsResponse:
    status: int
    reason: str = ""


class ApnsTransport:
    """Interface: one POST to APNs. Implementations must not raise for an
    HTTP error status (return it); network failures may raise."""

    def post(self, *, host: str, device_token: str, headers: dict, body: bytes) -> ApnsResponse:  # pragma: no cover
        raise NotImplementedError


def http2_client_available():
    """(available, detail). APNs needs HTTP/2: an httpx-style client *and*
    the ``h2`` package."""
    try:
        import h2  # noqa: F401
    except ImportError:
        return False, "the 'h2' package is not installed (add httpx[http2] to requirements.txt)"
    for name in ("httpx", "httpx2"):
        try:
            __import__(name)
            return True, name
        except ImportError:
            continue
    return False, "no httpx client is installed (add httpx[http2] to requirements.txt)"


class Http2Transport(ApnsTransport):  # pragma: no cover - needs a dependency that isn't installed
    """Real APNs transport over HTTP/2 via httpx. Not exercised in tests
    (no HTTP/2 stack here); kept minimal so it is easy to review once
    ``httpx[http2]`` is installed."""

    def __init__(self, module_name="httpx", timeout=10.0):
        module = __import__(module_name)
        self._client = module.Client(http2=True, timeout=timeout)

    def post(self, *, host, device_token, headers, body):
        response = self._client.post(f"https://{host}/3/device/{device_token}", headers=headers, content=body)
        reason = ""
        if response.status_code != 200:
            try:
                reason = response.json().get("reason", "")
            except ValueError:
                reason = ""
        return ApnsResponse(status=response.status_code, reason=reason)


_transport_override = None


def set_transport_for_tests(transport):
    """Tests inject a fake transport; None restores the default."""
    global _transport_override
    _transport_override = transport


def get_transport():
    if _transport_override is not None:
        return _transport_override
    available, detail = http2_client_available()
    if not available:
        logger.warning("Live Activity push skipped: no HTTP/2 client — %s.", detail)
        return None
    return Http2Transport(module_name=detail)


# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------


@dataclass
class ApnsConfig:
    key_id: str
    team_id: str
    signing_key: object
    topic: str
    host: str


_token_cache = {"fingerprint": None, "cache": None}
_token_cache_lock = threading.Lock()


def read_auth_key_pem():
    pem = settings.APNS_AUTH_KEY or ""
    if not pem and settings.APNS_AUTH_KEY_PATH:
        try:
            with open(settings.APNS_AUTH_KEY_PATH, encoding="ascii") as handle:
                pem = handle.read()
        except OSError as exc:
            raise ApnsConfigError(f"Can't read APNS_AUTH_KEY_PATH: {exc.strerror}.") from exc
    # .env files often carry the PEM with literal "\n".
    return pem.replace("\\n", "\n").strip()


def disabled_reason():
    """Why sending is off, or None if it is configured."""
    if not settings.LIVE_ACTIVITY_PUSH_ENABLED:
        return "LIVE_ACTIVITY_PUSH_ENABLED is off"
    missing = [name for name in ("APNS_KEY_ID", "APNS_TEAM_ID", "APNS_BUNDLE_ID") if not getattr(settings, name)]
    if not (settings.APNS_AUTH_KEY or settings.APNS_AUTH_KEY_PATH):
        missing.append("APNS_AUTH_KEY / APNS_AUTH_KEY_PATH")
    if missing:
        return "APNs not configured (missing " + ", ".join(missing) + ")"
    return None


def load_config():
    """ApnsConfig, or None (with the reason logged) when sending is off."""
    reason = disabled_reason()
    if reason:
        logger.info("Live Activity push disabled: %s — no APNs request sent.", reason)
        return None
    try:
        signing_key = load_signing_key(read_auth_key_pem())
    except ApnsConfigError as exc:
        logger.error("Live Activity push disabled: %s", exc)
        return None
    return ApnsConfig(
        key_id=settings.APNS_KEY_ID,
        team_id=settings.APNS_TEAM_ID,
        signing_key=signing_key,
        topic=topic_for(settings.APNS_BUNDLE_ID),
        host=host_for(settings.APNS_USE_SANDBOX),
    )


def provider_token_cache(config):
    fingerprint = (config.key_id, config.team_id, config.signing_key.public_key().public_numbers().x)
    with _token_cache_lock:
        if _token_cache["fingerprint"] != fingerprint:
            _token_cache["fingerprint"] = fingerprint
            _token_cache["cache"] = ProviderTokenCache(
                key_id=config.key_id, team_id=config.team_id, signing_key=config.signing_key,
            )
        return _token_cache["cache"]
