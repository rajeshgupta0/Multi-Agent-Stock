"""Company profile and financial statements, cached in the DB in front of the providers.

Freshness: profiles go stale at the next market close (market cap moves daily); statements
after STATEMENT_TTL (they change at most quarterly). A provider with nothing to offer is not an
error: the response says `available: false` with a reason.
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal

import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.market_hours import is_stale, next_market_close
from app.core.markets import Exchange
from app.models.market_data import CompanyProfileRow, FinancialStatementRow
from app.models.security import Security
from app.providers.base import (
    Capability,
    MarketDataProvider,
    ProviderNoDataError,
    ProviderNotSupportedError,
    ProviderResult,
    ProviderUnavailableError,
    SecurityRef,
    StatementFrame,
)
from app.providers.registry import ProviderRegistry
from app.schemas.market_data import (
    CompanyProfileOut,
    DerivedItem,
    FinancialsResponse,
    Freshness,
    ProfileResponse,
    Provenance,
    StatementPeriodOut,
)
from app.schemas.securities import SecuritySummary
from app.services.fetch_log import latest_fetch, log_fetch
from app.services.statements import CANONICAL_ITEMS, StatementType, normalise_statement

logger = structlog.get_logger(__name__)

STATEMENT_TTL = timedelta(days=7)
STATEMENT_LABEL: dict[StatementType, str] = {
    "income": "income statement",
    "balance": "balance sheet",
    "cashflow": "cash flow statement",
}
ServedFrom = Literal["cache", "provider", "stale_cache", "none"]


def _unavailable(message: str) -> AppError:
    return AppError(503, "PROVIDER_UNAVAILABLE", message)


def _ms(t0: float) -> int:
    return int((time.perf_counter() - t0) * 1000)


# ------------------------------------------------------------------ profile


def _profile_response(
    security: Security,
    row: CompanyProfileRow | None,
    served_from: ServedFrom,
    now: datetime,
    reason: str | None = None,
) -> ProfileResponse:
    summary = SecuritySummary.model_validate(security)
    if row is None:
        return ProfileResponse(
            security=summary,
            available=False,
            reason=reason or "provider returned no company profile",
            provenance=Provenance(source=None, source_url=None, retrieved_at=None),
            served_from="none",
        )
    exchange = Exchange(security.exchange)
    profile = CompanyProfileOut(
        name=row.name,
        description=row.description,
        sector=row.sector,
        industry=row.industry,
        exchange=row.exchange,
        country=row.country,
        website=row.website,
        employees=row.employees,
        market_cap=float(row.market_cap) if row.market_cap is not None else None,
        shares_outstanding=float(row.shares_outstanding)
        if row.shares_outstanding is not None
        else None,
        currency=row.currency,
    )
    return ProfileResponse(
        security=summary,
        available=True,
        reason=reason,
        profile=profile,
        unavailable_fields=[k for k, v in profile.model_dump().items() if v is None],
        provenance=Provenance(
            source=row.source, source_url=row.source_url, retrieved_at=row.retrieved_at
        ),
        freshness=Freshness(
            last_trade_date=None,
            age_hours=round(max(0.0, (now - row.retrieved_at).total_seconds() / 3600), 2),
            is_stale=served_from == "stale_cache" or is_stale(exchange, row.retrieved_at, now),
            stale_after=next_market_close(exchange, row.retrieved_at),
        ),
        served_from=served_from,
    )


async def get_profile(
    db: AsyncSession,
    registry: ProviderRegistry,
    security: Security,
    *,
    refresh: bool = False,
    now: datetime | None = None,
) -> ProfileResponse:
    now = now or datetime.now(UTC)
    exchange = Exchange(security.exchange)
    row = await db.get(CompanyProfileRow, security.security_id)
    if row is not None and not refresh and not is_stale(exchange, row.retrieved_at, now):
        return _profile_response(security, row, "cache", now)

    ref = SecurityRef(security.symbol, exchange)
    t0 = time.perf_counter()
    try:
        result = await registry.run(Capability.PROFILE, exchange, lambda p: p.get_profile(ref))
    except ProviderNoDataError as exc:
        await log_fetch(
            db,
            security_id=security.security_id,
            dataset="profile",
            source=exc.provider,
            source_url=None,
            request_params={},
            status="no_data",
            error=exc.message,
            duration_ms=_ms(t0),
        )
        await db.commit()
        return _profile_response(
            security,
            row,
            "stale_cache" if row else "none",
            now,
            None if row else "provider returned no company profile",
        )
    except (ProviderUnavailableError, ProviderNotSupportedError) as exc:
        await log_fetch(
            db,
            security_id=security.security_id,
            dataset="profile",
            source=exc.provider,
            source_url=None,
            request_params={},
            status="error",
            error=exc.message,
            duration_ms=_ms(t0),
        )
        await db.commit()
        if row is None:
            raise _unavailable("Company profile providers are unavailable right now.") from exc
        return _profile_response(security, row, "stale_cache", now)

    p, prov = result.data, result.provenance
    market_cap = p.market_cap
    if p.currency and p.currency != security.currency:
        # Never mix currencies: a market cap in another currency is not stored.
        logger.warning(
            "profile_currency_mismatch", symbol=security.symbol, provider_currency=p.currency
        )
        market_cap = None
    values = {
        "security_id": security.security_id,
        "name": p.name,
        "description": p.description,
        "sector": p.sector,
        "industry": p.industry,
        "exchange": security.exchange,
        "country": p.country,
        "website": p.website,
        "employees": p.employees,
        "market_cap": Decimal(str(market_cap)) if market_cap is not None else None,
        "shares_outstanding": Decimal(str(p.shares_outstanding))
        if p.shares_outstanding is not None
        else None,
        "currency": security.currency,
        "source": prov.source,
        "source_url": prov.source_url,
        "retrieved_at": prov.retrieved_at,
    }
    stmt = insert(CompanyProfileRow).values(values)
    stmt = stmt.on_conflict_do_update(
        index_elements=["security_id"], set_={k: v for k, v in values.items() if k != "security_id"}
    )
    await db.execute(stmt)
    await log_fetch(
        db,
        security_id=security.security_id,
        dataset="profile",
        source=prov.source,
        source_url=prov.source_url,
        request_params={},
        status="success",
        row_count=1,
        duration_ms=_ms(t0),
        retrieved_at=prov.retrieved_at,
    )
    await db.commit()
    row = await db.get(CompanyProfileRow, security.security_id, populate_existing=True)
    return _profile_response(security, row, "provider", now)


# ------------------------------------------------------------------ financial statements


async def _stored_statements(
    db: AsyncSession, security: Security, statement: StatementType, period: str
) -> list[FinancialStatementRow]:
    result = await db.execute(
        select(FinancialStatementRow)
        .where(
            FinancialStatementRow.security_id == security.security_id,
            FinancialStatementRow.statement_type == statement,
            FinancialStatementRow.period_type == period,
        )
        .order_by(FinancialStatementRow.fiscal_period_end.desc())
        .execution_options(populate_existing=True)
    )
    return list(result.scalars().all())


def _financials_response(
    security: Security,
    statement: StatementType,
    period: Literal["annual", "quarterly"],
    rows: list[FinancialStatementRow],
    served_from: ServedFrom,
    reason: str | None = None,
    notes: list[str] | None = None,
) -> FinancialsResponse:
    canonical = list(CANONICAL_ITEMS[statement])
    notes = list(notes or [])
    if not rows:
        return FinancialsResponse(
            security=SecuritySummary.model_validate(security),
            statement=statement,
            period=period,
            available=False,
            reason=reason or f"provider returned no {STATEMENT_LABEL[statement]}",
            currency=security.currency,
            reported_currency=None,
            canonical_items=canonical,
            unavailable_items=canonical,
            provenance=Provenance(source=None, source_url=None, retrieved_at=None),
            served_from="none",
            notes=notes,
        )
    periods = [
        StatementPeriodOut(
            fiscal_period_end=r.fiscal_period_end,
            items={k: r.line_items.get(k) for k in canonical},
            unavailable_items=list(r.unavailable_items),
            derived_items={
                k: DerivedItem(formula=str(v["formula"])) for k, v in r.derived_items.items()
            },
            validation_flags=list(r.validation_flags),
        )
        for r in rows
    ]
    reported = {r.reported_currency for r in rows}
    reported_currency = rows[0].reported_currency
    top_flags: set[str] = set()
    if len(reported) > 1:
        top_flags.add("mixed_reported_currencies")
    if reported_currency is None:
        top_flags.add("reported_currency_unknown")
    elif reported_currency != security.currency:
        top_flags.add("reported_currency_differs_from_trading_currency")
        notes.append(
            f"Statement values are in {reported_currency}; the listing trades in "
            f"{security.currency}. Do not combine them without an explicit conversion."
        )
    latest = max(rows, key=lambda r: r.retrieved_at)
    return FinancialsResponse(
        security=SecuritySummary.model_validate(security),
        statement=statement,
        period=period,
        available=True,
        reason=reason,
        currency=security.currency,
        reported_currency=reported_currency,
        unit=rows[0].unit,
        scale=rows[0].scale,
        canonical_items=canonical,
        periods=periods,
        unavailable_items=[k for k in canonical if all(p.items[k] is None for p in periods)],
        validation_flags=sorted(top_flags | {f for p in periods for f in p.validation_flags}),
        provenance=Provenance(
            source=latest.source, source_url=latest.source_url, retrieved_at=latest.retrieved_at
        ),
        served_from=served_from,
        notes=notes,
    )


def _statement_call(
    statement: StatementType, ref: SecurityRef, period: Literal["annual", "quarterly"]
) -> Callable[[MarketDataProvider], Awaitable[ProviderResult[StatementFrame]]]:
    def call(p: MarketDataProvider) -> Awaitable[ProviderResult[StatementFrame]]:
        if statement == "income":
            return p.get_income_statement(ref, period)
        if statement == "balance":
            return p.get_balance_sheet(ref, period)
        return p.get_cash_flow(ref, period)

    return call


async def get_financials(
    db: AsyncSession,
    registry: ProviderRegistry,
    security: Security,
    *,
    statement: StatementType,
    period: Literal["annual", "quarterly"],
    refresh: bool = False,
    now: datetime | None = None,
) -> FinancialsResponse:
    now = now or datetime.now(UTC)
    exchange = Exchange(security.exchange)
    rows = await _stored_statements(db, security, statement, period)
    previous = await latest_fetch(db, security.security_id, statement, params={"period": period})
    if not refresh and previous is not None and now - previous.retrieved_at < STATEMENT_TTL:
        return _financials_response(security, statement, period, rows, "cache")

    ref = SecurityRef(security.symbol, exchange)
    params = {"period": period}
    t0 = time.perf_counter()
    try:
        result: ProviderResult[StatementFrame] = await registry.run(
            Capability.STATEMENTS, exchange, _statement_call(statement, ref, period)
        )
    except ProviderNoDataError as exc:
        await log_fetch(
            db,
            security_id=security.security_id,
            dataset=statement,
            source=exc.provider,
            source_url=None,
            request_params=params,
            status="no_data",
            error=exc.message,
            duration_ms=_ms(t0),
        )
        await db.commit()
        return _financials_response(
            security, statement, period, rows, "stale_cache" if rows else "none"
        )
    except (ProviderUnavailableError, ProviderNotSupportedError) as exc:
        await log_fetch(
            db,
            security_id=security.security_id,
            dataset=statement,
            source=exc.provider,
            source_url=None,
            request_params=params,
            status="error",
            error=exc.message,
            duration_ms=_ms(t0),
        )
        await db.commit()
        if not rows:
            raise _unavailable("Financial statement providers are unavailable right now.") from exc
        return _financials_response(
            security,
            statement,
            period,
            rows,
            "stale_cache",
            notes=["Providers unavailable; serving previously stored statements."],
        )

    sf, prov = result.data, result.provenance
    normalised = normalise_statement(sf.frame, prov.source, statement)
    for np_ in normalised:
        values = {
            "security_id": security.security_id,
            "statement_type": statement,
            "period_type": period,
            "fiscal_period_end": np_.fiscal_period_end,
            "currency": security.currency,
            "reported_currency": sf.currency,
            "line_items": np_.items,
            "unavailable_items": np_.unavailable_items,
            "derived_items": np_.derived_items,
            "validation_flags": np_.validation_flags,
            "unit": "absolute",
            "scale": 1,
            "source": prov.source,
            "source_url": prov.source_url,
            "retrieved_at": prov.retrieved_at,
        }
        stmt = insert(FinancialStatementRow).values(values)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_financial_statements_period",
            set_={
                k: v
                for k, v in values.items()
                if k not in ("security_id", "statement_type", "period_type", "fiscal_period_end")
            },
        )
        await db.execute(stmt)
    await log_fetch(
        db,
        security_id=security.security_id,
        dataset=statement,
        source=prov.source,
        source_url=prov.source_url,
        request_params=params,
        status="success" if normalised else "no_data",
        row_count=len(normalised),
        duration_ms=_ms(t0),
        retrieved_at=prov.retrieved_at,
    )
    await db.commit()
    rows = await _stored_statements(db, security, statement, period)
    return _financials_response(security, statement, period, rows, "provider")
