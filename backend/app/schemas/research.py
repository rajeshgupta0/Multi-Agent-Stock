"""Research task API schemas (orchestrated runs)."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.markets import AGENT_NAMES, Exchange, Symbol
from app.schemas.user_data import AnalysisPeriod, ResearchTaskOut


class ResearchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exchange: Exchange
    symbol: Symbol
    period: AnalysisPeriod | None = None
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
    events_url: str
    task_url: str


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
