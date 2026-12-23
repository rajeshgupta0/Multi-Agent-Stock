"""Yahoo Finance via yfinance (default provider, no API key).

yfinance is blocking, so every call runs in a small thread pool. Results are cached as JSON.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from io import StringIO
from typing import Any, TypeVar

import pandas as pd
import structlog

from app.core.cache import Cache, cache_key
from app.core.markets import CURRENCY_BY_EXCHANGE, Exchange
from app.providers.base import (
    Capability,
    CompanyProfile,
    MarketDataProvider,
    PriceBasis,
    ProvenanceMeta,
    ProviderNoDataError,
    ProviderResult,
    ProviderUnavailableError,
    Quote,
    RawPriceFrame,
    SecurityMatch,
    SecurityRef,
    StatementFrame,
    StatementPeriod,
)

logger = structlog.get_logger(__name__)

NAME = "yfinance"
YF_TIMEOUT_SECONDS = 10
_SUFFIX = {Exchange.NSE: ".NS", Exchange.BSE: ".BO"}

# Yahoo exchange codes -> our exchanges. Anything else is ignored.
YAHOO_EXCHANGE_MAP: dict[str, Exchange] = {
    "NSI": Exchange.NSE,
    "BSE": Exchange.BSE,
    "NYQ": Exchange.NYSE,
    "NMS": Exchange.NASDAQ,
    "NGM": Exchange.NASDAQ,
    "NCM": Exchange.NASDAQ,
}

R = TypeVar("R")

_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="yfinance")


def to_provider_symbol(symbol: str, exchange: Exchange) -> str:
    """INFY/NSE -> INFY.NS, INFY/BSE -> INFY.BO, AAPL/NASDAQ -> AAPL. US class shares use '-'."""
    symbol = symbol.strip().upper()
    # Market indices (^NSEI) and currency pairs (USDINR=X) have no exchange suffix.
    if symbol.startswith("^") or symbol.endswith("=X"):
        return symbol
    if exchange in _SUFFIX:
        return f"{symbol}{_SUFFIX[exchange]}"
    return symbol.replace(".", "-")  # BRK.B -> BRK-B on Yahoo


def from_provider_symbol(provider_symbol: str) -> str:
    """INFY.NS -> INFY, INFY.BO -> INFY, BRK-B -> BRK.B is NOT reversed (ambiguous)."""
    upper = provider_symbol.strip().upper()
    for suffix in (".NS", ".BO"):
        if upper.endswith(suffix):
            return upper[: -len(suffix)]
    return upper


def match_from_yahoo_quote(quote: dict[str, Any]) -> SecurityMatch | None:
    """Map one entry of Yahoo's search `quotes` to a SecurityMatch (None if not usable)."""
    exchange = YAHOO_EXCHANGE_MAP.get(str(quote.get("exchange", "")))
    if exchange is None or quote.get("quoteType") != "EQUITY":
        return None
    provider_symbol = str(quote.get("symbol") or "").upper()
    name = quote.get("longname") or quote.get("shortname")
    if not provider_symbol or not name:
        return None
    sector = quote.get("sector") or quote.get("sectorDisp")
    industry = quote.get("industry") or quote.get("industryDisp")
    return SecurityMatch(
        symbol=from_provider_symbol(provider_symbol),
        name=str(name),
        exchange=exchange,
        currency=CURRENCY_BY_EXCHANGE[exchange],
        provider_symbol=provider_symbol,
        sector=str(sector) if sector else None,
        industry=str(industry) if industry else None,
    )


def _now() -> datetime:
    return datetime.now(UTC)


def _frame_to_json(frame: pd.DataFrame) -> str:
    return frame.to_json(orient="split", date_format="iso")


def _frame_from_json(payload: str) -> pd.DataFrame:
    return pd.read_json(StringIO(payload), orient="split")


