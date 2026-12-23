"""Authentication business logic: registration, login, refresh-token rotation, logout."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.core.security import (
    AccessToken,
    burn_password_check_async,
    create_access_token,
    generate_refresh_token,
    hash_password_async,
    hash_refresh_token,
    password_needs_rehash,
    verify_password_async,
)
from app.models.user import RefreshToken, RevokedReason, User

logger = structlog.get_logger(__name__)

INVALID_CREDENTIALS_MESSAGE = "Incorrect email or password"
USER_AGENT_MAX_LENGTH = 512


@dataclass(frozen=True)
class ClientInfo:
    user_agent: str | None
    ip: str | None


@dataclass(frozen=True)
class IssuedTokens:
    access: AccessToken
    refresh_token: str  # raw value — goes into the cookie only, never stored or logged
    user: User


def _now() -> datetime:
    return datetime.now(UTC)


def _invalid_credentials() -> AppError:
    return AppError(401, "INVALID_CREDENTIALS", INVALID_CREDENTIALS_MESSAGE)


def _invalid_refresh(message: str = "Refresh token is invalid or expired") -> AppError:
    return AppError(401, "INVALID_REFRESH_TOKEN", message)


async def get_user_by_email(db: AsyncSession, email: str) -> User | None:
    result = await db.execute(select(User).where(User.email == email))
    return result.scalar_one_or_none()


async def get_user_by_id(db: AsyncSession, user_id: uuid.UUID) -> User | None:
    return await db.get(User, user_id)


async def register_user(
    db: AsyncSession, *, email: str, password: str, full_name: str | None
) -> User:
    if await get_user_by_email(db, email) is not None:
        raise AppError(409, "EMAIL_TAKEN", "An account with this email already exists")
    user = User(email=email, password_hash=await hash_password_async(password), full_name=full_name)
    db.add(user)
    try:
        await db.commit()
    except IntegrityError as exc:  # lost a race with a concurrent registration
        await db.rollback()
        raise AppError(409, "EMAIL_TAKEN", "An account with this email already exists") from exc
    await db.refresh(user)
    logger.info("user_registered", user_id=str(user.user_id))
    return user


async def _issue_refresh_token(
    db: AsyncSession, user: User, settings: Settings, client: ClientInfo
) -> str:
    raw = generate_refresh_token()
    db.add(
        RefreshToken(
            user_id=user.user_id,
            token_hash=hash_refresh_token(raw),
            expires_at=_now() + timedelta(days=settings.REFRESH_TOKEN_DAYS),
            user_agent=(client.user_agent or None) and client.user_agent[:USER_AGENT_MAX_LENGTH],
            ip=client.ip,
        )
    )
    return raw


async def login(
    db: AsyncSession, *, email: str, password: str, settings: Settings, client: ClientInfo
) -> IssuedTokens:
    user = await get_user_by_email(db, email)
    if user is None:
        await burn_password_check_async(password)
        raise _invalid_credentials()
    if not await verify_password_async(password, user.password_hash):
        raise _invalid_credentials()
    # Only reveal the account state to someone who proved they know the password.
    if not user.is_active:
        raise AppError(403, "ACCOUNT_DISABLED", "This account has been disabled")

    if password_needs_rehash(user.password_hash):
        user.password_hash = await hash_password_async(password)
    user.last_login_at = _now()
    refresh = await _issue_refresh_token(db, user, settings, client)
    await db.commit()
    await db.refresh(user)
    logger.info("user_logged_in", user_id=str(user.user_id))
    return IssuedTokens(create_access_token(user.user_id, settings), refresh, user)


async def revoke_all_refresh_tokens(
    db: AsyncSession, user_id: uuid.UUID, reason: RevokedReason
) -> None:
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=_now(), revoked_reason=reason.value)
    )


async def rotate_refresh_token(
    db: AsyncSession, *, raw_token: str | None, settings: Settings, client: ClientInfo
) -> IssuedTokens:
    """Exchange a valid refresh token for a new access token and a new refresh token.

    Presenting a token that was already *rotated* is treated as theft (the token was
    copied and one copy already used): every refresh token of that user is revoked.
    Tokens revoked for other reasons (logout, password change) are simply rejected, so a
    stale browser tab cannot sign the user out of their newer sessions.
    """
    if not raw_token:
        raise _invalid_refresh("Refresh token missing")

    result = await db.execute(
        select(RefreshToken)
        .where(RefreshToken.token_hash == hash_refresh_token(raw_token))
        .with_for_update()
    )
    stored = result.scalar_one_or_none()
    if stored is None:
        raise _invalid_refresh()

    if stored.revoked_at is not None and stored.revoked_reason == RevokedReason.ROTATED:
        await revoke_all_refresh_tokens(db, stored.user_id, RevokedReason.REUSE_DETECTED)
        await db.commit()
        logger.warning("refresh_token_reuse_detected", user_id=str(stored.user_id))
        raise AppError(
            401,
            "REFRESH_TOKEN_REUSED",
            "Refresh token was already used; all sessions have been signed out",
        )

    if stored.revoked_at is not None or stored.expires_at <= _now():
        raise _invalid_refresh()

    user = await get_user_by_id(db, stored.user_id)
    if user is None or not user.is_active:
        raise _invalid_refresh()

    stored.revoked_at = _now()
    stored.revoked_reason = RevokedReason.ROTATED.value
    new_refresh = await _issue_refresh_token(db, user, settings, client)
    await db.commit()
    return IssuedTokens(create_access_token(user.user_id, settings), new_refresh, user)


async def logout(db: AsyncSession, *, raw_token: str | None) -> None:
    if not raw_token:
        return
    await db.execute(
        update(RefreshToken)
        .where(
            RefreshToken.token_hash == hash_refresh_token(raw_token),
            RefreshToken.revoked_at.is_(None),
        )
        .values(revoked_at=_now(), revoked_reason=RevokedReason.LOGOUT.value)
    )
    await db.commit()


async def update_profile(db: AsyncSession, user: User, *, full_name: str | None) -> User:
    user.full_name = full_name
    await db.commit()
    await db.refresh(user)
    return user


async def delete_account(db: AsyncSession, user: User, *, password: str) -> None:
    """Delete the user and, through ON DELETE CASCADE, everything that belongs to them."""
    if not await verify_password_async(password, user.password_hash):
        raise AppError(400, "INVALID_CURRENT_PASSWORD", "Current password is incorrect")
    user_id = user.user_id
    await db.execute(delete(User).where(User.user_id == user_id))
    await db.commit()
    logger.info("account_deleted", user_id=str(user_id))


async def change_password(
    db: AsyncSession, user: User, *, current_password: str, new_password: str
) -> None:
    if not await verify_password_async(current_password, user.password_hash):
        raise AppError(400, "INVALID_CURRENT_PASSWORD", "Current password is incorrect")
    if new_password.strip().lower() == user.email.lower():
        raise AppError(
            422, "VALIDATION_ERROR", "Password must not be the same as the email address"
        )
    user.password_hash = await hash_password_async(new_password)
    await revoke_all_refresh_tokens(db, user.user_id, RevokedReason.PASSWORD_CHANGE)
    await db.commit()
    logger.info("password_changed", user_id=str(user.user_id))
