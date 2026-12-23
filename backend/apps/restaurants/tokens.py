"""Magic-link token handling for restaurants and drivers.

Only a SHA-256 hash of each token is stored (`Restaurant.dashboard_token_hash`,
`Driver.token_hash`). The raw token exists in exactly two places: the link
handed to the restaurant/driver, and the response (or admin message) that
created/regenerated it. A database leak therefore no longer leaks working
dashboard/driver credentials.

Why a plain (unsalted, fast) SHA-256 is enough here and a password hash
(PBKDF2/argon2) is not needed: these tokens are 122-bit random UUID4s, not
human-chosen secrets, so there is nothing to brute-force or look up in a
rainbow table. An unsalted digest also makes the lookup a unique-index
equality match (`dashboard_token_hash = sha256(presented)`), so no
per-row comparison - and thus no timing side channel on the comparison -
ever happens.

Tokens stay UUID4-shaped on purpose: links already sent to restaurants are
UUIDs and must keep working (the migration hashes them in place), and
`config.logging_filters.RedactTokensFilter` scrubs UUID-shaped strings, so
an accidentally-logged token is still redacted.
"""

import hashlib
import hmac
import uuid

from django.utils.crypto import salted_hmac


def normalize_token(raw):
    """Canonical form before hashing. The old UUIDField lookup accepted any
    spelling of a UUID (upper case, no dashes, braces); hashing must map all
    of those to the same digest or a legacy link pasted in a different case
    would stop working. Anything that isn't a UUID is hashed as-is (it will
    simply never match)."""
    raw = (raw or "").strip()
    try:
        return str(uuid.UUID(raw))
    except (ValueError, AttributeError, TypeError):
        return raw


def hash_token(raw):
    return hashlib.sha256(normalize_token(raw).encode("utf-8")).hexdigest()


def new_token():
    """(raw, hash) for a freshly generated token."""
    raw = str(uuid.uuid4())
    return raw, hash_token(raw)


def credential_fingerprint(token_hash):
    """A short, keyed fingerprint of a stored token hash. WebSocket tickets
    carry this (they are signed, not encrypted, and ride in a URL) so that a
    ticket minted with a token that is regenerated before the socket
    connects is refused, and so a connected consumer can tell whether the
    credential it was opened with is still the current one — without the
    ticket revealing the stored hash itself."""
    return salted_hmac("cubeats.ws-credential", token_hash or "").hexdigest()[:32]


def fingerprints_match(a, b):
    """Constant-time comparison for fingerprints (the one place a token-derived
    value is compared outside an indexed hash lookup)."""
    return hmac.compare_digest(str(a or ""), str(b or ""))
