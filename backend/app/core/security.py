"""Password hashing, JWT access tokens and opaque refresh tokens."""

from __future__ import annotations

import asyncio
import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import Settings

ACCESS_TOKEN_TYPE = "access"  # noqa: S105 (not a secret)
REFRESH_TOKEN_BYTES = 64

# argon2id with library defaults (RFC 9106 low-memory profile). Verification is constant-time.
_hasher = PasswordHasher()
# Used to spend the same verification time when the email is unknown (anti-enumeration).
_DUMMY_HASH = _hasher.hash("dummy-password-for-timing-equalisation")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def burn_password_check(password: str) -> None:
    """Run a verification that always fails, so unknown emails take as long as known ones."""
    verify_password(password, _DUMMY_HASH)


# argon2 is deliberately slow (~50-100 ms) and memory-hard. The async variants run it in a
# worker thread (argon2-cffi releases the GIL), so a burst of logins does not block the event
# loop and every other request.
async def hash_password_async(password: str) -> str:
    return await asyncio.to_thread(hash_password, password)


async def verify_password_async(password: str, password_hash: str) -> bool:
    return await asyncio.to_thread(verify_password, password, password_hash)


async def burn_password_check_async(password: str) -> None:
    await asyncio.to_thread(burn_password_check, password)


def password_needs_rehash(password_hash: str) -> bool:
    try:
        return _hasher.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True


# ---------------------------------------------------------------- access tokens


class InvalidTokenError(Exception):
    """Raised for any access-token problem; the message is safe to show."""


@dataclass(frozen=True)
class AccessToken:
    token: str
    expires_in: int  # seconds
    jti: str


def create_access_token(
    user_id: uuid.UUID, settings: Settings, now: datetime | None = None
) -> AccessToken:
    issued = now or datetime.now(UTC)
    lifetime = timedelta(minutes=settings.ACCESS_TOKEN_MINUTES)
    jti = uuid.uuid4().hex
    claims: dict[str, Any] = {
        "sub": str(user_id),
        "type": ACCESS_TOKEN_TYPE,
        "iat": int(issued.timestamp()),
        "exp": int((issued + lifetime).timestamp()),
        "jti": jti,
    }
    token = jwt.encode(claims, settings.JWT_SECRET.get_secret_value(), algorithm=settings.JWT_ALG)
    return AccessToken(token=token, expires_in=int(lifetime.total_seconds()), jti=jti)


def decode_access_token(token: str, settings: Settings) -> uuid.UUID:
    """Validate signature, expiry and token type; return the user id (`sub`)."""
    try:
        claims = jwt.decode(
            token,
            settings.JWT_SECRET.get_secret_value(),
            algorithms=[settings.JWT_ALG],
            options={"require": ["sub", "type", "iat", "exp", "jti"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise InvalidTokenError("Access token has expired") from exc
    except jwt.PyJWTError as exc:
        raise InvalidTokenError("Invalid access token") from exc

    if claims.get("type") != ACCESS_TOKEN_TYPE:
        raise InvalidTokenError("Invalid access token")
    try:
        return uuid.UUID(str(claims["sub"]))
    except ValueError as exc:
        raise InvalidTokenError("Invalid access token") from exc


# ---------------------------------------------------------------- stream tokens
# EventSource cannot send an Authorization header, so the SSE endpoint accepts a short-lived
# token bound to one user AND one research task, passed as a query parameter.

STREAM_TOKEN_TYPE = "research_stream"  # noqa: S105 (not a secret)
STREAM_TOKEN_SECONDS = 120


def create_stream_token(
    user_id: uuid.UUID, task_id: uuid.UUID, settings: Settings, now: datetime | None = None
) -> AccessToken:
    issued = now or datetime.now(UTC)
    jti = uuid.uuid4().hex
    claims: dict[str, Any] = {
        "sub": str(user_id),
        "task": str(task_id),
        "type": STREAM_TOKEN_TYPE,
        "iat": int(issued.timestamp()),
        "exp": int((issued + timedelta(seconds=STREAM_TOKEN_SECONDS)).timestamp()),
        "jti": jti,
    }
    token = jwt.encode(claims, settings.JWT_SECRET.get_secret_value(), algorithm=settings.JWT_ALG)
    return AccessToken(token=token, expires_in=STREAM_TOKEN_SECONDS, jti=jti)


def decode_stream_token(token: str, task_id: uuid.UUID, settings: Settings) -> uuid.UUID:
    """Return the user id if the token is a valid, unexpired stream token for this task."""
    try:
        claims = jwt.decode(
            token,
            settings.JWT_SECRET.get_secret_value(),
            algorithms=[settings.JWT_ALG],
            options={"require": ["sub", "task", "type", "iat", "exp", "jti"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise InvalidTokenError("Stream token has expired") from exc
    except jwt.PyJWTError as exc:
        raise InvalidTokenError("Invalid stream token") from exc
    if claims.get("type") != STREAM_TOKEN_TYPE or claims.get("task") != str(task_id):
        raise InvalidTokenError("Invalid stream token")
    try:
        return uuid.UUID(str(claims["sub"]))
    except ValueError as exc:
        raise InvalidTokenError("Invalid stream token") from exc


# ---------------------------------------------------------------- refresh tokens


def generate_refresh_token() -> str:
    """Opaque token from 64 random bytes (URL-safe base64, ~86 chars)."""
    return secrets.token_urlsafe(REFRESH_TOKEN_BYTES)


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
