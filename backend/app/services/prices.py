"""Historical prices: DB as a market-aware cache in front of the providers.

Flow: if a previous successful fetch covers the requested start and has not gone stale (the
next market close after it has not passed), serve stored bars. Otherwise fetch from providers,
validate (app.validation.ohlcv), upsert into price_bars, log to data_fetch_log, then serve.
"""

from __future__ import annotations

import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

import pandas as pd
import structlog
from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.market_hours import MARKET_TZ, is_stale, local_today, next_market_close
from app.core.markets import Exchange
from app.models.market_data import DataFetchLog, PriceBar
from app.models.security import Security
from app.providers.base import (
    Capability,
    ProviderNoDataError,
    ProviderNotSupportedError,
    ProviderUnavailableError,
    SecurityRef,
)
from app.providers.registry import ProviderRegistry
from app.schemas.market_data import (
    Freshness,
    PriceBarOut,
    PriceResponse,
    PriceSummary,
    Provenance,
)
from app.schemas.securities import SecuritySummary
from app.services.fetch_log import latest_fetch, log_fetch
from app.validation.ohlcv import validate_ohlcv

logger = structlog.get_logger(__name__)

# Calendar days looked back for each analysis period.
PERIOD_DAYS: dict[str, int] = {"1M": 31, "3M": 92, "6M": 183, "1Y": 366, "3Y": 1096, "5Y": 1827}
PRICE_BASIS: Literal["raw"] = "raw"  # raw OHLC; split/dividend-adjusted close kept in adj_close
NO_PRICE_DATA = "provider returned no price history"


def _dec(value: Any) -> Decimal | None:
    if value is None or pd.isna(value):
        return None
    return Decimal(str(round(float(value), 6)))


def _float(value: Decimal | None) -> float | None:
    return float(value) if value is not None else None


def period_range(exchange: Exchange, period: str, now: datetime) -> tuple[date, date]:
    end = local_today(exchange, now)
    return end - timedelta(days=PERIOD_DAYS[period]), end


async def _stored_bars(
    db: AsyncSession, security: Security, interval: str, start: date, end: date
) -> list[PriceBar]:
    result = await db.execute(
        select(PriceBar)
        .where(
            PriceBar.security_id == security.security_id,
            PriceBar.interval == interval,
            PriceBar.price_basis == PRICE_BASIS,
            # Never mix currencies: only bars in the listing's currency.
            PriceBar.currency == security.currency,
            PriceBar.trade_date >= start,
            PriceBar.trade_date <= end,
        )
        .order_by(PriceBar.trade_date)
        .execution_options(populate_existing=True)
    )
    return list(result.scalars().all())


