"""The contract every agent's input and output builds on (docs/agents.md).

Numbers in an agent output come only from `metrics` (computed in Python). `summary_text` and
findings explain those numbers; they never introduce new ones (see app.llm.guardrails).
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.markets import Exchange

DISCLAIMER = "For research and educational purposes only. Not investment advice."

MetricStatus = Literal["ok", "unavailable", "insufficient_data", "invalid_input"]
Direction = Literal["positive", "negative", "neutral", "mixed"]
Confidence = Literal["high", "medium", "low"]
AgentStatus = Literal["completed", "partial", "failed"]
AnalysisPeriod = Literal["1M", "3M", "6M", "1Y", "3Y", "5Y"]


class Provenance(BaseModel):
    source: str
    source_url: str | None = None
    retrieved_at: datetime  # when the data was fetched (UTC)
    as_of_date: date | None = None  # trading / reporting date the data describes


class MetricValue(BaseModel):
    name: str
    value: float | None
    unit: str  # e.g. "INR", "%", "ratio", "days", "shares"
    period: str | None = None  # e.g. "1Y", "FY2025", "50d"
    formula: str  # human-readable, matches docs/calculations.md
    inputs: dict[str, Any] = Field(default_factory=dict)
    status: MetricStatus = "ok"
    reason: str | None = None  # required whenever value is None


class Finding(BaseModel):
    id: str
    title: str
    detail: str
    direction: Direction
    evidence: list[str] = Field(default_factory=list)  # metric names or source URLs
    confidence: Confidence


class DataGap(BaseModel):
    field: str
    reason: str
    impact: str


class SecurityRef(BaseModel):
    symbol: str
    exchange: Exchange
    currency: str


class AgentInputBase(BaseModel):
    """Every agent input names the security and the analysis period."""

    model_config = ConfigDict(extra="forbid")

    security: SecurityRef
    analysis_period: AnalysisPeriod = "1Y"


class AgentOutputBase(BaseModel):
    """Every agent output extends this. Subclass fields must have defaults so a failed output
    can always be produced."""

    agent_name: str
    agent_version: str
    security: SecurityRef
    analysis_period: AnalysisPeriod
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    inputs_summary: dict[str, Any] = Field(default_factory=dict)
    metrics: list[MetricValue] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    summary_text: str = ""
    data_gaps: list[DataGap] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    provenance: list[Provenance] = Field(default_factory=list)
    status: AgentStatus = "completed"
    llm_used: bool = False
    duration_ms: int | None = None
    error: str | None = None
    disclaimer: str = DISCLAIMER

    def metric(self, name: str) -> MetricValue | None:
        return next((m for m in self.metrics if m.name == name), None)
