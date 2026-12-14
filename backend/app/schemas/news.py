from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.securities import SecuritySummary

NewsTypeFilter = Literal["all", "news", "official"]
SourceStatus = Literal["ok", "no_data", "error", "not_configured", "not_applicable", "skipped"]


class NewsItemOut(BaseModel):
    id: uuid.UUID
    headline: str
    description: str | None
    content_snippet: str | None
    url: str
    canonical_url: str | None
    source_name: str | None
    source_type: Literal["news", "official_announcement", "regulatory_filing"]
    published_at: datetime | None  # as reported by the source
    retrieved_at: datetime  # when we fetched it (UTC)
    language: str | None
    relevance_score: float
    relevance_reason: str
    dedup_cluster_id: uuid.UUID | None
    cluster_size: int
    provider: str  # which API / feed served the item


class NewsSourceStatus(BaseModel):
    name: str
    kind: Literal["news", "official"]
    status: SourceStatus
    items: int = 0  # items accepted from this source in the latest fetch
    rejected: int = 0  # items dropped by the relevance filter
    detail: str | None = None
    source_url: str | None = None


class NewsWindow(BaseModel):
    days: int
    start: datetime
    end: datetime


class NewsResponse(BaseModel):
    security: SecuritySummary
    available: bool
    reason: str | None = None
    window: NewsWindow
    type: NewsTypeFilter
    items: list[NewsItemOut] = Field(default_factory=list)
    clusters: int = 0
    aliases: list[str] = Field(default_factory=list)
    sources: list[NewsSourceStatus] = Field(default_factory=list)
    data_gaps: list[str] = Field(default_factory=list)
    retrieved_at: datetime | None = None
    served_from: Literal["cache", "provider", "none"] = "provider"