async def _fetch_and_store(
    db: AsyncSession,
    registry: ProviderRegistry,
    security: Security,
    exchange: Exchange,
    interval: str,
    start: date,
    end: date,
) -> tuple[str, DataFetchLog | None, str | None]:
    """Returns (outcome, log entry, error message). outcome: success | no_data | error."""
    ref = SecurityRef(security.symbol, exchange)
    params = {
        "interval": interval,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "price_basis": PRICE_BASIS,
    }
    t0 = time.perf_counter()
    try:
        result = await registry.run(
            Capability.PRICE_HISTORY,
            exchange,
            # Provider end dates are exclusive: ask for one day past `end`.
            lambda p: p.get_price_history(
                ref, start, end + timedelta(days=1), interval, adjusted=False
            ),
        )
    except ProviderNoDataError as exc:
        entry = await log_fetch(
            db,
            security_id=security.security_id,
            dataset="prices",
            source=exc.provider,
            source_url=None,
            request_params=params,
            status="no_data",
            error=exc.message,
            duration_ms=int((time.perf_counter() - t0) * 1000),
        )
        await db.commit()
        return "no_data", entry, NO_PRICE_DATA
    except (ProviderUnavailableError, ProviderNotSupportedError) as exc:
        await log_fetch(
            db,
            security_id=security.security_id,
            dataset="prices",
            source=exc.provider,
            source_url=None,
            request_params=params,
            status="error",
            error=exc.message,
            duration_ms=int((time.perf_counter() - t0) * 1000),
        )
        await db.commit()
        return "error", None, exc.message

    frame = result.data
    prov = result.provenance
    if frame.currency != security.currency:
        # Rule 9: never mix currencies. Refuse rather than store under the wrong currency.
        await log_fetch(
            db,
            security_id=security.security_id,
            dataset="prices",
            source=prov.source,
            source_url=prov.source_url,
            request_params=params,
            status="error",
            error=f"currency {frame.currency} does not match listing currency {security.currency}",
            retrieved_at=prov.retrieved_at,
        )
        await db.commit()
        return "error", None, "provider currency does not match the listing currency"

    raw = frame.frame.reset_index()
    raw = raw.rename(columns={raw.columns[0]: "date"})
    clean, report = validate_ohlcv(raw, exchange_tz=MARKET_TZ[exchange], interval=interval)

    rows = [
        {
            "security_id": security.security_id,
            "trade_date": r["date"],
            "interval": interval,
            "price_basis": PRICE_BASIS,
            "open": _dec(r["open"]),
            "high": _dec(r["high"]),
            "low": _dec(r["low"]),
            "close": _dec(r["close"]),
            "adj_close": _dec(r["adj_close"]) if "adj_close" in clean.columns else None,
            "volume": None if pd.isna(r["volume"]) else int(r["volume"]),
            "currency": security.currency,
            "source": prov.source,
            "source_url": prov.source_url,
            "retrieved_at": prov.retrieved_at,
            "validation_flags": list(r["flags"]),
        }
        for r in clean.to_dict("records")
    ]
    for i in range(0, len(rows), 1000):
        stmt = insert(PriceBar).values(rows[i : i + 1000])
        ex = stmt.excluded
        stmt = stmt.on_conflict_do_update(
            constraint="pk_price_bars",
            set_={
                c: getattr(ex, c)
                for c in (
                    "open",
                    "high",
                    "low",
                    "close",
                    "adj_close",
                    "volume",
                    "currency",
                    "source",
                    "source_url",
                    "retrieved_at",
                    "validation_flags",
                )
            },
            # Never replace a stored bar that has a valid close with a newer row that lacks
            # one (providers sometimes return an incomplete row for the latest session).
            where=or_(ex.close.is_not(None), PriceBar.close.is_(None)),
        )
        await db.execute(stmt)
    entry = await log_fetch(
        db,
        security_id=security.security_id,
        dataset="prices",
        source=prov.source,
        source_url=prov.source_url,
        request_params=params,
        status="success" if rows else "no_data",
        row_count=len(rows),
        duration_ms=int((time.perf_counter() - t0) * 1000),
        retrieved_at=prov.retrieved_at,
        validation=report.model_dump(mode="json"),
    )
    await db.commit()
    logger.info(
        "prices_stored",
        symbol=security.symbol,
        exchange=exchange.value,
        rows=len(rows),
        quality=report.quality_score,
    )
    return ("success" if rows else "no_data"), entry, None if rows else NO_PRICE_DATA


def price_summary(bars: list[PriceBarOut]) -> PriceSummary:
    """Last two bars with a usable close (present, > 0, not flagged unusable)."""
    usable = [
        b
        for b in bars
        if b.close is not None
        and b.close > 0
        and not ({"missing_close", "non_positive_price"} & set(b.flags))
    ]
    if not usable:
        return PriceSummary(
            last_close=None,
            last_close_date=None,
            previous_close=None,
            previous_close_date=None,
            change=None,
            change_pct=None,
            reason="no valid close in range",
        )
    last = usable[-1]
    if len(usable) < 2:
        return PriceSummary(
            last_close=last.close,
            last_close_date=last.date,
            previous_close=None,
            previous_close_date=None,
            change=None,
            change_pct=None,
            reason="insufficient_history",
        )
    prev = usable[-2]
    last_close, prev_close = float(last.close or 0.0), float(prev.close or 0.0)  # filtered above
    change = last_close - prev_close
    return PriceSummary(
        last_close=last.close,
        last_close_date=last.date,
        previous_close=prev.close,
        previous_close_date=prev.date,
        change=round(change, 6),
        change_pct=round(change / prev_close * 100, 4),
    )


