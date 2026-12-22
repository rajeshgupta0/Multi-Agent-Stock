"""Watchlist, preferences and research history. All routes require auth and only ever touch
the current user's rows; another user's row is a 404."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.deps import get_current_user
from app.core.errors import AppError
from app.core.markets import Exchange
from app.db.session import get_db
from app.models.security import Security
from app.models.user import User
from app.providers.registry import ProviderRegistry, get_provider_registry
from app.reports.service import with_reports
from app.schemas.user_data import (
    PreferencesIn,
    PreferencesOut,
    ResearchPage,
    ResearchStatus,
    WatchlistAddRequest,
    WatchlistItemOut,
    WatchlistNoteUpdate,
    WatchlistResponse,
)
from app.services import search_service, user_data_service

router = APIRouter()

# ------------------------------------------------------------------ watchlist


@router.get("/watchlist", response_model=WatchlistResponse, tags=["watchlist"])
async def list_watchlist(
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> WatchlistResponse:
    items = await user_data_service.list_watchlist(db, user.user_id)
    return WatchlistResponse(items=[WatchlistItemOut.model_validate(i) for i in items])


@router.post(
    "/watchlist",
    response_model=WatchlistItemOut,
    status_code=status.HTTP_201_CREATED,
    tags=["watchlist"],
)
async def add_to_watchlist(
    body: WatchlistAddRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    registry: ProviderRegistry = Depends(get_provider_registry),
) -> WatchlistItemOut:
    security: Security | None
    if body.security_id is not None:
        security = await db.get(Security, body.security_id)
        if security is None:
            raise AppError(404, "SECURITY_NOT_FOUND", "Security not found")
    else:
        if body.symbol is None or body.exchange is None:  # unreachable: schema validates
            raise AppError(422, "VALIDATION_ERROR", "symbol and exchange are required")
        security = await search_service.resolve_security(db, registry, body.symbol, body.exchange)
    item = await user_data_service.add_to_watchlist(db, user.user_id, security, body.note)
    return WatchlistItemOut.model_validate(item)


@router.patch("/watchlist/{item_id}", response_model=WatchlistItemOut, tags=["watchlist"])
async def update_watchlist_note(
    item_id: uuid.UUID,
    body: WatchlistNoteUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WatchlistItemOut:
    item = await user_data_service.update_watchlist_note(db, user.user_id, item_id, body.note)
    return WatchlistItemOut.model_validate(item)


@router.delete("/watchlist/{item_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["watchlist"])
async def remove_from_watchlist(
    item_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    await user_data_service.remove_from_watchlist(db, user.user_id, item_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------------------------ preferences


@router.get("/preferences", response_model=PreferencesOut, tags=["preferences"])
async def get_preferences(
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> PreferencesOut:
    prefs = await user_data_service.get_or_create_preferences(db, user.user_id)
    return PreferencesOut.model_validate(prefs)


@router.put("/preferences", response_model=PreferencesOut, tags=["preferences"])
async def put_preferences(
    body: PreferencesIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PreferencesOut:
    prefs = await user_data_service.update_preferences(db, user.user_id, body)
    return PreferencesOut.model_validate(prefs)


# ------------------------------------------------------------------ research history


@router.get("/research", response_model=ResearchPage, tags=["research"])
async def list_research(
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    symbol: str | None = Query(default=None, max_length=20, pattern=r"^[A-Za-z0-9.&-]{1,20}$"),
    q: str | None = Query(default=None, max_length=100, description="Company name or ticker"),
    status: ResearchStatus | None = Query(default=None),
    exchange: Exchange | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ResearchPage:
    items, total = await user_data_service.list_research(
        db,
        user.user_id,
        page=page,
        size=size,
        symbol=symbol,
        q=q,
        status=status,
        exchange=exchange.value if exchange else None,
    )
    return ResearchPage(
        items=await with_reports(db, user.user_id, items),
        page=page,
        size=size,
        total=total,
    )


@router.delete("/research/{task_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["research"])
async def delete_research(
    task_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    await user_data_service.delete_research(db, user.user_id, task_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
