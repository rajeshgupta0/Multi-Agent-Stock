from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, Field

from app.schemas.securities import SecuritySummary
from app.schemas.user_data import ResearchTaskOut


class Sparkline(BaseModel):
    dates: list[date]
    closes: list[float]


class WatchlistCard(BaseModel):
    item_id: uuid.UUID
    security: SecuritySummary
    currency: str
    last_close: float | None = None
    last_trade_date: date | None = None
    previous_close: float | None = None
    change_pct: float | None = None  # (last - previous) / previous * 100, stored bars only
    sparkline: Sparkline | None = None
    source: str | None = None
    retrieved_at: datetime | None = None
    is_stale: bool = False
    reason: str | None = None  # "no_stored_prices" | "insufficient_history"


class RecentReport(BaseModel):
    report_id: uuid.UUID
    task_id: uuid.UUID
    status: str
    generated_at: datetime
    security: SecuritySummary


class Freshness(BaseModel):
    oldest_retrieved_at: datetime | None
    newest_retrieved_at: datetime | None
    stale_count: int
    missing_count: int
    total: int


class WorkspaceSummary(BaseModel):
    generated_at: datetime
    watchlist: list[WatchlistCard]
    recent_research: list[ResearchTaskOut]
    recent_reports: list[RecentReport]
    freshness: Freshness


class CompareMetric(BaseModel):
    agent: str
    name: str
    value: float | None
    unit: str | None
    period: str | None = None
    reason: str | None = None


class CompareSeries(BaseModel):
    key: str
    security: SecuritySummary
    bars: int
    source: str | None
    retrieved_at: datetime | None
    served_from: str
    rebased: list[float] = Field(default_factory=list)
    period_change_pct: float | None = None  # last rebased value - 100
    task_id: uuid.UUID | None
    task_period: str | None
    task_completed_at: datetime | None
    metrics: list[CompareMetric]
    reason: str | None = None


class CompareResponse(BaseModel):
    currency: str
    period: str
    dates: list[date]
    series: list[CompareSeries]
    price_basis: str
    note: str | None = None
