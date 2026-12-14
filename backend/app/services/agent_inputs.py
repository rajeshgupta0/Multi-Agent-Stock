"""Build agent inputs from the Module 2 data services (prices, profile, statements).

A data source that is unavailable becomes an explicit "not available" in the input (and a
data gap in the output) rather than failing the whole run.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.common.schemas import Provenance, SecurityRef
from app.agents.fundamental.schemas import (
    CompanyFundamentals,
    LatestPrice,
    ProfileData,
    StatementPeriodData,
    StatementSet,
)
from app.core.errors import AppError
from app.core.markets import Exchange
from app.models.market_data import CompanyProfileRow
from app.models.security import Security
from app.providers.registry import ProviderRegistry
from app.schemas.market_data import FinancialsResponse, PriceResponse, ProfileResponse
from app.services import fundamentals, prices, search_service

logger = structlog.get_logger(__name__)

MAX_PEERS = 5
# Window searched for the latest valid close (1Y is usually already cached by the Overview).
PRICE_LOOKBACK_FOR_LATEST = "1Y"


def security_ref(security: Security) -> SecurityRef:
    return SecurityRef(
        symbol=security.symbol, exchange=Exchange(security.exchange), currency=security.currency
    )


def _provenance(p: object, as_of: object = None) -> Provenance | None:
    source = getattr(p, "source", None)
    retrieved = getattr(p, "retrieved_at", None)
    if not source or retrieved is None:
        return None
    return Provenance(
        source=str(source),
        source_url=getattr(p, "source_url", None),
        retrieved_at=retrieved,
        as_of_date=as_of,  # type: ignore[arg-type]
    )


def _statement_set(resp: FinancialsResponse | None, reason: str | None = None) -> StatementSet:
    if resp is None:
        return StatementSet(available=False, reason=reason or "statement not available")
    if not resp.available:
        return StatementSet(
            available=False, reason=resp.reason, reported_currency=resp.reported_currency
        )
    return StatementSet(
        available=True,
        reported_currency=resp.reported_currency,
        provenance=_provenance(resp.provenance),
        periods=[
            StatementPeriodData(
                fiscal_period_end=p.fiscal_period_end,
                items=dict(p.items),
                validation_flags=list(p.validation_flags),
            )
            for p in resp.periods
        ],
    )


async def _safe_financials(
    db: AsyncSession,
    registry: ProviderRegistry,
    security: Security,
    statement: Literal["income", "balance", "cashflow"],
    period: Literal["annual", "quarterly"],
) -> tuple[FinancialsResponse | None, str | None]:
    try:
        resp = await fundamentals.get_financials(
            db,
            registry,
            security,
            statement=statement,
            period=period,
        )
        return resp, None
    except AppError as exc:
        logger.warning(
            "agent_input_statement_unavailable", statement=statement, period=period, code=exc.code
        )
        return None, f"{statement} ({period}) unavailable: {exc.message}"


async def latest_price(
    db: AsyncSession, registry: ProviderRegistry, security: Security
) -> tuple[LatestPrice, PriceResponse | None]:
    try:
        resp = await prices.get_prices(db, registry, security, period=PRICE_LOOKBACK_FOR_LATEST)
    except AppError:
        return LatestPrice(value=None, date=None, currency=security.currency), None
    return (
        LatestPrice(
            value=resp.summary.last_close, date=resp.summary.last_close_date, currency=resp.currency
        ),
        resp,
    )


async def company_fundamentals(
    db: AsyncSession, registry: ProviderRegistry, security: Security
) -> CompanyFundamentals:
    price, price_resp = await latest_price(db, registry, security)
    try:
        profile_resp: ProfileResponse | None = await fundamentals.get_profile(
            db, registry, security
        )
    except AppError:
        profile_resp = None
    profile = None
    provenance: list[Provenance] = []
    if price_resp is not None and (pv := _provenance(price_resp.provenance, price.date)):
        provenance.append(pv)
    if profile_resp is not None and profile_resp.available and profile_resp.profile:
        p = profile_resp.profile
        profile = ProfileData(
            name=p.name,
            sector=p.sector,
            industry=p.industry,
            country=p.country,
            market_cap=p.market_cap,
            shares_outstanding=p.shares_outstanding,
            currency=p.currency,
        )
        if pv := _provenance(profile_resp.provenance):
            provenance.append(pv)

    sets: dict[str, StatementSet] = {}
    statements: tuple[Literal["income", "balance", "cashflow"], ...] = (
        "income",
        "balance",
        "cashflow",
    )
    period_types: tuple[Literal["annual", "quarterly"], ...] = ("annual", "quarterly")
    for statement in statements:
        for period in period_types:
            resp, reason = await _safe_financials(db, registry, security, statement, period)
            sets[f"{statement}_{period}"] = _statement_set(resp, reason)
            if resp is not None and resp.available and (pv := _provenance(resp.provenance)):
                provenance.append(pv)

    return CompanyFundamentals(
        security=security_ref(security),
        latest_price=price,
        profile=profile,
        shares_outstanding=profile.shares_outstanding if profile else None,
        provenance=provenance,
        **sets,
    )


async def find_peers(
    db: AsyncSession,
    security: Security,
    industry: str | None,
    explicit: list[tuple[str, str]] | None = None,
) -> list[Security]:
    """Explicit peers first; else securities whose stored profile has the same industry."""
    out: list[Security] = []
    if explicit:
        for exchange, symbol in explicit[:MAX_PEERS]:
            peer = await search_service.get_security(db, symbol, Exchange(exchange))
            if peer is not None and peer.security_id != security.security_id:
                out.append(peer)
        return out
    if not industry:
        return out
    result = await db.execute(
        select(Security)
        .join(CompanyProfileRow, CompanyProfileRow.security_id == Security.security_id)
        .where(
            CompanyProfileRow.industry == industry,
            Security.security_id != security.security_id,
            Security.is_active.is_(True),
        )
        .order_by(CompanyProfileRow.market_cap.desc().nulls_last())
        .limit(MAX_PEERS)
    )
    return list(result.scalars().all())


def now_utc() -> datetime:
    return datetime.now(UTC)
