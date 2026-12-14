"""Financial Modeling Prep (optional; enabled when FMP_API_KEY is set).

Used for search and financial statements. Endpoints: https://financialmodelingprep.com/stable/
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pandas as pd

from app.core.markets import CURRENCY_BY_EXCHANGE, Exchange
from app.providers.base import (
    Capability,
    MarketDataProvider,
    ProvenanceMeta,
    ProviderNoDataError,
    ProviderResult,
    SecurityMatch,
    SecurityRef,
    StatementFrame,
    StatementPeriod,
)
from app.providers.http import ProviderHttpClient, public_url
from app.providers.yfinance_provider import from_provider_symbol, to_provider_symbol

NAME = "fmp"
BASE_URL = "https://financialmodelingprep.com/stable"

FMP_EXCHANGE_MAP: dict[str, Exchange] = {
    "NSE": Exchange.NSE,
    "BSE": Exchange.BSE,
    "NYSE": Exchange.NYSE,
    "NASDAQ": Exchange.NASDAQ,
}

# Columns that describe the filing rather than a line item.
_META_COLUMNS = frozenset(
    {
        "date",
        "symbol",
        "reportedCurrency",
        "cik",
        "filingDate",
        "acceptedDate",
        "fiscalYear",
        "period",
        "link",
        "finalLink",
    }
)


def match_from_fmp(row: dict[str, Any]) -> SecurityMatch | None:
    exchange = FMP_EXCHANGE_MAP.get(str(row.get("exchange", "")).upper())
    symbol = str(row.get("symbol") or "").upper()
    name = row.get("name")
    if exchange is None or not symbol or not name:
        return None
    return SecurityMatch(
        symbol=from_provider_symbol(symbol),
        name=str(name),
        exchange=exchange,
        currency=CURRENCY_BY_EXCHANGE[exchange],
        provider_symbol=to_provider_symbol(from_provider_symbol(symbol), exchange),
    )


class FMPProvider(MarketDataProvider):
    name = NAME
    capabilities = frozenset({Capability.SEARCH, Capability.STATEMENTS})
    exchanges = frozenset(Exchange)

    def __init__(self, api_key: str, http: ProviderHttpClient) -> None:
        self._key = api_key
        self._http = http

    async def _get(self, path: str, params: dict[str, Any], symbol: str) -> tuple[Any, str]:
        url = f"{BASE_URL}/{path}"
        full = {**params, "apikey": self._key}
        payload = await self._http.get_json(url, params=full, cache_symbol=symbol)
        return payload, public_url(url, params)

    async def search(
        self, query: str, exchanges: frozenset[Exchange]
    ) -> ProviderResult[list[SecurityMatch]]:
        seen: set[tuple[str, Exchange]] = set()
        matches: list[SecurityMatch] = []
        url = ""
        for path in ("search-symbol", "search-name"):
            payload, url = await self._get(path, {"query": query, "limit": 50}, "search")
            for row in payload if isinstance(payload, list) else []:
                m = match_from_fmp(row)
                if m and m.exchange in exchanges and (m.symbol, m.exchange) not in seen:
                    seen.add((m.symbol, m.exchange))
                    matches.append(m)
        return ProviderResult(
            matches,
            ProvenanceMeta(source=NAME, source_url=url, retrieved_at=datetime.now(UTC)),
        )

    async def _statement(
        self, security: SecurityRef, path: str, period: StatementPeriod
    ) -> ProviderResult[StatementFrame]:
        symbol = to_provider_symbol(security.symbol, security.exchange)
        params = {"symbol": symbol, "period": "annual" if period == "annual" else "quarter"}
        payload, url = await self._get(path, params, symbol)
        rows = payload if isinstance(payload, list) else []
        if not rows:
            raise ProviderNoDataError(NAME, f"no {path} for {symbol}")
        columns: dict[str, dict[str, Any]] = {}
        for row in rows:
            columns[str(row.get("date"))] = {k: v for k, v in row.items() if k not in _META_COLUMNS}
        frame = pd.DataFrame(columns)
        currency = rows[0].get("reportedCurrency")
        return ProviderResult(
            StatementFrame(
                frame=frame,
                period=period,
                currency=str(currency) if currency else None,
                line_item_names=tuple(str(i) for i in frame.index),
            ),
            ProvenanceMeta(
                source=NAME,
                source_url=url,
                retrieved_at=datetime.now(UTC),
                provider_symbol=symbol,
            ),
        )

    async def get_income_statement(
        self, security: SecurityRef, period: StatementPeriod = "annual"
    ) -> ProviderResult[StatementFrame]:
        return await self._statement(security, "income-statement", period)

    async def get_balance_sheet(
        self, security: SecurityRef, period: StatementPeriod = "annual"
    ) -> ProviderResult[StatementFrame]:
        return await self._statement(security, "balance-sheet-statement", period)

    async def get_cash_flow(
        self, security: SecurityRef, period: StatementPeriod = "annual"
    ) -> ProviderResult[StatementFrame]:
        return await self._statement(security, "cash-flow-statement", period)
