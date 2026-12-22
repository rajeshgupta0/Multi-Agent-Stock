"""/api/v1/auth — thin router; logic lives in app.services.auth_service."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.deps import client_ip, enforce_auth_rate_limit, get_current_user
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.rate_limit import RateLimiter, get_rate_limiter
from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import (
    ChangePasswordRequest,
    DeleteAccountRequest,
    LoginRequest,
    RegisterRequest,
    TokenResponse,
    UpdateMeRequest,
    UserOut,
    UserResponse,
)
from app.services import auth_service
from app.services.auth_service import ClientInfo, IssuedTokens

router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_COOKIE_NAME = "refresh_token"
REFRESH_COOKIE_PATH = "/api/v1/auth"


def _check_origin(request: Request, settings: Settings) -> None:
    """The cookie endpoints accept browser requests only from the web app's own origin, so that
    another site cannot trigger them when the cookie is SameSite=None."""
    origin = request.headers.get("origin")
    if origin is not None and origin not in settings.cors_origins:
        raise AppError(403, "ORIGIN_NOT_ALLOWED", "This origin may not use the session cookie")


def _client(request: Request) -> ClientInfo:
    return ClientInfo(user_agent=request.headers.get("user-agent"), ip=client_ip(request))


def _set_refresh_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=token,
        max_age=settings.REFRESH_TOKEN_DAYS * 24 * 60 * 60,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite=settings.COOKIE_SAMESITE,
    )


def _clear_refresh_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite=settings.COOKIE_SAMESITE,
    )


def _token_response(issued: IssuedTokens, response: Response, settings: Settings) -> TokenResponse:
    _set_refresh_cookie(response, issued.refresh_token, settings)
    response.headers["Cache-Control"] = "no-store"
    return TokenResponse(
        access_token=issued.access.token,
        expires_in=issued.access.expires_in,
        user=UserOut.model_validate(issued.user),
    )


@router.post("/register", status_code=status.HTTP_201_CREATED, response_model=UserResponse)
async def register(
    body: RegisterRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    limiter: RateLimiter = Depends(get_rate_limiter),
) -> UserResponse:
    await enforce_auth_rate_limit(request, "register", body.email, settings, limiter)
    user = await auth_service.register_user(
        db, email=body.email, password=body.password, full_name=body.full_name
    )
    return UserResponse(user=UserOut.model_validate(user))


@router.post("/login", response_model=TokenResponse)
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    limiter: RateLimiter = Depends(get_rate_limiter),
) -> TokenResponse:
    await enforce_auth_rate_limit(request, "login", body.email, settings, limiter)
    issued = await auth_service.login(
        db, email=body.email, password=body.password, settings=settings, client=_client(request)
    )
    return _token_response(issued, response, settings)


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    limiter: RateLimiter = Depends(get_rate_limiter),
) -> TokenResponse:
    _check_origin(request, settings)
    # Per IP only: the caller is identified by the cookie, which may be stolen or forged.
    ip = client_ip(request)
    result = await limiter.hit(f"refresh:ip:{ip}", settings.AUTH_RATE_LIMIT_PER_IP_PER_MINUTE, 60)
    if not result.allowed:
        raise AppError(
            429,
            "RATE_LIMITED",
            "Too many attempts. Please wait and try again.",
            details={"retry_after_seconds": result.retry_after_seconds},
            headers={"Retry-After": str(result.retry_after_seconds)},
        )
    issued = await auth_service.rotate_refresh_token(
        db,
        raw_token=request.cookies.get(REFRESH_COOKIE_NAME),
        settings=settings,
        client=_client(request),
    )
    return _token_response(issued, response, settings)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    _check_origin(request, settings)
    await auth_service.logout(db, raw_token=request.cookies.get(REFRESH_COOKIE_NAME))
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_refresh_cookie(response, settings)
    return response


@router.get("/me", response_model=UserResponse)
async def read_me(user: User = Depends(get_current_user)) -> UserResponse:
    return UserResponse(user=UserOut.model_validate(user))


@router.patch("/me", response_model=UserResponse)
async def update_me(
    body: UpdateMeRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UserResponse:
    updated = await auth_service.update_profile(db, user, full_name=body.full_name)
    return UserResponse(user=UserOut.model_validate(updated))


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
async def delete_me(
    body: DeleteAccountRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    limiter: RateLimiter = Depends(get_rate_limiter),
) -> Response:
    await enforce_auth_rate_limit(request, "delete-account", user.email, settings, limiter)
    await auth_service.delete_account(db, user, password=body.password)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_refresh_cookie(response, settings)
    return response


@router.post("/me/change-password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    body: ChangePasswordRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    await auth_service.change_password(
        db, user, current_password=body.current_password, new_password=body.new_password
    )
    # Every refresh token is now revoked, including this browser's: clear the cookie too.
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_refresh_cookie(response, settings)
    return response
