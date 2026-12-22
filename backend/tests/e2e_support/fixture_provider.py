"""TEST-ONLY market-data provider that serves the real, labelled verification fixtures
(tests/fixtures/verification: INFY on NSE, AAPL on Nasdaq) instead of calling the network.

Used by the end-to-end server (tests/e2e_server.py) so Playwright runs are deterministic and
offline. Provenance says exactly where the data came from (source + original retrieved_at).
"""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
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
    Quote,
    RawPriceFrame,
    SecurityMatch,
    SecurityRef,
    StatementFrame,
    StatementPeriod,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "verification"
NAME = "fixture:yfinance"


class FixtureProvider(MarketDataProvider):
    name = NAME
    capabilities = frozenset(
        {
            Capability.SEARCH,
            Capability.PRICE_HISTORY,
            Capability.PROFILE,
            Capability.STATEMENTS,
            Capability.QUOTE,
        }
    )
    exchanges = frozenset(Exchange)

    def __init__(self, root: Path = FIXTURES) -> None:
        self._data: dict[tuple[str, Exchange], dict[str, Any]] = {}
        for folder in sorted(root.iterdir()):
            meta_path = folder / "meta.json"
            if not meta_path.exists():
                continue
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            prices = pd.read_csv(folder / "prices.csv", index_col="trade_date", parse_dates=True)
            self._data[(meta["symbol"], Exchange(meta["exchange"]))] = {
                "meta": meta,
                "prices": prices,
                "profile": json.loads((folder / "profile.json").read_text(encoding="utf-8")),
                **{
                    n: json.loads((folder / f"{n}.json").read_text(encoding="utf-8"))
                    for n in ("income_annual", "income_quarterly", "balance_annual")
                },
            }

    def _get(self, security: SecurityRef) -> dict[str, Any]:
        found = self._data.get((security.symbol, security.exchange))
        if found is None:
            raise ProviderNoDataError(NAME, f"no fixture for {security.exchange}:{security.symbol}")
        return found

    def _prov(self, d: dict[str, Any], part: str) -> ProvenanceMeta:
        meta = d["meta"]
        return ProvenanceMeta(
            source=f"{meta['source']} (stored test fixture)",
            retrieved_at=datetime.fromisoformat(meta["retrieved_at"][part]),
            provider_symbol=meta["provider_symbol"],
            source_url=meta["source_url"],
            notes=("served from tests/fixtures/verification for end-to-end tests",),
        )

    async def search(
        self, query: str, exchanges: frozenset[Exchange]
    ) -> ProviderResult[list[SecurityMatch]]:
        q = query.strip().lower()
        matches = [
            SecurityMatch(
                symbol=sym,
                name=str(d["profile"].get("name") or sym),
                exchange=ex,
                currency=d["meta"]["currency"],
                provider_symbol=d["meta"]["provider_symbol"],
                sector=d["profile"].get("sector"),
                industry=d["profile"].get("industry"),
            )
            for (sym, ex), d in self._data.items()
            if ex in exchanges
            and (q in sym.lower() or q in str(d["profile"].get("name", "")).lower())
        ]
        if not matches:
            raise ProviderNoDataError(NAME, "no match")
        first = next(iter(self._data.values()))
        return ProviderResult(matches, self._prov(first, "prices"))

    async def get_price_history(
        self,
        security: SecurityRef,
        start: date,
        end: date,
        interval: str = "1d",
        *,
        adjusted: bool = True,
    ) -> ProviderResult[RawPriceFrame]:
        if security.symbol.endswith("=X"):
            return self._stored_rate(security, start, end, interval)
        d = self._get(security)
        if interval != "1d":
            raise self._unsupported(f"interval {interval}")
        frame = d["prices"]
        frame = frame[(frame.index >= pd.Timestamp(start)) & (frame.index < pd.Timestamp(end))]
        if adjusted:
            raise self._unsupported("adjusted history (fixtures are raw)")
        if frame.empty:
            raise ProviderNoDataError(NAME, "no bars in range")
        frame = frame.copy()
        frame.index.name = "trade_date"
        return ProviderResult(
            RawPriceFrame(frame, security.currency, security.exchange, interval, "raw"),
            self._prov(d, "prices"),
        )

    def _stored_rate(
        self, pair: SecurityRef, start: date, end: date, interval: str
    ) -> ProviderResult[RawPriceFrame]:
        for path in sorted(FIXTURES.glob("*/fx.json")):
            d = json.loads(path.read_text(encoding="utf-8"))
            day = date.fromisoformat(d["as_of"])
            if f"{d['from_currency']}{d['to_currency']}=X" == pair.symbol and start <= day < end:
                frame = pd.DataFrame({"close": [d["rate"]]}, index=pd.DatetimeIndex([day]))
                return ProviderResult(
                    RawPriceFrame(frame, d["to_currency"], pair.exchange, interval, "raw"),
                    ProvenanceMeta(
                        source="yfinance (stored test fixture)",
                        retrieved_at=datetime.fromisoformat(d["retrieved_at"]),
                        provider_symbol=pair.symbol,
                        source_url=d["source_url"],
                    ),
                )
        raise ProviderNoDataError(NAME, f"no stored rate for {pair.symbol}")

    async def get_profile(self, security: SecurityRef) -> ProviderResult[CompanyProfile]:
        d = self._get(security)
        fields = {k: v for k, v in d["profile"].items() if k in CompanyProfile.__dataclass_fields__}
        return ProviderResult(CompanyProfile(**fields), self._prov(d, "profile"))

    async def get_quote(self, security: SecurityRef) -> ProviderResult[Quote]:
        d = self._get(security)
        closes = d["prices"]["close"]
        return ProviderResult(
            Quote(float(closes.iloc[-1]), float(closes.iloc[-2]), security.currency, None),
            self._prov(d, "prices"),
        )

    def _statement(
        self, security: SecurityRef, name: str, period: StatementPeriod
    ) -> ProviderResult[StatementFrame]:
        d = self._get(security)
        doc = d.get(name)
        if doc is None:
            raise ProviderNoDataError(NAME, f"no {name}")
        frame = pd.DataFrame(**doc["frame"])
        return ProviderResult(
            StatementFrame(frame, period, doc.get("currency"), tuple(str(i) for i in frame.index)),
            self._prov(d, name),
        )

    async def get_income_statement(
        self, security: SecurityRef, period: StatementPeriod = "annual"
    ) -> ProviderResult[StatementFrame]:
        return self._statement(security, f"income_{period}", period)

    async def get_balance_sheet(
        self, security: SecurityRef, period: StatementPeriod = "annual"
    ) -> ProviderResult[StatementFrame]:
        if period != "annual":
            raise ProviderNoDataError(NAME, "no quarterly balance sheet fixture")
        return self._statement(security, "balance_annual", period)
