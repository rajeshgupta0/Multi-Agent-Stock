from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.securities import SecuritySummary
from app.validation.ohlcv import ValidationReport


class Provenance(BaseModel):
    source: str | None
    source_url: str | None
    retrieved_at: datetime | None  # when we fetched it (UTC); never a trade/publication date


class Freshness(BaseModel):
    last_trade_date: date | None
    age_hours: float | None
    is_stale: bool
    stale_after: datetime | None  # next market close after retrieval


class PriceBarOut(BaseModel):
    date: date
    open: float | None
    high: float | None
    low: float | None
    close: float | None
    adj_close: float | None
    volume: int | None
    flags: list[str]


class PriceSummary(BaseModel):
    """Last close and change versus the previous valid close (computed in Python)."""

    last_close: float | None
    last_close_date: date | None
    previous_close: float | None
    previous_close_date: date | None
    change: float | None  # last_close - previous_close
    change_pct: float | None  # change / previous_close * 100
    reason: str | None = None  # why values are null, e.g. "insufficient_history"


class PriceResponse(BaseModel):
    security: SecuritySummary
    period: str
    interval: str
    start: date
    end: date
    currency: str
    price_basis: Literal["raw", "adjusted"]
    bars: list[PriceBarOut]
    summary: PriceSummary
    validation: ValidationReport
    provenance: Provenance
    freshness: Freshness
    served_from: Literal["cache", "provider", "stale_cache", "none"]
    notes: list[str] = Field(default_factory=list)


# ------------------------------------------------------------------ profile


class CompanyProfileOut(BaseModel):
    name: str | None
    description: str | None
    sector: str | None
    industry: str | None
    exchange: str
    country: str | None
    website: str | None
    employees: int | None
    market_cap: float | None
    shares_outstanding: float | None
    currency: str


class ProfileResponse(BaseModel):
    security: SecuritySummary
    available: bool
    reason: str | None = None
    profile: CompanyProfileOut | None = None
    unavailable_fields: list[str] = Field(default_factory=list)
    provenance: Provenance
    freshness: Freshness | None = None
    served_from: Literal["cache", "provider", "stale_cache", "none"]


# ------------------------------------------------------------------ financials


class DerivedItem(BaseModel):
    derived: Literal[True] = True
    formula: str


class StatementPeriodOut(BaseModel):
    fiscal_period_end: date
    items: dict[str, float | None]
    unavailable_items: list[str]
    derived_items: dict[str, DerivedItem]
    validation_flags: list[str]


class FinancialsResponse(BaseModel):
    security: SecuritySummary
    statement: Literal["income", "balance", "cashflow"]
    period: Literal["annual", "quarterly"]
    available: bool
    reason: str | None = None
    currency: str  # trading currency of the listing
    reported_currency: str | None  # currency the statement values are in
    unit: str = "absolute"
    scale: int = 1
    canonical_items: list[str]
    periods: list[StatementPeriodOut] = Field(default_factory=list)
    unavailable_items: list[str] = Field(default_factory=list)  # unavailable in every period
    validation_flags: list[str] = Field(default_factory=list)
    provenance: Provenance
    served_from: Literal["cache", "provider", "stale_cache", "none"]
    notes: list[str] = Field(default_factory=list)
    details: dict[str, Any] = Field(default_factory=dict)
