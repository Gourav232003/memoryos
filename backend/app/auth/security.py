"""Password hashing and token primitives."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from app.core.config import get_settings
from app.core.errors import Unauthorised

_hasher = PasswordHasher()
_ALGORITHM = "HS256"
# Verified when an account does not exist, so response time does not reveal which emails do.
_DUMMY_HASH = _hasher.hash(secrets.token_hex(16))


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, hashed: str | None) -> bool:
    try:
        return _hasher.verify(hashed or _DUMMY_HASH, password) and hashed is not None
    except (VerifyMismatchError, InvalidHashError):
        return False


def create_access_token(user_id: uuid.UUID, token_version: int) -> tuple[str, int]:
    settings = get_settings()
    ttl = timedelta(minutes=settings.access_token_minutes)
    now = datetime.now(UTC)
    token = jwt.encode(
        {"sub": str(user_id), "ver": token_version, "typ": "access", "iat": now, "exp": now + ttl},
        settings.jwt_secret.get_secret_value(),
        algorithm=_ALGORITHM,
    )
    return token, int(ttl.total_seconds())


def decode_access_token(token: str) -> tuple[uuid.UUID, int]:
    try:
        payload = jwt.decode(
            token,
            get_settings().jwt_secret.get_secret_value(),
            algorithms=[_ALGORITHM],
            options={"require": ["exp", "sub", "ver", "typ"]},
        )
        if payload["typ"] != "access":
            raise Unauthorised("Invalid token")
        return uuid.UUID(payload["sub"]), int(payload["ver"])
    except (jwt.PyJWTError, ValueError) as exc:
        raise Unauthorised("Your session has expired. Sign in again.") from exc


def new_refresh_token() -> tuple[str, str]:
    """Return (token for the client, hash for storage)."""
    token = secrets.token_urlsafe(48)
    return token, hash_token(token)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
