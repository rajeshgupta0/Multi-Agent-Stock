"""The research report (Module 8): seven sections made of sourced statements.

A Statement is one sentence with a `kind`. Every 'fact' and 'calculated' statement must cite at
least one stored value (`values`) or one source (`source_ids`), which is what makes citation
coverage measurable. Every number shown is a MetricRef: it names the stored MetricValue, or the
JSON pointer of the stored field, that it was copied from. Nothing is computed here.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.supervisor.state import AgentName

GENERATOR_VERSION = "2.0.0"
ReportFormat = Literal["pdf", "md", "json"]
SectionId = Literal[
    "company_overview",
    "fundamental_analysis",
    "technical_analysis",
    "news_and_sentiment",
    "risk_assessment",
    "conflicting_findings",
    "sources_and_limitations",
]
SECTION_TITLES: dict[SectionId, str] = {
    "company_overview": "A. Company Overview",
    "fundamental_analysis": "B. Fundamental Analysis",
    "technical_analysis": "C. Technical Analysis",
    "news_and_sentiment": "D. News and Sentiment",
    "risk_assessment": "E. Risk Assessment",
    "conflicting_findings": "F. Conflicting Findings",
    "sources_and_limitations": "G. Sources and Limitations",
}
SectionStatus = Literal["complete", "partial", "unavailable"]
StatementKind = Literal["fact", "calculated", "interpretation", "limitation"]
SourceType = Literal[
    "market_data",
    "company_profile",
    "financial_statement",
    "news",
    "official_announcement",
    "regulatory_filing",
    "benchmark",
]


class MetricRef(BaseModel):
    """A stored value and where it is stored."""

    agent: AgentName
    metric: str | None = None  # MetricValue.name in that agent's output
    path: str | None = None  # JSON pointer into that agent's output, for other fields
    label: str
    value: float | None
    unit: str | None = None
    period: str | None = None
    display: str  # formatted for people; "Not available" when value is None
    reason: str | None = None  # why there is no value


class Statement(BaseModel):
    text: str
    kind: StatementKind
    topic: str = ""  # groups statements inside a section, e.g. "Profitability"
    values: list[MetricRef] = Field(default_factory=list)
    source_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _facts_need_support(self) -> Statement:
        if self.kind in ("fact", "calculated") and not (self.values or self.source_ids):
            raise ValueError(f"{self.kind} statement without a source or metric: {self.text!r}")
        return self


class ReportTable(BaseModel):
    title: str
    columns: list[str]
    rows: list[list[MetricRef | str]]
    note: str | None = None


class ChartRef(BaseModel):
    """A static chart in the PDF. The app draws the same series interactively."""

    id: Literal["price", "rsi", "macd", "drawdown"]
    title: str
    alt: str
    rendered: bool = False
    reason: str | None = None  # why it is missing from the PDF


class NewsItem(BaseModel):
    headline: str
    summary: str
    source_name: str
    source_type: str
    url: str
    published_at: datetime | None
    sentiment: str | None
    confidence: str | None
    source_id: str


class ConflictSide(BaseModel):
    agent: AgentName
    statement: str
    evidence: list[str] = Field(default_factory=list)


class ConflictItem(BaseModel):
    type: Literal["divergent_signals", "contradiction", "data_conflict"]
    topic: str
    severity: str
    sides: list[ConflictSide]  # every side, never resolved
    why_it_matters: str
    reported_by: list[str] = Field(default_factory=list)


class Section(BaseModel):
    id: SectionId
    title: str
    status: SectionStatus
    unavailable_reason: str | None = None  # also set for 'partial': what is missing
    explanation: str | None = None  # short plain-language text
    explanation_method: Literal["llm", "template"] | None = None
    statements: list[Statement] = Field(default_factory=list)
    tables: list[ReportTable] = Field(default_factory=list)
    charts: list[ChartRef] = Field(default_factory=list)
    news: list[NewsItem] = Field(default_factory=list)
    conflicts: list[ConflictItem] = Field(default_factory=list)


class SourceEntry(BaseModel):
    """A row of source_documents, numbered for the [n] references."""

    source_id: str
    number: int
    source_type: SourceType
    title: str
    source_name: str
    url: str | None
    published_at: datetime | None = None
    retrieved_at: datetime
    as_of: date | None = None
    used_in_sections: list[SectionId] = Field(default_factory=list)


class ReportMeta(BaseModel):
    task_id: str
    company: str
    ticker: str
    exchange: str
    currency: str | None
    analysis_period: str
    overall_status: Literal["completed", "partial", "failed"]
    generated_at: datetime
    data_retrieved_from: datetime | None = None  # earliest and latest source retrieval
    data_retrieved_to: datetime | None = None


class ResearchReportDoc(BaseModel):
    generator_version: str = GENERATOR_VERSION
    title: str
    meta: ReportMeta
    executive_summary: str
    executive_summary_method: Literal["llm", "template"]
    sections: list[Section]
    sources: list[SourceEntry]
    completeness: float  # sections complete / 7
    citation_coverage: float  # supported fact + calculated statements / all of them
    warnings: list[str] = Field(default_factory=list)
    disclaimer: str

    def section(self, section_id: SectionId) -> Section:
        return next(s for s in self.sections if s.id == section_id)


def completeness(sections: list[Section]) -> float:
    return sum(s.status == "complete" for s in sections) / len(SECTION_TITLES)


def citation_coverage(sections: list[Section], sources: list[SourceEntry]) -> float:
    """Counts a statement only when a source it cites is really listed; a value without a
    listed source does not count. 1.0 when there is nothing to cite."""
    known = {s.source_id for s in sources}
    claims = [st for s in sections for st in s.statements if st.kind in ("fact", "calculated")]
    if not claims:
        return 1.0
    return sum(any(i in known for i in st.source_ids) for st in claims) / len(claims)
