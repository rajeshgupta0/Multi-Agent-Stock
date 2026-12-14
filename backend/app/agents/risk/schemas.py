"""Risk agent input and output models (docs/agents.md, docs/calculations.md → "Risk metrics")."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.agents.common.schemas import AgentInputBase, AgentOutputBase, Provenance
from app.agents.fundamental.schemas import FundamentalOutput
from app.agents.news_sentiment.schemas import NewsSentimentOutput
from app.agents.technical.schemas import TechnicalOutput

Severity = Literal["low", "medium", "high"]
RiskCategory = Literal["market", "financial", "sector", "information", "event"]
AgentName = Literal["fundamental", "technical", "news_sentiment", "risk"]


class RiskBar(BaseModel):
    """A validated daily bar. Returns use adj_close when every bar has one, else close."""

    date: date
    close: float = Field(gt=0)
    adj_close: float | None = Field(default=None, gt=0)


class BenchmarkSeries(BaseModel):
    symbol: str  # provider symbol, e.g. ^NSEI
    name: str  # e.g. NIFTY 50
    currency: str
    bars: list[RiskBar]
    provenance: Provenance | None = None


class RiskConfig(BaseModel):
    """Thresholds, each documented in docs/calculations.md → "Risk metrics"."""

    model_config = ConfigDict(extra="forbid")

    var_confidence: float = Field(default=0.95, ge=0.8, le=0.995)
    min_returns_var: int = Field(default=30, ge=10, le=500)
    min_overlap_returns: int = Field(default=60, ge=20, le=500)
    debt_to_equity_high: float = Field(default=2.0, gt=0)
    interest_coverage_low: float = Field(default=1.5, gt=0)
    negative_fcf_years: int = Field(default=2, ge=1, le=10)
    stale_price_trading_days: int = Field(default=3, ge=1, le=30)
    statement_max_age_months: int = Field(default=15, ge=3, le=48)
    news_positive_threshold: float = Field(default=0.2, ge=0, le=1)
    news_negative_threshold: float = Field(default=-0.2, ge=-1, le=0)
    histogram_bins: int = Field(default=40, ge=10, le=100)
    volatility_high_pct: float = Field(default=40.0, gt=0)  # annualised, %
    drawdown_severe: float = Field(default=-0.30, lt=0, ge=-1)  # fraction
    beta_high: float = Field(default=1.3, gt=0)


class RiskInput(AgentInputBase):
    model_config = ConfigDict(extra="forbid")

    company_name: str
    sector: str | None = None
    industry: str | None = None
    currency: str
    bars: list[RiskBar] = Field(default_factory=list)
    price_quality_score: int | None = Field(default=None, ge=0, le=100)
    provenance: list[Provenance] = Field(default_factory=list)
    benchmark: BenchmarkSeries | None = None
    benchmark_unavailable_reason: str | None = None
    fundamental: FundamentalOutput | None = None
    technical: TechnicalOutput | None = None
    news: NewsSentimentOutput | None = None
    agent_errors: dict[str, str] = Field(default_factory=dict)  # agent → why it is missing
    as_of: date  # "today" for staleness checks
    config: RiskConfig = Field(default_factory=RiskConfig)


# ------------------------------------------------------------------ output


class Evidence(BaseModel):
    agent: AgentName
    statement: str
    metrics: dict[str, float | str | None] = Field(default_factory=dict)


class RiskFlag(BaseModel):
    id: str
    category: RiskCategory
    severity: Severity
    title: str
    detail: str
    evidence: list[str] = Field(default_factory=list)  # metric names, values, URLs
    general: bool = False  # True for sector considerations (not company-specific)


class CrossAgentConflict(BaseModel):
    rule_id: str
    title: str
    finding_a: Evidence
    finding_b: Evidence
    note: str = "Both findings are reported side by side; neither is treated as correct."


class Scenario(BaseModel):
    title: str
    description: str
    based_on: list[str] = Field(default_factory=list)  # risk flag / conflict ids
    method: Literal["llm", "template"] = "template"


class ConfidenceComponent(BaseModel):
    name: str
    points: float
    max_points: float
    detail: str


class DataConfidence(BaseModel):
    level: Literal["high", "medium", "low"]
    score: float  # 0..100
    components: list[ConfidenceComponent]


class DrawdownInfo(BaseModel):
    max_drawdown: float | None  # fraction, e.g. -0.25
    peak_date: date | None = None
    peak_close: float | None = None
    trough_date: date | None = None
    trough_close: float | None = None
    recovery_date: date | None = None
    recovered: bool = False
    peak_to_trough_days: int | None = None  # trading days
    peak_to_recovery_days: int | None = None  # trading days, when recovered
    reason: str | None = None


class DrawdownChart(BaseModel):
    dates: list[date]
    drawdown: list[float]  # fraction ≤ 0 (underwater curve)
    close: list[float]


class ReturnHistogram(BaseModel):
    bin_edges: list[float]  # daily simple returns, fraction
    counts: list[int]
    var: float | None  # loss threshold drawn as a vertical line (return = -var)
    cvar: float | None
    n_returns: int


class MethodologyEntry(BaseModel):
    metric: str
    formula: str
    notes: str | None = None


class RiskOutput(AgentOutputBase):
    drawdown: DrawdownInfo | None = None
    drawdown_chart: DrawdownChart | None = None
    return_histogram: ReturnHistogram | None = None
    risk_flags: list[RiskFlag] = Field(default_factory=list)
    cross_agent_conflicts: list[CrossAgentConflict] = Field(default_factory=list)
    scenarios: list[Scenario] = Field(default_factory=list)
    data_confidence: DataConfidence | None = None
    limitations: list[str] = Field(default_factory=list)
    sector_considerations: list[str] = Field(default_factory=list)
    agent_statuses: dict[str, str] = Field(default_factory=dict)
    benchmark: dict[str, str | None] = Field(default_factory=dict)
    methodology: list[MethodologyEntry] = Field(default_factory=list)
    config: RiskConfig | None = None
