"""Research task API schemas (orchestrated runs)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator

from app.core.markets import AGENT_NAMES, Exchange, Symbol
from app.schemas.user_data import AnalysisPeriod, ResearchStatus, ResearchTaskOut
from app.supervisor.state import AgentStatus


class ResearchCreate(BaseModel):
    """Module 7 names; the earlier `symbol`, `exchange` and `period` are still accepted.

    The ticker and market identify the company. `company_name` is informational: the stored
    listing's name is always the one used, so a wrong name can never relabel the data."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    company_name: str | None = Field(default=None, max_length=200)
    ticker: Symbol = Field(validation_alias=AliasChoices("ticker", "symbol"))
    market: Exchange = Field(validation_alias=AliasChoices("market", "exchange"))
    analysis_period: AnalysisPeriod | None = Field(
        default=None, validation_alias=AliasChoices("analysis_period", "period")
    )
    agents: list[Literal["fundamental", "technical", "news", "risk"]] | None = Field(
        default=None, min_length=1
    )

    @field_validator("agents")
    @classmethod
    def _unique(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return v
        return [a for a in AGENT_NAMES if a in set(v)]  # canonical order, no duplicates


class ResearchAccepted(BaseModel):
    task_id: uuid.UUID
    status: str
    existing: bool  # True when a running task for the same security + period was returned
    status_url: str
    events_url: str
    task_url: str


class AgentStatusOut(BaseModel):
    name: Literal["fundamental", "technical", "news", "risk"]
    status: AgentStatus
    retry_count: int
    max_attempts: int  # including the first one
    last_error_kind: str | None  # kept after a successful retry
    last_error_message: str | None  # sanitised: one line, no keys or tokens
    started_at: datetime | None
    finished_at: datetime | None
    duration_ms: int | None
    detail: str | None  # e.g. which fields a finished agent could not fill


class ReportStageOut(BaseModel):
    status: Literal[
        "pending", "running", "completed", "partial", "failed", "skipped", "unavailable"
    ]
    detail: str | None


class TaskStatusOut(BaseModel):
    """Live status of a task: the body of /status and of every `status` event."""

    task_id: uuid.UUID
    overall_status: ResearchStatus
    current_step: str | None  # workflow node; null when the task is finished
    agents: list[AgentStatusOut]
    warnings: list[str]
    report: ReportStageOut  # "completed" overall also needs a generated report
    error: str | None
    updated_at: datetime | None


class AgentRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    agent_name: str
    agent_version: str | None
    status: str
    duration_ms: int | None
    error: str | None


class ResearchTaskDetail(ResearchTaskOut):
    agent_outputs: dict[str, Any] = Field(default_factory=dict)
    supervisor_output: dict[str, Any] | None = None
    data_snapshot_ids: dict[str, Any] = Field(default_factory=dict)
    agent_runs: list[AgentRunOut] = Field(default_factory=list)


class EventsToken(BaseModel):
    token: str
    expires_in: int
