"""Supervisor input/output models.

The Supervisor never computes new numbers. It merges the agents' findings (deduplicated,
grouped by theme, with every evidence link kept), carries every conflict, and records which
agents succeeded. The executive summary may only restate values present in those findings.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.agents.common.schemas import (
    AgentInputBase,
    AgentOutputBase,
    Confidence,
    Direction,
)
from app.agents.fundamental.schemas import FundamentalOutput
from app.agents.news_sentiment.schemas import Conflict as NewsConflict
from app.agents.news_sentiment.schemas import NewsSentimentOutput
from app.agents.risk.schemas import CrossAgentConflict, RiskOutput
from app.agents.technical.schemas import TechnicalOutput

Theme = Literal["financial_health", "price_trend_momentum", "news_events", "risk"]
THEMES: tuple[Theme, ...] = ("financial_health", "price_trend_momentum", "news_events", "risk")
THEME_LABEL: dict[Theme, str] = {
    "financial_health": "Financial Health",
    "price_trend_momentum": "Price Trend & Momentum",
    "news_events": "News & Events",
    "risk": "Risk",
}
SourceAgent = Literal["fundamental", "technical", "news_sentiment", "risk"]
SOURCE_AGENTS: tuple[SourceAgent, ...] = ("fundamental", "technical", "news_sentiment", "risk")
AGENT_THEME: dict[SourceAgent, Theme] = {
    "fundamental": "financial_health",
    "technical": "price_trend_momentum",
    "news_sentiment": "news_events",
    "risk": "risk",
}
AgentRunStatus = Literal["completed", "partial", "failed", "timeout", "skipped", "missing"]


class SupervisorInput(AgentInputBase):
    company_name: str
    requested_agents: list[SourceAgent] = Field(default_factory=lambda: list(SOURCE_AGENTS))
    fundamental: FundamentalOutput | None = None
    technical: TechnicalOutput | None = None
    news: NewsSentimentOutput | None = None
    risk: RiskOutput | None = None
    # Agent name -> error/timeout message for agents that did not produce an output.
    agent_errors: dict[str, str] = Field(default_factory=dict)


class EvidenceLink(BaseModel):
    """One piece of evidence: a metric of an agent (with its stored value) or a source URL."""

    agent: SourceAgent
    ref: str  # metric name or URL, exactly as the agent reported it
    kind: Literal["metric", "url", "text"]
    value: float | None = None  # the stored MetricValue.value, for metric refs
    unit: str | None = None


class ThemedFinding(BaseModel):
    id: str  # "<agent>:<finding id>" of the first occurrence
    theme: Theme
    title: str
    detail: str
    direction: Direction
    confidence: Confidence
    agents: list[SourceAgent]
    merged_ids: list[str] = Field(default_factory=list)  # every source finding folded in
    evidence: list[EvidenceLink] = Field(default_factory=list)


class ThemeGroup(BaseModel):
    theme: Theme
    label: str
    findings: list[ThemedFinding] = Field(default_factory=list)
    available: bool = True
    reason: str | None = None  # why a theme is empty / not covered


class AgentCoverage(BaseModel):
    agent: SourceAgent
    requested: bool
    status: AgentRunStatus
    error: str | None = None
    duration_ms: int | None = None


class Coverage(BaseModel):
    agents: list[AgentCoverage]
    succeeded: list[SourceAgent]
    failed: list[SourceAgent]
    ratio: float  # succeeded / requested, 0..1


class SupervisorOutput(AgentOutputBase):
    company_name: str = ""
    executive_summary: str = ""
    summary_method: Literal["llm", "template"] = "template"
    themes: list[ThemeGroup] = Field(default_factory=list)
    cross_agent_conflicts: list[CrossAgentConflict] = Field(default_factory=list)
    news_conflicts: list[NewsConflict] = Field(default_factory=list)
    coverage: Coverage | None = None
