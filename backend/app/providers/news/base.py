"""News provider interface. Providers return raw items exactly as the source describes them;
relevance filtering, URL normalisation, classification and de-duplication happen in
app.services.news. Nothing is invented: an item exists only if a source returned it."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from app.core.markets import Exchange

NewsKind = Literal["news", "official"]
SourceType = Literal["news", "official_announcement", "regulatory_filing"]


@dataclass(frozen=True)
class CompanyIdentity:
    symbol: str
    exchange: Exchange
    names: tuple[str, ...]  # legal / listing names, e.g. ("Infosys Limited",)
    isin: str | None = None
    provider_symbol: str | None = None
    website: str | None = None


@dataclass(frozen=True)
class RawNewsItem:
    headline: str
    url: str
    provider: str  # which API / feed served this item
    source_name: str | None = None  # publisher as reported, e.g. "Reuters"
    published_at: datetime | None = None  # as reported by the source (UTC)
    description: str | None = None
    source_type: SourceType = "news"
    language: str | None = None
    canonical_url: str | None = None
    company_filtered: bool = False  # the source itself selected this item for the company


@dataclass(frozen=True)
class NewsFetch:
    provider: str
    items: list[RawNewsItem] = field(default_factory=list)
    source_url: str | None = None  # request URL without credentials


class NewsProvider(ABC):
    name: str
    kind: NewsKind
    description: str

    def not_applicable_reason(self, company: CompanyIdentity) -> str | None:
        """None when this provider can serve the company, otherwise why not."""
        return None

    @abstractmethod
    async def fetch(
        self, company: CompanyIdentity, start: datetime, end: datetime, search_terms: list[str]
    ) -> NewsFetch:
        """Items published in [start, end]. Raises ProviderUnavailableError on failure."""
