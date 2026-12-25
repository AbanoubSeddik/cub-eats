"""At-rest protection for Live Activity push tokens.

Encrypted (Fernet = AES-128-CBC + HMAC-SHA256, from ``cryptography``)
rather than hashed: the sender needs the raw token back to address APNs, so
a one-way hash alone would make the token useless. A separate keyed digest
(HMAC-SHA256) gives a stable lookup/unique key without decrypting rows.

Keys: ``LIVE_ACTIVITY_TOKEN_KEY`` (a Fernet key, ``Fernet.generate_key()``)
if set; otherwise both keys are derived from ``SECRET_KEY`` with HKDF and
distinct ``info`` labels. Rotating either invalidates stored tokens, which
is harmless — they are short-lived (an order's lifetime) and the app
re-registers on its next token update.
"""

import base64
import hashlib
import hmac
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from django.conf import settings

_SALT = b"cubeats.liveactivities.v1"


def _hkdf(secret: bytes, info: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=_SALT, info=info).derive(secret)


@lru_cache(maxsize=4)
def _keys(secret_key: str, configured_key: str):
    root = configured_key.encode() if configured_key else secret_key.encode()
    fernet_key = configured_key.encode() if configured_key else base64.urlsafe_b64encode(_hkdf(root, b"token-encryption"))
    digest_key = _hkdf(root, b"token-digest")
    return Fernet(fernet_key), digest_key


def _current():
    return _keys(settings.SECRET_KEY, getattr(settings, "LIVE_ACTIVITY_TOKEN_KEY", "") or "")


def token_digest(token: str) -> str:
    _, digest_key = _current()
    return hmac.new(digest_key, token.encode(), hashlib.sha256).hexdigest()


def encrypt_token(token: str) -> str:
    fernet, _ = _current()
    return fernet.encrypt(token.encode()).decode()


def decrypt_token(ciphertext: str):
    """The raw token, or None if it can't be decrypted (key rotated)."""
    fernet, _ = _current()
    try:
        return fernet.decrypt(ciphertext.encode()).decode()
    except (InvalidToken, ValueError):
        return None
