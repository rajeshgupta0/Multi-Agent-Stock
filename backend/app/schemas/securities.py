from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.core.markets import Exchange


class SecuritySummary(BaseModel):
    """Compact view used inside other resources (watchlist, research history)."""

    model_config = ConfigDict(from_attributes=True)

    security_id: uuid.UUID
    symbol: str
    exchange: Exchange
    name: str
    currency: str


class SecurityOut(SecuritySummary):
    provider_symbol: str
    country: str | None
    sector: str | None
    industry: str | None
    isin: str | None
    is_active: bool
    source: str
    source_url: str | None
    retrieved_at: datetime


class SecurityMatchOut(BaseModel):
    security_id: uuid.UUID | None
    symbol: str
    name: str
    exchange: Exchange
    currency: str
    sector: str | None
    match_type: str  # exact_symbol | symbol_prefix | name_prefix | fuzzy_name | provider
    source: str


class SearchResponse(BaseModel):
    query: str
    results: list[SecurityMatchOut]
    took_ms: float
    message: str | None = None
