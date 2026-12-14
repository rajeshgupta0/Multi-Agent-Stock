"""Benchmark series for the Risk agent, fetched through the market-data provider registry.

NSE/BSE listings are compared with NIFTY 50 (^NSEI, INR); NYSE/Nasdaq with the S&P 500
(^GSPC, USD). Rows without a valid positive close are dropped. Provenance is kept.
"""

from __future__ import annotations

import math
from datetime import date

import structlog

from app.agents.common.schemas import Provenance
from app.agents.risk.schemas import BenchmarkSeries, RiskBar
from app.core.markets import CURRENCY_BY_EXCHANGE, Exchange
from app.providers.base import Capability, ProviderError, SecurityRef
from app.providers.registry import ProviderRegistry

logger = structlog.get_logger(__name__)

BENCHMARKS: dict[Exchange, tuple[str, str]] = {
    Exchange.NSE: ("^NSEI", "NIFTY 50"),
    Exchange.BSE: ("^NSEI", "NIFTY 50"),
    Exchange.NYSE: ("^GSPC", "S&P 500"),
    Exchange.NASDAQ: ("^GSPC", "S&P 500"),
}


def _valid(v: object) -> float | None:
    try:
        f = float(v)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) and f > 0 else None


async def fetch_benchmark(
    registry: ProviderRegistry, exchange: Exchange, start: date, end: date
) -> tuple[BenchmarkSeries | None, str | None]:
    symbol, name = BENCHMARKS[exchange]
    ref = SecurityRef(symbol, exchange)
    try:
        result = await registry.run(
            Capability.PRICE_HISTORY,
            exchange,
            lambda p: p.get_price_history(ref, start, end, adjusted=False),
        )
    except ProviderError as exc:
        logger.info("benchmark_unavailable", symbol=symbol, error=str(exc)[:200])
        return None, f"{name} ({symbol}) could not be retrieved: {exc}"
    frame = result.data.frame
    bars: list[RiskBar] = []
    has_adj = "adj_close" in frame.columns
    for idx, row in frame.iterrows():
        close = _valid(row.get("close"))
        if close is None:
            continue
        adj = _valid(row.get("adj_close")) if has_adj else None
        day = idx.date() if hasattr(idx, "date") else idx
        bars.append(RiskBar(date=day, close=close, adj_close=adj))  # type: ignore[arg-type]
    if not bars:
        return None, f"{name} ({symbol}) returned no valid closes"
    currency = result.data.currency or CURRENCY_BY_EXCHANGE[exchange]
    prov = Provenance(
        source=result.provenance.source,
        source_url=result.provenance.source_url,
        retrieved_at=result.provenance.retrieved_at,
        as_of_date=bars[-1].date,
    )
    return BenchmarkSeries(
        symbol=symbol, name=name, currency=currency, bars=bars, provenance=prov
    ), None
