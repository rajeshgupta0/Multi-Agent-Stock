"""Report model: a format-independent description of a research report.

Every number in a report is a `Num` that names where it came from in the task's stored
outputs: either an agent's MetricValue (`metric`) or, for tabular values the agent stores
outside `metrics` (fundamental history and peer tables, the data-confidence score, coverage),
a JSON pointer (`path`) into that agent's stored output. Nothing is computed while building a
report; tests walk the model and resolve every Num against the stored outputs.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

ReportFormat = Literal["html", "pdf", "md", "json"]
REPORT_FORMATS: tuple[ReportFormat, ...] = ("html", "pdf", "md", "json")


class Num(BaseModel):
    value: float | None
    unit: str | None = None
    agent: str  # fundamental | technical | news_sentiment | risk | supervisor
    metric: str | None = None  # MetricValue.name in that agent's output
    path: str | None = None  # JSON pointer into the agent's stored output (when not a metric)
    display: str  # formatted for people; "Not available" when value is None


class Text(BaseModel):
    text: str
    href: str | None = None


Cell = Num | Text


class Table(BaseModel):
    title: str | None = None
    columns: list[str]
    rows: list[list[Cell]]
    caption: str | None = None


class Image(BaseModel):
    title: str
    alt: str
    data_uri: str | None = None  # base64 PNG; None when the chart could not be rendered
    unavailable_reason: str | None = None


class Section(BaseModel):
    id: str
    title: str
    paragraphs: list[str] = Field(default_factory=list)
    bullets: list[Text] = Field(default_factory=list)
    tables: list[Table] = Field(default_factory=list)
    images: list[Image] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)  # gaps, warnings, limitations


class Cover(BaseModel):
    company: str
    symbol: str
    exchange: str
    currency: str
    analysis_period: str
    status: str
    generated_at: datetime
    task_created_at: datetime
    task_completed_at: datetime | None
    prepared_for: str
    task_id: str


class SourceEntry(BaseModel):
    name: str
    url: str | None
    retrieved_at: datetime | None
    as_of: str | None = None
    used_by: list[str] = Field(default_factory=list)


class MethodEntry(BaseModel):
    agent: str
    item: str
    formula: str
    period: str | None = None


class Report(BaseModel):
    title: str
    cover: Cover
    sections: list[Section]
    sources: list[SourceEntry]
    methodology: list[MethodEntry]
    data_snapshot: dict[str, object] = Field(default_factory=dict)
    disclaimer: str
