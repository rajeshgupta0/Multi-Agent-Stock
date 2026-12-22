"""Exchange rates for companies whose statements and share price use different currencies.

A rate is a retrieved market value with a source and a date, like any price. If none can be
retrieved the caller gets None and the ratios that need it stay "not available"."""

from __future__ import annotations

from datetime import date, timedelta

import structlog

from app.agents.common.schemas import Provenance
from app.agents.fundamental.schemas import FxConversion
from app.core.markets import Exchange
from app.providers.base import Capability, ProviderError, SecurityRef
from app.providers.registry import ProviderRegistry

logger = structlog.get_logger(__name__)
LOOKBACK_DAYS = 10  # covers weekends and holidays


async def fetch_rate(
    registry: ProviderRegistry, from_currency: str, to_currency: str, on: date
) -> tuple[FxConversion, Provenance] | None:
    """The last daily close of the pair on or before `on` (at most LOOKBACK_DAYS earlier)."""
    symbol = f"{from_currency}{to_currency}=X"
    ref = SecurityRef(symbol, Exchange.NASDAQ)  # pairs have no exchange suffix
    try:
        result = await registry.run(
            Capability.PRICE_HISTORY,
            None,
            lambda p: p.get_price_history(
                ref,
                on - timedelta(days=LOOKBACK_DAYS),
                on + timedelta(days=1),  # the end date is exclusive for some providers
                adjusted=False,
            ),
        )
    except ProviderError as exc:
        logger.info("fx_rate_unavailable", symbol=symbol, error=str(exc)[:200])
        return None
    if (result.data.currency or "").upper() != to_currency:
        logger.warning("fx_rate_wrong_currency", symbol=symbol, currency=result.data.currency)
        return None
    closes = result.data.frame["close"].dropna()
    usable = [(i.date(), float(v)) for i, v in closes.items() if i.date() <= on and v > 0]  # type: ignore[attr-defined]
    if not usable:
        return None
    day, rate = usable[-1]
    source = f"{result.provenance.source} {symbol}"
    return (
        FxConversion(
            from_currency=from_currency,
            to_currency=to_currency,
            rate=rate,
            source=source,
            as_of=day,
        ),
        Provenance(
            source=source,
            source_url=result.provenance.source_url,
            retrieved_at=result.provenance.retrieved_at,
            as_of_date=day,
        ),
    )
