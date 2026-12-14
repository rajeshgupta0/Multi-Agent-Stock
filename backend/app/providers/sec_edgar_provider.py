"""SEC EDGAR (US companies only). Official endpoints; SEC requires a descriptive User-Agent
(SEC_USER_AGENT, e.g. "StockSage research app admin@example.com"). Without it the provider
is disabled.

- Ticker / CIK / exchange list: https://www.sec.gov/files/company_tickers_exchange.json
- Company profile:             https://data.sec.gov/submissions/CIK##########.json
- XBRL company facts:          https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pandas as pd

from app.core.markets import Exchange
from app.providers.base import (
    Capability,
    CompanyProfile,
    MarketDataProvider,
    ProvenanceMeta,
    ProviderNoDataError,
    ProviderResult,
    SecurityMatch,
    SecurityRef,
    StatementFrame,
    StatementPeriod,
)
from app.providers.http import ProviderHttpClient
from app.providers.yfinance_provider import to_provider_symbol

NAME = "sec_edgar"
TICKERS_URL = "https://www.sec.gov/files/company_tickers_exchange.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
TICKERS_TTL_SECONDS = 24 * 60 * 60

SEC_EXCHANGE_MAP: dict[str, Exchange] = {"NYSE": Exchange.NYSE, "NASDAQ": Exchange.NASDAQ}

# us-gaap concepts pulled for each statement (raw facts; interpretation happens elsewhere).
STATEMENT_CONCEPTS: dict[str, tuple[str, ...]] = {
    "income": (
        "Revenues",
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "CostOfRevenue",
        "GrossProfit",
        "OperatingIncomeLoss",
        "NetIncomeLoss",
        "EarningsPerShareBasic",
        "EarningsPerShareDiluted",
    ),
    "balance": (
        "Assets",
        "AssetsCurrent",
        "Liabilities",
        "LiabilitiesCurrent",
        "StockholdersEquity",
        "CashAndCashEquivalentsAtCarryingValue",
        "LongTermDebtNoncurrent",
    ),
    "cash_flow": (
        "NetCashProvidedByUsedInOperatingActivities",
        "NetCashProvidedByUsedInInvestingActivities",
        "NetCashProvidedByUsedInFinancingActivities",
        "PaymentsToAcquirePropertyPlantAndEquipment",
    ),
}


def parse_ticker_table(payload: Any) -> list[tuple[int, str, str, Exchange]]:
    """company_tickers_exchange.json -> [(cik, name, ticker, exchange)] for NYSE/Nasdaq."""
    fields = payload.get("fields", []) if isinstance(payload, dict) else []
    idx = {f: i for i, f in enumerate(fields)}
    out: list[tuple[int, str, str, Exchange]] = []
    if not {"cik", "name", "ticker", "exchange"} <= idx.keys():
        return out
    for row in payload.get("data", []):
        exchange = SEC_EXCHANGE_MAP.get(str(row[idx["exchange"]] or "").upper())
        if exchange is None:
            continue
        out.append((int(row[idx["cik"]]), str(row[idx["name"]]), str(row[idx["ticker"]]), exchange))
    return out


class SecEdgarProvider(MarketDataProvider):
    name = NAME
    capabilities = frozenset({Capability.SEARCH, Capability.PROFILE, Capability.STATEMENTS})
    exchanges = frozenset({Exchange.NYSE, Exchange.NASDAQ})

    def __init__(self, http: ProviderHttpClient) -> None:
        self._http = http

    async def _tickers(self) -> list[tuple[int, str, str, Exchange]]:
        payload = await self._http.get_json(
            TICKERS_URL, cache_symbol="tickers", ttl_seconds=TICKERS_TTL_SECONDS
        )
        return parse_ticker_table(payload)

    async def _cik(self, security: SecurityRef) -> int:
        for cik, _name, ticker, exchange in await self._tickers():
            if ticker.upper() == security.symbol.upper() and exchange == security.exchange:
                return cik
        raise ProviderNoDataError(NAME, f"no CIK for {security.symbol} ({security.exchange})")

    def _meta(self, url: str, symbol: str | None = None) -> ProvenanceMeta:
        return ProvenanceMeta(
            source=NAME, source_url=url, retrieved_at=datetime.now(UTC), provider_symbol=symbol
        )

    async def search(
        self, query: str, exchanges: frozenset[Exchange]
    ) -> ProviderResult[list[SecurityMatch]]:
        q = query.strip().upper()
        matches: list[SecurityMatch] = []
        for _cik, name, ticker, exchange in await self._tickers():
            if exchange not in exchanges:
                continue
            if ticker.upper() == q or name.upper().startswith(q):
                matches.append(
                    SecurityMatch(
                        symbol=ticker.upper(),
                        name=name,
                        exchange=exchange,
                        currency="USD",
                        provider_symbol=to_provider_symbol(ticker, exchange),
                    )
                )
        matches.sort(key=lambda m: (m.symbol != q, len(m.symbol)))
        return ProviderResult(matches[:20], self._meta(TICKERS_URL))

    async def get_profile(self, security: SecurityRef) -> ProviderResult[CompanyProfile]:
        cik = await self._cik(security)
        url = SUBMISSIONS_URL.format(cik=cik)
        data = await self._http.get_json(url, cache_symbol=security.symbol)
        return ProviderResult(
            CompanyProfile(
                name=data.get("name"),
                industry=data.get("sicDescription"),
                country="US",
                website=data.get("website") or None,
                description=None,
            ),
            self._meta(url, security.symbol),
        )

    async def _statement(
        self, security: SecurityRef, kind: str, period: StatementPeriod
    ) -> ProviderResult[StatementFrame]:
        cik = await self._cik(security)
        url = FACTS_URL.format(cik=cik)
        data = await self._http.get_json(url, cache_symbol=security.symbol)
        gaap = (data.get("facts") or {}).get("us-gaap") or {}
        wanted_form = "10-K" if period == "annual" else "10-Q"
        rows: dict[str, dict[str, Any]] = {}
        for concept in STATEMENT_CONCEPTS[kind]:
            units = (gaap.get(concept) or {}).get("units") or {}
            facts = units.get("USD") or units.get("USD/shares") or []
            values: dict[str, Any] = {}
            for fact in facts:
                if fact.get("form") == wanted_form and fact.get("end"):
                    # Later filings restate earlier ones; keep the most recently filed value.
                    values[str(fact["end"])] = fact.get("val")
            if values:
                rows[concept] = values
        if not rows:
            raise ProviderNoDataError(NAME, f"no {kind} facts for {security.symbol}")
        frame = pd.DataFrame(rows).T.sort_index(axis=1, ascending=False)
        return ProviderResult(
            StatementFrame(
                frame=frame,
                period=period,
                currency="USD",
                line_item_names=tuple(frame.index),
            ),
            self._meta(url, security.symbol),
        )

    async def get_income_statement(
        self, security: SecurityRef, period: StatementPeriod = "annual"
    ) -> ProviderResult[StatementFrame]:
        return await self._statement(security, "income", period)

    async def get_balance_sheet(
        self, security: SecurityRef, period: StatementPeriod = "annual"
    ) -> ProviderResult[StatementFrame]:
        return await self._statement(security, "balance", period)

    async def get_cash_flow(
        self, security: SecurityRef, period: StatementPeriod = "annual"
    ) -> ProviderResult[StatementFrame]:
        return await self._statement(security, "cash_flow", period)