class YFinanceProvider(MarketDataProvider):
    name = NAME
    capabilities = frozenset(Capability)
    exchanges = frozenset(Exchange)

    def __init__(self, cache: Cache, ttl_seconds: int) -> None:
        self._cache = cache
        self._ttl = ttl_seconds

    async def _run(self, fn: Callable[[], R], what: str) -> R:
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(_executor, fn)
        except ProviderNoDataError:
            raise
        except Exception as exc:  # yfinance raises many types; all mean "unavailable"
            logger.warning("yfinance_call_failed", what=what, exc_type=type(exc).__name__)
            raise ProviderUnavailableError(NAME, f"{what} failed: {type(exc).__name__}") from exc

    def _provenance(
        self, provider_symbol: str | None, notes: tuple[str, ...] = (), url: str | None = None
    ) -> ProvenanceMeta:
        return ProvenanceMeta(
            source=NAME,
            source_url=url
            or (f"https://finance.yahoo.com/quote/{provider_symbol}" if provider_symbol else None),
            retrieved_at=_now(),
            provider_symbol=provider_symbol,
            notes=notes,
        )

    # ---------------------------------------------------------------- search

    async def search(
        self, query: str, exchanges: frozenset[Exchange]
    ) -> ProviderResult[list[SecurityMatch]]:
        key = cache_key(NAME, "search", {"q": query.lower()})
        cached = await self._cache.get(key)
        if cached is not None:
            quotes: list[dict[str, Any]] = json.loads(cached)
        else:

            def call() -> list[dict[str, Any]]:
                import yfinance as yf

                result = yf.Search(
                    query,
                    max_results=20,
                    news_count=0,
                    lists_count=0,
                    include_cb=False,
                    recommended=0,
                    timeout=YF_TIMEOUT_SECONDS,
                    raise_errors=True,
                )
                return list(result.quotes or [])

            quotes = await self._run(call, "search")
            await self._cache.set(key, json.dumps(quotes, default=str), self._ttl)

        matches = [
            m for q in quotes if (m := match_from_yahoo_quote(q)) and m.exchange in exchanges
        ]
        return ProviderResult(
            matches,
            self._provenance(None, url="https://finance.yahoo.com/lookup?" + f"s={query}"),
        )

    # ---------------------------------------------------------------- prices

    async def get_price_history(
        self,
        security: SecurityRef,
        start: date,
        end: date,
        interval: str = "1d",
        *,
        adjusted: bool = True,
    ) -> ProviderResult[RawPriceFrame]:
        ps = to_provider_symbol(security.symbol, security.exchange)
        params = {
            "start": start.isoformat(),
            "end": end.isoformat(),
            "i": interval,
            "adj": adjusted,
        }
        key = cache_key(NAME, ps, {"history": params})
        cached = await self._cache.get(key)
        if cached is not None:
            frame = _frame_from_json(cached)
        else:

            def call() -> pd.DataFrame:
                import yfinance as yf

                history: pd.DataFrame = yf.Ticker(ps).history(
                    start=start,
                    end=end,
                    interval=interval,
                    auto_adjust=adjusted,  # explicit: recorded as price_basis below
                    actions=False,
                    timeout=YF_TIMEOUT_SECONDS,
                    raise_errors=True,
                )
                return history

            frame = await self._run(call, "price history")
            if frame.empty:
                raise ProviderNoDataError(NAME, f"no price history for {ps}")
            frame = frame.rename(columns=lambda c: str(c).lower().replace(" ", "_"))
            # Trade dates as plain dates (exchange-local), independent of retrieved_at.
            frame.index = pd.to_datetime(frame.index).tz_localize(None).normalize()
            frame.index.name = "trade_date"
            await self._cache.set(key, _frame_to_json(frame), self._ttl)

        basis: PriceBasis = "adjusted" if adjusted else "raw"
        return ProviderResult(
            RawPriceFrame(
                frame=frame,
                currency=ps[3:6] if ps.endswith("=X") else security.currency,
                exchange=security.exchange,
                interval=interval,
                price_basis=basis,
            ),
            self._provenance(ps, notes=(f"price_basis={basis}",)),
        )

    # ---------------------------------------------------------------- info

    async def _info(self, ps: str) -> dict[str, Any]:
        key = cache_key(NAME, ps, {"info": True})
        cached = await self._cache.get(key)
        if cached is not None:
            info: dict[str, Any] = json.loads(cached)
            return info

        def call() -> dict[str, Any]:
            import yfinance as yf

            return dict(yf.Ticker(ps).get_info() or {})

        info = await self._run(call, "info")
        if not info or info.get("quoteType") is None:
            raise ProviderNoDataError(NAME, f"no info for {ps}")
        await self._cache.set(key, json.dumps(info, default=str), self._ttl)
        return info

    async def get_profile(self, security: SecurityRef) -> ProviderResult[CompanyProfile]:
        ps = to_provider_symbol(security.symbol, security.exchange)
        info = await self._info(ps)
        employees = info.get("fullTimeEmployees")
        market_cap = info.get("marketCap")
        shares = info.get("sharesOutstanding")
        return ProviderResult(
            CompanyProfile(
                name=info.get("longName") or info.get("shortName"),
                sector=info.get("sector"),
                industry=info.get("industry"),
                country=info.get("country"),
                website=info.get("website"),
                description=info.get("longBusinessSummary"),
                employees=int(employees) if isinstance(employees, int | float) else None,
                isin=None,
                financial_currency=info.get("financialCurrency"),
                market_cap=float(market_cap) if isinstance(market_cap, int | float) else None,
                shares_outstanding=float(shares) if isinstance(shares, int | float) else None,
                currency=str(info["currency"]).upper() if info.get("currency") else None,
            ),
            self._provenance(ps),
        )

    async def get_quote(self, security: SecurityRef) -> ProviderResult[Quote]:
        ps = to_provider_symbol(security.symbol, security.exchange)
        info = await self._info(ps)
        price = info.get("regularMarketPrice") or info.get("currentPrice")
        prev = info.get("regularMarketPreviousClose") or info.get("previousClose")
        ts = info.get("regularMarketTime")
        currency = str(info.get("currency") or security.currency).upper()
        notes: tuple[str, ...] = ()
        if currency != security.currency:
            notes = (f"provider currency {currency} differs from exchange currency",)
        return ProviderResult(
            Quote(
                price=float(price) if isinstance(price, int | float) else None,
                previous_close=float(prev) if isinstance(prev, int | float) else None,
                currency=currency,
                as_of=datetime.fromtimestamp(ts, UTC) if isinstance(ts, int | float) else None,
            ),
            self._provenance(ps, notes=notes),
        )

    # ---------------------------------------------------------------- statements

    async def _statement(
        self, security: SecurityRef, attr: str, period: StatementPeriod
    ) -> ProviderResult[StatementFrame]:
        ps = to_provider_symbol(security.symbol, security.exchange)
        full_attr = attr if period == "annual" else f"quarterly_{attr}"
        key = cache_key(NAME, ps, {"statement": full_attr})
        cached = await self._cache.get(key)
        if cached is not None:
            frame = _frame_from_json(cached)
        else:

            def call() -> pd.DataFrame:
                import yfinance as yf

                result = getattr(yf.Ticker(ps), full_attr)
                return result if isinstance(result, pd.DataFrame) else pd.DataFrame()

            frame = await self._run(call, full_attr)
            if frame.empty:
                raise ProviderNoDataError(NAME, f"no {full_attr} for {ps}")
            frame.columns = [pd.Timestamp(c).date().isoformat() for c in frame.columns]
            await self._cache.set(key, _frame_to_json(frame), self._ttl)

        try:
            currency = (await self._info(ps)).get("financialCurrency")
        except (ProviderNoDataError, ProviderUnavailableError):
            currency = None
        return ProviderResult(
            StatementFrame(
                frame=frame,
                period=period,
                currency=str(currency) if currency else None,
                line_item_names=tuple(str(i) for i in frame.index),
            ),
            self._provenance(ps, notes=() if currency else ("statement currency unknown",)),
        )

    async def get_income_statement(
        self, security: SecurityRef, period: StatementPeriod = "annual"
    ) -> ProviderResult[StatementFrame]:
        return await self._statement(security, "income_stmt", period)

    async def get_balance_sheet(
        self, security: SecurityRef, period: StatementPeriod = "annual"
    ) -> ProviderResult[StatementFrame]:
        return await self._statement(security, "balance_sheet", period)

    async def get_cash_flow(
        self, security: SecurityRef, period: StatementPeriod = "annual"
    ) -> ProviderResult[StatementFrame]:
        return await self._statement(security, "cashflow", period)
