"""News & Sentiment agent input and output models (docs/agents.md, docs/calculations.md →
"News sentiment")."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.agents.common.schemas import AgentInputBase, AgentOutputBase

SourceType = Literal["news", "official_announcement", "regulatory_filing"]
SentimentLabel = Literal["positive", "negative", "neutral"]
Confidence = Literal["high", "medium", "low"]
SentimentMethod = Literal["llm", "finbert", "llm_low_confidence", "unavailable"]
SummaryMethod = Literal["llm", "description", "headline"]
EventType = Literal[
    "earnings_results",
    "guidance",
    "acquisition_merger",
    "partnership_contract",
    "product_launch",
    "management_change",
    "regulatory_legal",
    "dividend_buyback",
    "credit_rating",
    "layoffs_restructuring",
    "other",
]
EVENT_TYPES: tuple[str, ...] = EventType.__args__  # type: ignore[attr-defined]
ArticleFlag = Literal[
    "model_disagreement",
    "finbert_unavailable",
    "llm_unavailable",
    "sentiment_unavailable",
    "summary_fallback",
    "low_reliability_source",
]


# ------------------------------------------------------------------ input


class FinbertScores(BaseModel):
    label: SentimentLabel
    probabilities: dict[str, float]  # positive / negative / neutral, sum ≈ 1


class EventEntities(BaseModel):
    """Key entities, only as stated in the article text."""

    counterparty: str | None = None
    deal_value: str | None = None  # quoted from the text, e.g. "$1.2 billion"
    dates: list[str] = Field(default_factory=list)  # as written in the text


class ArticleAnalysis(BaseModel):
    """Per-article result. Stored on news_articles so unchanged articles are not re-scored."""

    sentiment: SentimentLabel | None
    confidence: Confidence | None
    method: SentimentMethod
    rationale: str | None = None
    finbert: FinbertScores | None = None
    llm_label: SentimentLabel | None = None
    llm_confidence: Confidence | None = None
    events: list[EventType] = Field(default_factory=list)
    entities: EventEntities = Field(default_factory=EventEntities)
    summary: str
    summary_method: SummaryMethod
    flags: list[ArticleFlag] = Field(default_factory=list)


class NewsArticleIn(BaseModel):
    """One retrieved item (Module "news retrieval") with its provenance."""

    id: uuid.UUID
    headline: str
    description: str | None = None
    content_snippet: str | None = None
    url: str
    source_name: str | None = None
    source_type: SourceType
    published_at: datetime | None = None
    retrieved_at: datetime
    relevance_score: float = Field(ge=0, le=1)
    cluster_id: uuid.UUID | None = None
    provider: str
    cached: ArticleAnalysis | None = None  # earlier analysis of this exact article


class NewsSentimentInput(AgentInputBase):
    model_config = ConfigDict(extra="forbid")

    company_name: str
    window_days: int = Field(ge=1, le=365)
    as_of: datetime  # end of the window; ages for recency weighting are measured from here
    articles: list[NewsArticleIn] = Field(default_factory=list)
    news_available: bool = True
    news_reason: str | None = None  # why nothing was found, from the retrieval step
    source_gaps: list[str] = Field(default_factory=list)  # unconfigured / unreachable sources


# ------------------------------------------------------------------ output


class ArticleOut(BaseModel):
    id: uuid.UUID
    headline: str
    summary: str
    summary_method: SummaryMethod
    url: str
    source_name: str | None
    source_type: SourceType
    provider: str
    published_at: datetime | None
    retrieved_at: datetime
    sentiment: SentimentLabel | None
    confidence: Confidence | None
    method: SentimentMethod
    rationale: str | None
    finbert: FinbertScores | None = None
    llm_label: SentimentLabel | None = None
    llm_confidence: Confidence | None = None
    events: list[EventType] = Field(default_factory=list)
    entities: EventEntities = Field(default_factory=EventEntities)
    flags: list[ArticleFlag] = Field(default_factory=list)
    cluster_id: uuid.UUID | None = None
    from_cache: bool = False  # analysis reused from an earlier run of the same engines


class EventSource(BaseModel):
    article_id: uuid.UUID
    source_name: str | None
    source_type: SourceType
    url: str
    published_at: datetime | None


class ValueBySource(BaseModel):
    source: str
    url: str
    value: str


class Conflict(BaseModel):
    cluster_id: str
    event_title: str
    field: Literal["deal_value", "date", "counterparty", "outcome"]
    values_by_source: list[ValueBySource]
    method: Literal["llm", "rule"]


class CorporateEvent(BaseModel):
    cluster_id: str
    event_type: EventType
    title: str
    earliest_published_at: datetime | None
    sources: list[EventSource]
    official_confirmed: bool
    confirmation: Literal["Confirmed by official announcement", "Reported by media only"]
    verification: Literal["verified", "unverified"]
    unverified_reasons: list[str] = Field(default_factory=list)
    has_conflicts: bool = False
    sentiment: SentimentLabel | None = None


class SentimentAggregate(BaseModel):
    article_count: int
    scored_count: int
    counts: dict[str, int]  # positive / negative / neutral / unavailable
    shares: dict[str, float | None]  # of scored articles, 0..1
    recency_weighted_score: float | None  # in [-1, 1]
    half_life_days: float
    score_explanation: str


class TimelinePoint(BaseModel):
    date: date  # UTC publication date
    positive: int
    negative: int
    neutral: int
    mean_score: float | None  # unweighted mean of +1/0/-1 over that day's scored articles


class NewsSentimentOutput(AgentOutputBase):
    articles: list[ArticleOut] = Field(default_factory=list)
    corporate_events: list[CorporateEvent] = Field(default_factory=list)
    conflicts: list[Conflict] = Field(default_factory=list)
    aggregate: SentimentAggregate | None = None
    timeline: list[TimelinePoint] = Field(default_factory=list)
    window_days: int | None = None
    news_available: bool = True
    news_reason: str | None = None
    methods: dict[str, str] = Field(default_factory=dict)  # which sentiment engines ran
