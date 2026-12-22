"""Risk agent input and output models (docs/agents.md, docs/calculations.md → "Risk metrics")."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.agents.common.schemas import AgentInputBase, AgentOutputBase, Provenance
from app.agents.fundamental.schemas import CompanyFundamentals, FundamentalOutput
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
    # --- Module 6: volatility label (A)
    hv_high_ratio: float = Field(default=1.25, gt=1)  # "relatively high" above this x reference
    hv_low_ratio: float = Field(default=0.75, gt=0, lt=1)  # "relatively low" below this x ref
    hv_reference_window: int = Field(default=20, ge=5, le=126)  # rolling HV for own history
    hv_reference_days: int = Field(default=252, ge=60, le=756)  # own history: last ~1 year
    # --- Module 6: downside risk level from MDD (B), percent
    mdd_high_pct: float = Field(default=-30.0, lt=0)  # worse than this: high
    mdd_moderate_pct: float = Field(default=-15.0, lt=0)  # worse than this: moderate
    # --- Module 6: data checks (F)
    price_gap_trading_days: int = Field(default=5, ge=1, le=60)
    min_price_quality: int = Field(default=80, ge=0, le=100)
    news_recent_days: int = Field(default=30, ge=1, le=365)
    # --- Module 6: overall risk level (I), total points
    overall_high_points: int = Field(default=6, ge=1)
    overall_moderate_points: int = Field(default=3, ge=1)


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
    # Module 2 statements (annual periods, newest first) used for the financial-risk rules.
    statements: CompanyFundamentals | None = None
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


SCENARIO_LABEL = "Hypothetical scenario, not a forecast."


class ScenarioDriver(BaseModel):
    text: str  # e.g. "revenue keeps growing"
    source_id: str  # id of the finding / risk item / conflict it comes from
    evidence: str  # what in the data supports it


class Scenario(BaseModel):
    title: str
    description: str
    based_on: list[str] = Field(default_factory=list)  # risk flag / conflict ids
    method: Literal["llm", "template"] = "template"
    kind: Literal["positive", "negative", "uncertain"] | None = None
    drivers: list[ScenarioDriver] = Field(default_factory=list)
    label: str = SCENARIO_LABEL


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


# ------------------------------------------------------------------ Module 6 sections

VolatilityLabel = Literal["relatively high", "moderate", "relatively low"]
RiskItemStatus = Literal["identified", "not_identified", "cannot_confirm"]


class HistoricalVolatility(BaseModel):
    """A. Main figure: annualised HV of daily LOG returns. Simple-return figures are shown
    alongside (the return distribution, VaR and beta use simple returns)."""

    available: bool
    reason: str | None = None
    period_start: date | None = None
    period_end: date | None = None
    n_returns: int = 0
    daily_std: float | None = None  # log returns, ddof=1, fraction
    annualised_hv: float | None = None  # daily_std x sqrt(252) x 100, %
    daily_std_simple: float | None = None  # simple returns, ddof=1, fraction
    annualised_hv_simple: float | None = None  # %
    rolling_20d: float | None = None  # latest 20-day rolling HV, %
    rolling_60d: float | None = None  # latest 60-day rolling HV, %
    rolling_dates: list[date] = Field(default_factory=list)
    rolling_20d_series: list[float | None] = Field(default_factory=list)
    rolling_60d_series: list[float | None] = Field(default_factory=list)
    benchmark_symbol: str | None = None
    benchmark_name: str | None = None
    benchmark_hv: float | None = None  # same dates, same method, %
    benchmark_reason: str | None = None
    own_median_hv: float | None = None  # median of rolling HV over the last ~1 year, %
    own_median_reason: str | None = None
    label: VolatilityLabel | None = None
    label_basis: Literal["benchmark", "own_history"] | None = None
    label_reason: str  # how the label was decided, with the ratio used
    return_basis: str = "log returns for annualised_hv; simple returns for *_simple"


class MaximumDrawdown(BaseModel):
    """B. MDD % = ((Trough - Previous Peak) / Previous Peak) x 100 on the running peak."""

    available: bool
    reason: str | None = None
    max_drawdown_pct: float | None = None
    peak_date: date | None = None
    peak_price: float | None = None
    trough_date: date | None = None
    trough_price: float | None = None
    recovery_date: date | None = None
    recovery_status: (
        Literal["recovered", "not recovered within the period", "no drawdown"] | None
    ) = None
    drawdown_duration_days: int | None = None  # calendar days, peak -> recovery (or period end)
    peak_to_trough_trading_days: int | None = None
    current_drawdown_pct: float | None = None  # period peak -> latest close, %
    underwater_dates: list[date] = Field(default_factory=list)
    underwater_pct: list[float] = Field(default_factory=list)
    downside_risk_level: Literal["high", "moderate", "low"] | None = None
    price_basis: str = "close"


class RiskEvidence(BaseModel):
    metric: str
    value: float | str | None
    period: str | None = None
    source: str | None = None
    retrieved_at: datetime | None = None
    url: str | None = None


class FinancialRisk(BaseModel):
    id: str
    category: Literal["financial"] = "financial"
    name: str
    status: RiskItemStatus
    severity: Severity | None = None  # set only when identified
    reason: str
    evidence: list[RiskEvidence] = Field(default_factory=list)


class SectorArticle(BaseModel):
    title: str
    url: str
    source_name: str | None = None
    published_at: datetime | None = None
    matched_on: str  # event type or keyword


class SectorRisk(BaseModel):
    id: str
    category: Literal[
        "regulation changes",
        "competition",
        "customer demand",
        "economic conditions",
        "technology change",
    ]
    theme: str
    status: Literal["supported_by_news", "general_sector_consideration"]
    note: str
    articles: list[SectorArticle] = Field(default_factory=list)


class SectorRiskAssessment(BaseModel):
    sector: str | None
    matched_profile: str | None = None
    available: bool
    reason: str | None = None
    items: list[SectorRisk] = Field(default_factory=list)


class ConflictFinding(BaseModel):
    agent: AgentName
    statement: str
    metrics: dict[str, float | str | None] = Field(default_factory=dict)


class ConflictingFinding(BaseModel):
    id: str
    agents: list[AgentName]
    topic: str
    finding_a: ConflictFinding
    finding_b: ConflictFinding
    type: Literal["divergent_signals", "contradiction"]
    why_it_matters: str
    evidence: list[str] = Field(default_factory=list)
    note: str = "Both findings are kept; neither is treated as correct."


class InformationIssue(BaseModel):
    id: str
    kind: Literal["missing", "incomplete", "outdated", "unverifiable", "unavailable"]
    title: str
    detail: str
    evidence: list[str] = Field(default_factory=list)


class Uncertainty(BaseModel):
    known: list[str] = Field(default_factory=list)
    uncertain: list[str] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class ScoreComponent(BaseModel):
    name: str
    points: int
    max_points: int
    detail: str


class OverallRisk(BaseModel):
    level: Literal["low", "moderate", "high"]
    score: int
    max_score: int
    score_breakdown: list[ScoreComponent]
    rule: str
    summary: str = ""
    summary_method: Literal["llm", "template"] = "template"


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
    # --- Module 6 structured sections
    historical_volatility: HistoricalVolatility | None = None
    maximum_drawdown: MaximumDrawdown | None = None
    financial_risks: list[FinancialRisk] = Field(default_factory=list)
    sector_risks: SectorRiskAssessment | None = None
    conflicting_findings: list[ConflictingFinding] = Field(default_factory=list)
    missing_or_outdated: list[InformationIssue] = Field(default_factory=list)
    uncertainty: Uncertainty | None = None
    overall_risk: OverallRisk | None = None