def _build_response(
    security: Security,
    exchange: Exchange,
    period: str,
    interval: str,
    start: date,
    end: date,
    bars: list[PriceBar],
    served_from: Literal["cache", "provider", "stale_cache", "none"],
    now: datetime,
    notes: list[str],
    empty_reason: str | None,
) -> PriceResponse:
    frame = pd.DataFrame(
        [
            {
                "date": b.trade_date,
                "open": _float(b.open),
                "high": _float(b.high),
                "low": _float(b.low),
                "close": _float(b.close),
                "adj_close": _float(b.adj_close),
                "volume": b.volume,
                "stored_flags": b.validation_flags,
            }
            for b in bars
        ],
        columns=["date", "open", "high", "low", "close", "adj_close", "volume", "stored_flags"],
    )
    clean, report = validate_ohlcv(
        frame.drop(columns=["stored_flags"]), exchange_tz=MARKET_TZ[exchange], interval=interval
    )
    if not bars and empty_reason:
        report.is_usable.reason = empty_reason
    stored = {b.trade_date: set(b.validation_flags) for b in bars}
    adj = {b.trade_date: _float(b.adj_close) for b in bars}
    out_bars = [
        PriceBarOut(
            date=r["date"],
            open=None if pd.isna(r["open"]) else float(r["open"]),
            high=None if pd.isna(r["high"]) else float(r["high"]),
            low=None if pd.isna(r["low"]) else float(r["low"]),
            close=None if pd.isna(r["close"]) else float(r["close"]),
            adj_close=adj.get(r["date"]),
            volume=None if pd.isna(r["volume"]) else int(r["volume"]),
            # Ingest-time flags (e.g. duplicate_conflict) + flags recomputed on this range.
            flags=sorted(set(r["flags"]) | stored.get(r["date"], set())),
        )
        for r in clean.to_dict("records")
    ]

    latest = max(bars, key=lambda b: b.retrieved_at) if bars else None
    retrieved_at = latest.retrieved_at if latest else None
    stale_after = next_market_close(exchange, retrieved_at) if retrieved_at else None
    freshness = Freshness(
        last_trade_date=bars[-1].trade_date if bars else None,
        age_hours=round(max(0.0, (now - retrieved_at).total_seconds() / 3600), 2)
        if retrieved_at
        else None,
        is_stale=served_from == "stale_cache"
        or (retrieved_at is not None and is_stale(exchange, retrieved_at, now)),
        stale_after=stale_after,
    )
    return PriceResponse(
        security=SecuritySummary.model_validate(security),
        period=period,
        interval=interval,
        start=start,
        end=end,
        currency=security.currency,
        price_basis=PRICE_BASIS,
        bars=out_bars,
        summary=price_summary(out_bars),
        validation=report,
        provenance=Provenance(
            source=latest.source if latest else None,
            source_url=latest.source_url if latest else None,
            retrieved_at=retrieved_at,
        ),
        freshness=freshness,
        served_from=served_from if bars else "none",
        notes=notes,
    )


async def get_prices(
    db: AsyncSession,
    registry: ProviderRegistry,
    security: Security,
    *,
    period: str,
    interval: str = "1d",
    refresh: bool = False,
    now: datetime | None = None,
) -> PriceResponse:
    now = now or datetime.now(UTC)
    exchange = Exchange(security.exchange)
    start, end = period_range(exchange, period, now)
    notes: list[str] = []

    if not refresh:
        previous = await latest_fetch(
            db,
            security.security_id,
            "prices",
            params={"interval": interval, "price_basis": PRICE_BASIS},
        )
        covers = (
            previous is not None
            and str(previous.request_params.get("start", "9999")) <= start.isoformat()
        )
        if previous is not None and covers and not is_stale(exchange, previous.retrieved_at, now):
            bars = await _stored_bars(db, security, interval, start, end)
            reason = NO_PRICE_DATA if previous.status == "no_data" else None
            return _build_response(
                security, exchange, period, interval, start, end, bars, "cache", now, notes, reason
            )

    outcome, _entry, message = await _fetch_and_store(
        db, registry, security, exchange, interval, start, end
    )
    bars = await _stored_bars(db, security, interval, start, end)
    if outcome == "error":
        if not bars:
            raise AppError(
                503,
                "PROVIDER_UNAVAILABLE",
                "Price data providers are unavailable right now. Please try again shortly.",
            )
        notes.append(f"Providers unavailable ({message}); serving previously stored prices.")
        return _build_response(
            security, exchange, period, interval, start, end, bars, "stale_cache", now, notes, None
        )
    return _build_response(
        security, exchange, period, interval, start, end, bars, "provider", now, notes, message
    )
