"""Allowlist for Web Push subscription endpoints (security audit H1, SSRF).

A browser's PushSubscription.endpoint is a URL on the *browser vendor's*
push service; our server later POSTs the encrypted notification to it
(apps/students/push.py via pywebpush/requests). Before this module the
endpoint was any URLField the client sent, so a logged-in student could
register http://127.0.0.1:9977/..., http://169.254.169.254/... (cloud
metadata) or any internal hostname and have our backend send requests
there on every broadcast — proven live in the audit.

The rules, all required:
  - scheme exactly "https";
  - no userinfo ("user:pass@host" — also the classic parser-confusion
    trick "https://fcm.googleapis.com@evil.com/");
  - no explicit port other than 443;
  - host is a DNS name, never an IP literal (v4 or v6, any notation);
  - host matches PUSH_ENDPOINT_ALLOWED_HOSTS: an exact name, or a
    "*.suffix" pattern matching strictly-deeper subdomains only (so
    "fcm.googleapis.com.evil.com" and "evilpush.apple.com" don't match);
  - no whitespace/backslashes/control characters anywhere (different URL
    parsers disagree on those, which is how allowlists get bypassed).

The same check runs twice: at subscribe time (serializer → 400) and again
in push.py right before each send, so rows stored before this fix existed
(or after an allowlist change) are never contacted — they're deleted.

Known residual risk, flagged: requests follows redirects. A real push
service redirecting us somewhere internal is not a realistic threat model;
DNS for the allowlisted vendor domains is outside an attacker's control.
"""

import ipaddress
import re
from urllib.parse import urlsplit

from django.conf import settings

# The real push services used by current browsers:
#   Chrome/Edge/Opera/Android → FCM; Firefox → Mozilla autopush;
#   legacy Edge/Windows → WNS; Safari (macOS 13+/iOS 16.4+) → Apple.
DEFAULT_ALLOWED_PUSH_HOSTS = [
    "fcm.googleapis.com",
    "*.push.services.mozilla.com",
    "*.notify.windows.com",
    "web.push.apple.com",
    "*.push.apple.com",
]

# Conservative character whitelist for the whole URL: RFC 3986 unreserved +
# reserved + "%" — nothing a lenient parser could reinterpret.
_SAFE_URL_RE = re.compile(r"^[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]+$")
_HOSTNAME_RE = re.compile(r"^(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


class InvalidPushEndpoint(ValueError):
    pass


def allowed_push_hosts():
    hosts = getattr(settings, "PUSH_ENDPOINT_ALLOWED_HOSTS", None) or DEFAULT_ALLOWED_PUSH_HOSTS
    if isinstance(hosts, str):
        hosts = hosts.split(",")
    return [host.strip().lower() for host in hosts if host and host.strip()]


def _host_allowed(host, patterns):
    for pattern in patterns:
        if pattern.startswith("*."):
            if host.endswith(pattern[1:]) and len(host) > len(pattern) - 1:
                return True
        elif host == pattern:
            return True
    return False


def validate_push_endpoint(url):
    """Raises InvalidPushEndpoint unless `url` is an https URL on an
    allowlisted push-service host. Returns None on success."""
    message = "Unsupported push endpoint."
    if not isinstance(url, str) or not url or len(url) > 500 or not _SAFE_URL_RE.match(url):
        raise InvalidPushEndpoint(message)

    try:
        parts = urlsplit(url)
        port = parts.port  # raises ValueError for a non-numeric/out-of-range port
    except ValueError:
        raise InvalidPushEndpoint(message)

    if parts.scheme != "https":
        raise InvalidPushEndpoint("Push endpoint must use https.")
    if "@" in parts.netloc or parts.username is not None or parts.password is not None:
        raise InvalidPushEndpoint(message)
    if port not in (None, 443):
        raise InvalidPushEndpoint(message)

    host = (parts.hostname or "").lower()
    if not host:
        raise InvalidPushEndpoint(message)
    try:
        ipaddress.ip_address(host.strip("[]"))
        is_ip_literal = True
    except ValueError:
        is_ip_literal = False
    if is_ip_literal:
        raise InvalidPushEndpoint(message)
    # Also rejects dotted-decimal-ish tricks like "2130706433" or "0x7f.1"
    # (TLD must be alphabetic) and trailing-dot FQDNs.
    if not _HOSTNAME_RE.match(host):
        raise InvalidPushEndpoint(message)

    if not _host_allowed(host, allowed_push_hosts()):
        raise InvalidPushEndpoint(message)


def is_allowed_push_endpoint(url):
    try:
        validate_push_endpoint(url)
    except InvalidPushEndpoint:
        return False
    return True
