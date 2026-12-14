from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.deps import get_current_user, get_now, prices_limited, search_limited
from app.core.errors import AppError
from app.core.markets import SYMBOL_REGEX, Exchange, is_valid_symbol
from app.db.session import get_db
from app.models.security import Security
from app.models.user import User
from app.providers.news.registry import NewsSources, get_news_sources
from app.providers.registry import ProviderRegistry, get_provider_registry
from app.schemas.market_data import FinancialsResponse, PriceResponse, ProfileResponse
from app.schemas.news import NewsResponse
from app.schemas.securities import SearchResponse, SecurityOut
from app.services import fundamentals, news, prices, search_service, user_data_service

router = APIRouter(prefix="/securities", tags=["securities"])


def parse_exchanges(raw: str | None) -> frozenset[Exchange] | None:
    if raw is None or not raw.strip():
        return None
    out: set[Exchange] = set()
    for part in raw.split(","):
        value = part.strip().upper()
        if not value:
            continue
        try:
            out.add(Exchange(value))
        except ValueError as exc:
            raise AppError(
                422,
                "VALIDATION_ERROR",
                f"Unknown exchange '{part.strip()}'",
                details={"allowed": [e.value for e in Exchange]},
            ) from exc
    return frozenset(out) or None


@router.get("/search", response_model=SearchResponse)
async def search(
    q: str = Query(min_length=1, max_length=search_service.QUERY_MAX_LENGTH),
    exchanges: str | None = Query(
        default=None, description="Comma-separated, e.g. NSE,BSE. Default: your preferred markets."
    ),
    user: User = Depends(search_limited),
    db: AsyncSession = Depends(get_db),
    registry: ProviderRegistry = Depends(get_provider_registry),
) -> SearchResponse:
    selected = parse_exchanges(exchanges)
    if selected is None:
        prefs = await user_data_service.get_or_create_preferences(db, user.user_id)
        selected = frozenset(Exchange(m) for m in prefs.preferred_markets)
    return await search_service.search_securities(db, registry, q, selected)


async def resolve_path_security(
    exchange: str,
    symbol: str,
    db: AsyncSession = Depends(get_db),
) -> Security:
    parsed = parse_exchanges(exchange)
    if parsed is None or len(parsed) != 1:
        raise AppError(422, "VALIDATION_ERROR", "Exactly one exchange is required")
    (ex,) = parsed
    symbol = symbol.strip().upper()
    if not is_valid_symbol(symbol):
        raise AppError(
            422,
            "VALIDATION_ERROR",
            "Invalid symbol: use 1-20 characters A-Z, 0-9, '.', '&' or '-'.",
            {"pattern": SYMBOL_REGEX},
        )
    security = await search_service.get_security(db, symbol, ex)
    if security is None:
        raise AppError(
            404, "SECURITY_NOT_FOUND", f"No listed security {symbol.upper()} found on {ex.value}"
        )
    return security


@router.get("/{exchange}/{symbol}", response_model=SecurityOut)
async def get_security(
    _: User = Depends(get_current_user),
    security: Security = Depends(resolve_path_security),
) -> SecurityOut:
    return SecurityOut.model_validate(security)


@router.get("/{exchange}/{symbol}/prices", response_model=PriceResponse)
async def get_prices(
    period: Literal["1M", "3M", "6M", "1Y", "3Y", "5Y"] | None = Query(
        default=None, description="Default: your preferred analysis period"
    ),
    interval: Literal["1d", "1wk", "1mo"] = "1d",
    refresh: bool = False,
    user: User = Depends(prices_limited),
    security: Security = Depends(resolve_path_security),
    db: AsyncSession = Depends(get_db),
    registry: ProviderRegistry = Depends(get_provider_registry),
) -> PriceResponse:
    chosen: str = period or ""
    if not chosen:
        prefs = await user_data_service.get_or_create_preferences(db, user.user_id)
        chosen = prefs.analysis_period
    return await prices.get_prices(
        db, registry, security, period=chosen, interval=interval, refresh=refresh
    )


@router.get("/{exchange}/{symbol}/profile", response_model=ProfileResponse)
async def get_profile(
    refresh: bool = False,
    _: User = Depends(get_current_user),
    security: Security = Depends(resolve_path_security),
    db: AsyncSession = Depends(get_db),
    registry: ProviderRegistry = Depends(get_provider_registry),
) -> ProfileResponse:
    return await fundamentals.get_profile(db, registry, security, refresh=refresh)


@router.get("/{exchange}/{symbol}/financials", response_model=FinancialsResponse)
async def get_financials(
    statement: Literal["income", "balance", "cashflow"] = "income",
    period: Literal["annual", "quarterly"] = "annual",
    refresh: bool = False,
    _: User = Depends(get_current_user),
    security: Security = Depends(resolve_path_security),
    db: AsyncSession = Depends(get_db),
    registry: ProviderRegistry = Depends(get_provider_registry),
) -> FinancialsResponse:
    return await fundamentals.get_financials(
        db, registry, security, statement=statement, period=period, refresh=refresh
    )


@router.get("/{exchange}/{symbol}/news", response_model=NewsResponse)
async def get_news(
    days: int = Query(default=30, description="Window: last 7, 30 or 90 days"),
    type: Literal["all", "news", "official"] = Query(default="all"),
    refresh: bool = False,
    _: User = Depends(get_current_user),
    security: Security = Depends(resolve_path_security),
    db: AsyncSession = Depends(get_db),
    sources: NewsSources = Depends(get_news_sources),
    now: datetime = Depends(get_now),
) -> NewsResponse:
    # Query strings arrive as text, so the allowed windows are checked here explicitly.
    if days not in news.WINDOWS:
        raise AppError(
            422,
            "VALIDATION_ERROR",
            "days must be one of 7, 30 or 90",
            details=[
                {
                    "loc": ["query", "days"],
                    "msg": "Input should be 7, 30 or 90",
                    "type": "literal_error",
                }
            ],
        )
    return await news.get_news(
        db, sources, security, days=days, type_filter=type, refresh=refresh, now=now
    )
