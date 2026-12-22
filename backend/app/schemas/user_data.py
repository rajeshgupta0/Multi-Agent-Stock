"""Schemas for watchlist, preferences and research history."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    computed_field,
    field_validator,
    model_validator,
)

from app.core.markets import Exchange, Symbol
from app.schemas.securities import SecuritySummary
from app.supervisor.progress import agent_statuses

NOTE_MAX_LENGTH = 1000

AnalysisPeriod = Literal["1M", "3M", "6M", "1Y", "3Y", "5Y"]
PriceInterval = Literal["1d", "1wk", "1mo"]
Theme = Literal["light", "dark", "system"]
ResearchStatus = Literal["queued", "running", "completed", "partial", "failed"]


def _clean_note(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


# ------------------------------------------------------------------ watchlist


class WatchlistAddRequest(BaseModel):
    """Identify the security either by `security_id` or by `symbol` + `exchange`."""

    model_config = ConfigDict(extra="forbid")

    security_id: uuid.UUID | None = None
    symbol: Symbol | None = None
    exchange: Exchange | None = None
    note: str | None = Field(default=None, max_length=NOTE_MAX_LENGTH)

    _note = field_validator("note")(_clean_note)

    @field_validator("symbol")
    @classmethod
    def _upper_symbol(cls, value: str | None) -> str | None:
        return value.strip().upper() if value else value

    @model_validator(mode="after")
    def _one_identifier(self) -> Self:
        by_id = self.security_id is not None
        by_symbol = self.symbol is not None or self.exchange is not None
        if by_id == by_symbol:
            raise ValueError("Provide either security_id, or symbol and exchange")
        if by_symbol and (self.symbol is None or self.exchange is None):
            raise ValueError("symbol and exchange must be provided together")
        return self


class WatchlistNoteUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(default=None, max_length=NOTE_MAX_LENGTH)

    _note = field_validator("note")(_clean_note)


class WatchlistItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    note: str | None
    added_at: datetime
    security: SecuritySummary


class WatchlistResponse(BaseModel):
    items: list[WatchlistItemOut]


# ------------------------------------------------------------------ preferences


class PreferencesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preferred_markets: list[Exchange] = Field(min_length=1, max_length=4)
    default_exchange: Exchange | None = None
    analysis_period: AnalysisPeriod = "1Y"
    price_interval: PriceInterval = "1d"
    theme: Theme | None = None

    @field_validator("preferred_markets")
    @classmethod
    def _dedupe(cls, value: list[Exchange]) -> list[Exchange]:
        # Keep a stable, canonical order.
        return [e for e in Exchange if e in set(value)]

    @model_validator(mode="after")
    def _default_in_preferred(self) -> Self:
        if (
            self.default_exchange is not None
            and self.default_exchange not in self.preferred_markets
        ):
            raise ValueError("default_exchange must be one of preferred_markets")
        return self


class PreferencesOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    preferred_markets: list[Exchange]
    default_exchange: Exchange | None
    analysis_period: AnalysisPeriod
    price_interval: PriceInterval
    theme: Theme | None
    updated_at: datetime
    onboarded_at: datetime | None = None  # set by the first save (onboarding modal or settings)


# ------------------------------------------------------------------ research


class CoverageSummary(BaseModel):
    succeeded: list[str]
    failed: list[str]
    ratio: float


def _coverage(sup: dict[str, Any]) -> dict[str, Any] | None:
    """From ConsolidatedResearch.agent_status, or the `coverage` block of tasks stored before
    Module 7. Agent names follow the stored outputs ("news_sentiment")."""
    if cov := sup.get("coverage"):
        return {k: cov.get(k) for k in ("succeeded", "failed", "ratio")}
    status = {
        ("news_sentiment" if a == "news" else a): s
        for a, s in (sup.get("agent_status") or {}).items()
        if s != "skipped"
    }
    if not status:
        return None
    names = [n for n in ("fundamental", "technical", "news_sentiment", "risk") if n in status]
    ok = [n for n in names if status[n] == "completed"]
    return {
        "succeeded": ok,
        "failed": [n for n in names if n not in ok],
        "ratio": round(len(ok) / len(names), 4),
    }


class ReportRef(BaseModel):
    """The newest report version of a task."""

    model_config = ConfigDict(from_attributes=True)

    report_id: uuid.UUID
    version: int
    status: Literal["generated", "partial", "failed"]
    generated_at: datetime
    error: str | None


class ResearchTaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    task_id: uuid.UUID
    status: ResearchStatus
    analysis_period: AnalysisPeriod
    requested_agents: list[str]
    started_at: datetime | None
    completed_at: datetime | None
    error: str | None
    created_at: datetime
    security: SecuritySummary
    rerun_of: uuid.UUID | None = None
    llm_tokens_used: int = 0
    progress: dict[str, Any] = Field(default_factory=dict)
    coverage: CoverageSummary | None = None
    report: ReportRef | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def agent_status(self) -> dict[str, str]:
        """Status per agent (short names), for the history badges."""
        return agent_statuses(self.progress, self.requested_agents)

    @model_validator(mode="before")
    @classmethod
    def _coverage_from_supervisor(cls, data: Any) -> Any:
        """Derive the coverage summary from the stored supervisor output (ORM or dict)."""
        sup = (
            data.get("supervisor_output")
            if isinstance(data, dict)
            else getattr(data, "supervisor_output", None)
        )
        summary = _coverage(sup) if isinstance(sup, dict) else None
        if not summary:
            return data
        if isinstance(data, dict):
            return {**data, "coverage": summary}
        values = {
            name: getattr(data, name)
            for name in cls.model_fields
            if name not in ("coverage", "report") and hasattr(data, name)
        }
        return {**values, "coverage": summary}


class ResearchPage(BaseModel):
    items: list[ResearchTaskOut]
    page: int
    size: int
    total: int
