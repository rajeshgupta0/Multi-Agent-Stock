"""Provider-agnostic market data interface.

Every method returns `ProviderResult(data, provenance)`. Providers never invent values: a
missing value is `None`, and a request that yields nothing raises `ProviderNoDataError`.
"""

from __future__ import annotations

from abc import ABC
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Generic, Literal, TypeVar

import pandas as pd

from app.core.markets import CURRENCY_BY_EXCHANGE, Exchange


class Capability(StrEnum):
    SEARCH = "search"
    PRICE_HISTORY = "price_history"
    PROFILE = "profile"
    STATEMENTS = "statements"
    QUOTE = "quote"


StatementPeriod = Literal["annual", "quarterly"]
PriceBasis = Literal["adjusted", "raw"]


# ------------------------------------------------------------------ errors


class ProviderError(Exception):
    def __init__(self, provider: str, message: str) -> None:
        super().__init__(f"{provider}: {message}")
        self.provider = provider
        self.message = message


class ProviderUnavailableError(ProviderError):
    """Network failure, timeout, rate limit or 5xx after retries, or bad credentials."""


class ProviderNotSupportedError(ProviderError):
    """This provider cannot serve this capability/exchange."""


class ProviderNoDataError(ProviderError):
    """The provider answered, but has no data for this request."""


# ------------------------------------------------------------------ data


@dataclass(frozen=True)
class ProvenanceMeta:
    source: str
    retrieved_at: datetime  # UTC, timezone-aware; when WE fetched it, not the data's date
    provider_symbol: str | None = None
    source_url: str | None = None
    notes: tuple[str, ...] = ()


T = TypeVar("T")


@dataclass(frozen=True)
class ProviderResult(Generic[T]):  # Python 3.11: no PEP 695 syntax
    data: T
    provenance: ProvenanceMeta


@dataclass(frozen=True)
class SecurityRef:
    symbol: str
    exchange: Exchange

    @property
    def currency(self) -> str:
        return CURRENCY_BY_EXCHANGE[self.exchange]


@dataclass(frozen=True)
class SecurityMatch:
    symbol: str
    name: str
    exchange: Exchange
    currency: str
    provider_symbol: str
    sector: str | None = None
    industry: str | None = None
    isin: str | None = None


@dataclass(frozen=True)
class RawPriceFrame:
    """OHLCV indexed by trade date (no time zone). Columns: open, high, low, close, volume
    (and adj_close when the provider supplies it on a raw basis)."""

    frame: pd.DataFrame
    currency: str
    exchange: Exchange
    interval: str
    price_basis: PriceBasis


@dataclass(frozen=True)
class CompanyProfile:
    name: str | None = None
    sector: str | None = None
    industry: str | None = None
    country: str | None = None
    website: str | None = None
    description: str | None = None
    employees: int | None = None
    isin: str | None = None
    financial_currency: str | None = None
    market_cap: float | None = None  # in `currency` (the trading currency)
    shares_outstanding: float | None = None
    currency: str | None = None


@dataclass(frozen=True)
class Quote:
    price: float | None
    previous_close: float | None
    currency: str
    as_of: datetime | None  # exchange timestamp of the price, when the provider gives one


@dataclass(frozen=True)
class StatementFrame:
    """Rows are line items, columns are fiscal period end dates (as provided)."""

    frame: pd.DataFrame
    period: StatementPeriod
    currency: str | None
    line_item_names: tuple[str, ...] = field(default=())


# ------------------------------------------------------------------ interface


class MarketDataProvider(ABC):
    name: str
    capabilities: frozenset[Capability]
    exchanges: frozenset[Exchange]

    def supports(self, capability: Capability, exchange: Exchange | None = None) -> bool:
        return capability in self.capabilities and (exchange is None or exchange in self.exchanges)

    def _unsupported(self, what: str) -> ProviderNotSupportedError:
        return ProviderNotSupportedError(self.name, f"{what} is not supported")

    async def search(
        self, query: str, exchanges: frozenset[Exchange]
    ) -> ProviderResult[list[SecurityMatch]]:
        raise self._unsupported("search")

    async def get_price_history(
        self,
        security: SecurityRef,
        start: date,
        end: date,
        interval: str = "1d",
        *,
        adjusted: bool = True,
    ) -> ProviderResult[RawPriceFrame]:
        raise self._unsupported("price history")

    async def get_profile(self, security: SecurityRef) -> ProviderResult[CompanyProfile]:
        raise self._unsupported("profile")

    async def get_income_statement(
        self, security: SecurityRef, period: StatementPeriod = "annual"
    ) -> ProviderResult[StatementFrame]:
        raise self._unsupported("income statement")

    async def get_balance_sheet(
        self, security: SecurityRef, period: StatementPeriod = "annual"
    ) -> ProviderResult[StatementFrame]:
        raise self._unsupported("balance sheet")

    async def get_cash_flow(
        self, security: SecurityRef, period: StatementPeriod = "annual"
    ) -> ProviderResult[StatementFrame]:
        raise self._unsupported("cash flow")

    async def get_quote(self, security: SecurityRef) -> ProviderResult[Quote]:
        raise self._unsupported("quote")
