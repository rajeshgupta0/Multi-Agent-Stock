"""A configurable in-process provider for service/endpoint tests (no network).

Price frames come from the SYNTHETIC CSV fixtures in tests/fixtures/ohlcv/; statement frames
are small synthetic tables built in the tests. Nothing here is market data.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd

from app.core.markets import CURRENCY_BY_EXCHANGE, Exchange
from app.providers.base import (
    Capability,
    CompanyProfile,
    MarketDataProvider,
    ProvenanceMeta,
    ProviderNoDataError,
    ProviderResult,
    RawPriceFrame,
    SecurityRef,
    StatementFrame,
    StatementPeriod,
)

OHLCV_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "ohlcv"

Outcome = pd.DataFrame | Exception | None


def price_frame_from_fixture(name: str) -> pd.DataFrame:
    df = pd.read_csv(OHLCV_FIXTURES / name, comment="#")
    df["trade_date"] = pd.to_datetime(df.pop("date"), errors="coerce")
    return df.set_index("trade_date")


class FakeProvider(MarketDataProvider):
    capabilities = frozenset(Capability)
    exchanges = frozenset(Exchange)

    def __init__(
        self,
        name: str = "fixture",
        *,
        prices: Outcome = None,
        price_currency: str | None = None,
        profile: CompanyProfile | Exception | None = None,
        statements: dict[tuple[str, str], Outcome] | None = None,
        statement_currency: str | None = "INR",
        retrieved_at: datetime | None = None,
    ) -> None:
        self.name = name
        self.prices = prices
        self.price_currency = price_currency
        self.profile = profile
        self.statements = statements or {}
        self.statement_currency = statement_currency
        self.retrieved_at = retrieved_at
        self.calls: Counter[str] = Counter()

    def _meta(self, ref: SecurityRef) -> ProvenanceMeta:
        return ProvenanceMeta(
            source=self.name,
            source_url=f"https://fixture.test/{ref.symbol}",
            retrieved_at=self.retrieved_at or datetime.now(UTC),
            provider_symbol=ref.symbol,
        )

    async def get_price_history(
        self,
        security: SecurityRef,
        start: date,
        end: date,
        interval: str = "1d",
        *,
        adjusted: bool = True,
    ) -> ProviderResult[RawPriceFrame]:
        self.calls["prices"] += 1
        if isinstance(self.prices, Exception):
            raise self.prices
        if self.prices is None:
            raise ProviderNoDataError(self.name, "no price history")
        return ProviderResult(
            RawPriceFrame(
                frame=self.prices.copy(),
                currency=self.price_currency or CURRENCY_BY_EXCHANGE[security.exchange],
                exchange=security.exchange,
                interval=interval,
                price_basis="adjusted" if adjusted else "raw",
            ),
            self._meta(security),
        )

    async def get_profile(self, security: SecurityRef) -> ProviderResult[CompanyProfile]:
        self.calls["profile"] += 1
        if isinstance(self.profile, Exception):
            raise self.profile
        if self.profile is None:
            raise ProviderNoDataError(self.name, "no profile")
        return ProviderResult(self.profile, self._meta(security))

    async def _statement(
        self, security: SecurityRef, kind: str, period: StatementPeriod
    ) -> ProviderResult[StatementFrame]:
        self.calls[f"{kind}:{period}"] += 1
        outcome = self.statements.get((kind, period))
        if isinstance(outcome, Exception):
            raise outcome
        if outcome is None:
            raise ProviderNoDataError(self.name, f"no {kind}")
        return ProviderResult(
            StatementFrame(frame=outcome.copy(), period=period, currency=self.statement_currency),
            self._meta(security),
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
        return await self._statement(security, "cashflow", period)
