"""Password hashing (Argon2id) and opaque session tokens."""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import threading

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

# One hash needs 64 MB. Without this limit, many sign-ups at once would use all memory of the container.
_HASHES_AT_ONCE = threading.BoundedSemaphore(2)
_hasher = PasswordHasher()  # argon2id with library defaults (RFC 9106 low-memory profile)
# Used when the email does not exist, so a failed login takes the same time either way.
_DUMMY_HASH = _hasher.hash("studyqa-dummy-password")


def hash_password(password: str) -> str:
    with _HASHES_AT_ONCE:
        return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    try:
        with _HASHES_AT_ONCE:
            return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def new_session_token() -> str:
    return secrets.token_urlsafe(32)


def _secret() -> bytes:
    key = os.getenv("SECRET_KEY", "")
    if len(key) < 32:
        raise RuntimeError("SECRET_KEY must be set in .env (at least 32 characters). See .env.example.")
    return key.encode()


def token_hash(token: str) -> str:
    """HMAC of the session token with SECRET_KEY: a leaked sessions table alone cannot be used."""
    return hmac.new(_secret(), token.encode(), hashlib.sha256).hexdigest()
