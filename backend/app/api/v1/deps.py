"""Shared API dependencies."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.rate_limit import RateLimiter, get_rate_limiter
from app.core.security import InvalidTokenError, decode_access_token
from app.db.session import get_db
from app.models.user import User
from app.services.auth_service import get_user_by_id

_bearer = HTTPBearer(auto_error=False)
_WWW_AUTH = {"WWW-Authenticate": "Bearer"}


def _unauthorized(message: str) -> AppError:
    return AppError(401, "UNAUTHORIZED", message, headers=_WWW_AUTH)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized("Not authenticated")
    try:
        user_id = decode_access_token(credentials.credentials, settings)
    except InvalidTokenError as exc:
        raise _unauthorized(str(exc)) from exc

    user = await get_user_by_id(db, user_id)
    if user is None or not user.is_active:
        raise _unauthorized("Invalid access token")
    return user


def client_ip(request: Request) -> str:
    # X-Forwarded-For is deliberately ignored: it is client-controlled unless a trusted
    # proxy sets it. Run uvicorn with --proxy-headers behind a known proxy instead.
    return request.client.host if request.client else "unknown"


async def enforce_auth_rate_limit(
    request: Request,
    scope: str,
    email: str,
    settings: Settings,
    limiter: RateLimiter,
) -> None:
    """Limit per (IP, email) and, more loosely, per IP. Raises 429 when exceeded."""
    ip = client_ip(request)
    checks = (
        (f"{scope}:ip-email:{ip}:{email}", settings.AUTH_RATE_LIMIT_PER_MINUTE),
        (f"{scope}:ip:{ip}", settings.AUTH_RATE_LIMIT_PER_IP_PER_MINUTE),
    )
    for key, limit in checks:
        result = await limiter.hit(key, limit, 60)
        if not result.allowed:
            raise AppError(
                429,
                "RATE_LIMITED",
                "Too many attempts. Please wait and try again.",
                details={"retry_after_seconds": result.retry_after_seconds},
                headers={"Retry-After": str(result.retry_after_seconds)},
            )


def rate_limited(scope: str, setting: str, window_seconds: int) -> Callable[..., Awaitable[User]]:
    """Dependency: the current user, after counting one hit against a per-user limit.
    `setting` names the Settings attribute holding the limit for the window."""

    async def dependency(
        user: User = Depends(get_current_user),
        settings: Settings = Depends(get_settings),
        limiter: RateLimiter = Depends(get_rate_limiter),
    ) -> User:
        limit = int(getattr(settings, setting))
        result = await limiter.hit(f"{scope}:user:{user.user_id}", limit, window_seconds)
        if not result.allowed:
            raise AppError(
                429,
                "RATE_LIMITED",
                "Too many requests. Please wait and try again.",
                details={
                    "retry_after_seconds": result.retry_after_seconds,
                    "limit": limit,
                    "window_seconds": window_seconds,
                },
                headers={"Retry-After": str(result.retry_after_seconds)},
            )
        return user

    return dependency


search_limited = rate_limited("search", "SEARCH_RATE_LIMIT_PER_MINUTE", 60)
research_limited = rate_limited("research", "RESEARCH_RATE_LIMIT_PER_HOUR", 3600)
report_limited = rate_limited("report", "REPORT_RATE_LIMIT_PER_MINUTE", 60)
agent_run_limited = rate_limited("agent", "AGENT_RUN_RATE_LIMIT_PER_MINUTE", 60)
prices_limited = rate_limited("prices", "PRICE_RATE_LIMIT_PER_MINUTE", 60)


__all__ = [
    "agent_run_limited",
    "enforce_auth_rate_limit",
    "get_current_user",
    "get_rate_limiter",
    "prices_limited",
    "rate_limited",
    "report_limited",
    "research_limited",
    "search_limited",
]


def get_now() -> datetime:
    """Current time (UTC). A dependency so tests can pin the clock."""
    return datetime.now(UTC)
