"""Sector-related risks (Module 6, D).

Each sector in sector_risks.yaml lists themes in five categories. A theme is
"supported_by_news" when the News agent's output has an article that matches it: the article's
detected event types include one of the category's event types, or one of the theme's keywords
appears (whole word/phrase, case-insensitive) in its headline or summary. Otherwise the theme is a
"general_sector_consideration": true of the sector in general, NOT evidence about this company.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from app.agents.news_sentiment.schemas import ArticleOut, NewsSentimentOutput
from app.agents.risk.schemas import SectorArticle, SectorRisk, SectorRiskAssessment

SECTOR_FILE = Path(__file__).resolve().parent / "sector_risks.yaml"
CATEGORIES = (
    "regulation changes",
    "competition",
    "customer demand",
    "economic conditions",
    "technology change",
)
GENERAL_NOTE = "General sector consideration, not company-specific evidence."
SUPPORTED_NOTE = "Supported by recent news about this company (see the linked articles)."
MAX_ARTICLES = 3


@lru_cache
def load_config(path: str = str(SECTOR_FILE)) -> dict[str, Any]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    sectors = data.get("sectors", [])
    cats = data.get("categories", {})
    if not isinstance(sectors, list) or not isinstance(cats, dict):
        raise ValueError("sector_risks.yaml: 'sectors' must be a list, 'categories' a mapping")
    for s in sectors:
        missing = set(CATEGORIES) - set((s.get("risks") or {}).keys())
        if missing:
            raise ValueError(f"sector_risks.yaml: {s.get('name')} lacks {sorted(missing)}")
    return {"sectors": sectors, "categories": cats}


def match_sector(sector: str | None, industry: str | None) -> dict[str, Any] | None:
    for value in (industry, sector):
        if not value:
            continue
        low = value.lower()
        for entry in load_config()["sectors"]:
            if any(str(m).lower() in low for m in entry.get("match", [])):
                return dict(entry)
    return None


def _keyword_hit(text: str, keywords: list[str]) -> str | None:
    for kw in keywords:
        if re.search(rf"(?<![a-z0-9]){re.escape(kw.lower())}(?![a-z0-9])", text):
            return kw
    return None


def _article(a: ArticleOut, matched_on: str) -> SectorArticle:
    return SectorArticle(
        title=a.headline,
        url=a.url,
        source_name=a.source_name,
        published_at=a.published_at,
        matched_on=matched_on,
    )


def assess_sector_risks(
    sector: str | None, industry: str | None, news: NewsSentimentOutput | None
) -> SectorRiskAssessment:
    if not sector and not industry:
        return SectorRiskAssessment(
            sector=None,
            available=False,
            reason="sector not available, sector risks cannot be assessed",
        )
    entry = match_sector(sector, industry)
    if entry is None:
        return SectorRiskAssessment(
            sector=sector or industry,
            available=False,
            reason=f"no sector risk profile is configured for '{industry or sector}'",
        )
    articles = list(news.articles) if news is not None and news.status != "failed" else []
    event_map: dict[str, list[str]] = {
        k: list((v or {}).get("event_types", [])) for k, v in load_config()["categories"].items()
    }
    items: list[SectorRisk] = []
    for category in CATEGORIES:
        for i, theme in enumerate(entry["risks"][category]):
            keywords = [str(k) for k in theme.get("keywords", [])]
            hits: list[SectorArticle] = []
            for a in articles:
                ev = next((e for e in a.events if e in event_map.get(category, [])), None)
                kw = _keyword_hit(f"{a.headline} {a.summary}".lower(), keywords)
                if ev or kw:
                    hits.append(_article(a, f"event type {ev}" if ev else f"keyword '{kw}'"))
            supported = bool(hits)
            items.append(
                SectorRisk(
                    id=f"sector_{category.replace(' ', '_')}_{i + 1}",
                    category=category,  # type: ignore[arg-type]
                    theme=str(theme["theme"]),
                    status="supported_by_news" if supported else "general_sector_consideration",
                    note=SUPPORTED_NOTE if supported else GENERAL_NOTE,
                    articles=hits[:MAX_ARTICLES],
                )
            )
    return SectorRiskAssessment(
        sector=sector or industry, matched_profile=str(entry["name"]), available=True, items=items
    )
