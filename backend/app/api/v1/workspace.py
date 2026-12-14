"""Workspace dashboard summary and the compare view."""

from __future__ import annotations

import re
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.deps import get_current_user, prices_limited
from app.core.errors import AppError
from app.core.markets import Exchange
from app.db.session import get_db
from app.models.security import Security
from app.models.user import User
from app.providers.registry import ProviderRegistry, get_provider_registry
from app.schemas.workspace import CompareResponse, WorkspaceSummary
from app.services import search_service, workspace_service

router = APIRouter(tags=["workspace"])

ITEM = re.compile(r"^(NSE|BSE|NYSE|NASDAQ):([A-Z0-9.&-]{1,20})$")


@router.get("/workspace/summary", response_model=WorkspaceSummary)
async def workspace_summary(
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> WorkspaceSummary:
    return await workspace_service.summary(db, user.user_id)


@router.get("/compare", response_model=CompareResponse)
async def compare(
    securities: str = Query(
        ...,
        description="2-4 comma-separated EXCHANGE:SYMBOL items, e.g. NSE:INFY,NSE:TCS",
        max_length=120,
    ),
    period: Literal["1M", "3M", "6M", "1Y", "3Y", "5Y"] = "1Y",
    user: User = Depends(prices_limited),
    db: AsyncSession = Depends(get_db),
    registry: ProviderRegistry = Depends(get_provider_registry),
) -> CompareResponse:
    raw = [s.strip().upper() for s in securities.split(",") if s.strip()]
    keys = list(dict.fromkeys(raw))
    if not 2 <= len(keys) <= 4:
        raise AppError(422, "VALIDATION_ERROR", "Pick between 2 and 4 different securities.")
    resolved: list[Security] = []
    for key in keys:
        m = ITEM.match(key)
        if m is None:
            raise AppError(
                422, "VALIDATION_ERROR", f"Invalid security '{key}'; use EXCHANGE:SYMBOL."
            )
        exchange = Exchange(m.group(1))
        sec = await search_service.get_security(db, m.group(2), exchange)
        if sec is None:
            raise AppError(
                404,
                "SECURITY_NOT_FOUND",
                f"No listed security {m.group(2)} found on {exchange.value}",
            )
        resolved.append(sec)
    return await workspace_service.compare(db, registry, user.user_id, resolved, period)
