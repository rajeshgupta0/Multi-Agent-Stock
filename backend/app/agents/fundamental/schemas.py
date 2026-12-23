"""Fundamental agent input and output models."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.agents.common.schemas import (
    AgentInputBase,
    AgentOutputBase,
    Provenance,
    SecurityRef,
)

Direction = Literal["improving", "declining", "stable", "n/a"]
Position = Literal["above", "below", "in_line", "unavailable"]


class LatestPrice(BaseModel):
    value: float | None
    date: date | None
    currency: str


class ProfileData(BaseModel):
    name: str | None = None
    sector: str | None = None
    industry: str | None = None
    country: str | None = None
    market_cap: float | None = None
    shares_outstanding: float | None = None
    currency: str | None = None


class StatementPeriodData(BaseModel):
    fiscal_period_end: date
    items: dict[str, float | None]
    validation_flags: list[str] = Field(default_factory=list)


class StatementSet(BaseModel):
    """One statement type for one period type (as returned by Module 2), newest first."""

    available: bool = True
    reason: str | None = None
    reported_currency: str | None = None
    periods: list[StatementPeriodData] = Field(default_factory=list)
    provenance: Provenance | None = None  # where this statement set came from (Module 2)


class FxConversion(BaseModel):
    """A documented conversion from statement currency into the price currency."""

    from_currency: str
    to_currency: str
    rate: float = Field(gt=0)  # 1 unit of from_currency = rate units of to_currency
    source: str
    as_of: date


class CompanyFundamentals(BaseModel):
    model_config = ConfigDict(extra="forbid")

    security: SecurityRef
    latest_price: LatestPrice
    profile: ProfileData | None = None
    income_annual: StatementSet = Field(default_factory=StatementSet)
    income_quarterly: StatementSet = Field(default_factory=StatementSet)
    balance_annual: StatementSet = Field(default_factory=StatementSet)
    balance_quarterly: StatementSet = Field(default_factory=StatementSet)
    cashflow_annual: StatementSet = Field(default_factory=StatementSet)
    cashflow_quarterly: StatementSet = Field(default_factory=StatementSet)
    shares_outstanding: float | None = None
    provenance: list[Provenance] = Field(default_factory=list)


class FundamentalInput(AgentInputBase, CompanyFundamentals):
    model_config = ConfigDict(extra="forbid")

    peers: list[CompanyFundamentals] = Field(default_factory=list)
    peer_basis: str | None = None
    fx: FxConversion | None = None


# ------------------------------------------------------------------ output


class HistoryPoint(BaseModel):
    period_end: date
    value: float | None


class HistoryRow(BaseModel):
    metric: str
    unit: str
    higher_is_better: bool | None  # None: direction is reported as a plain change
    values: list[HistoryPoint]  # newest first
    change_pct: float | None  # latest vs previous, relative %
    direction: Direction


class PeerRow(BaseModel):
    symbol: str
    exchange: str
    name: str | None = None
    metrics: dict[str, float | None]
    provenance: Provenance | None = None  # the statements behind the ratios


class PeerComparison(BaseModel):
    basis: str | None = None  # how the peers were chosen
    peers: list[PeerRow] = Field(default_factory=list)
    peers_with_data: dict[str, int] = Field(default_factory=dict)
    company: dict[str, float | None] = Field(default_factory=dict)
    peer_median: dict[str, float | None] = Field(default_factory=dict)
    position: dict[str, Position] = Field(default_factory=dict)
    note: str | None = None


class CurrencyCheck(BaseModel):
    price_currency: str
    statement_currency: str | None
    consistent: bool
    fx_applied: FxConversion | None = None
    note: str | None = None


class FundamentalOutput(AgentOutputBase):
    history: list[HistoryRow] = Field(default_factory=list)
    peer_comparison: PeerComparison | None = None
    currency_check: CurrencyCheck | None = None
