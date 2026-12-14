"""Glue between news retrieval and the News & Sentiment agent.

`build_input` turns the retrieved, de-duplicated articles into the agent input and attaches any
earlier analysis produced by the same engines (so an unchanged article is not re-scored or sent
to the LLM again). `store_results` writes new analyses back to news_articles.
"""

from __future__ import annotations

import uuid
from datetime import datetime

import structlog
from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.common.schemas import AnalysisPeriod
from app.agents.news_sentiment.schemas import (
    ArticleAnalysis,
    NewsArticleIn,
    NewsSentimentInput,
    NewsSentimentOutput,
)
from app.models.market_data import NewsArticle
from app.models.security import Security
from app.providers.news.registry import NewsSources
from app.schemas.news import NewsResponse
from app.services import agent_inputs, news

logger = structlog.get_logger(__name__)


async def build_input(
    db: AsyncSession,
    sources: NewsSources,
    security: Security,
    *,
    days: int,
    now: datetime,
    engine: str,
    period: AnalysisPeriod = "1Y",
) -> tuple[NewsSentimentInput, NewsResponse]:
    response = await news.get_news(db, sources, security, days=days, type_filter="all", now=now)
    ids = [i.id for i in response.items]
    cached: dict[uuid.UUID, ArticleAnalysis] = {}
    if ids:
        rows = await db.execute(
            select(NewsArticle.id, NewsArticle.sentiment_analysis).where(
                NewsArticle.id.in_(ids),
                NewsArticle.sentiment_engine == engine,
                NewsArticle.sentiment_analysis.is_not(None),
            )
        )
        for article_id, data in rows.all():
            try:
                cached[article_id] = ArticleAnalysis.model_validate(data)
            except ValidationError:
                logger.warning("news_cached_analysis_invalid", article_id=str(article_id))
    articles = [
        NewsArticleIn(
            id=i.id,
            headline=i.headline,
            description=i.description,
            content_snippet=i.content_snippet,
            url=i.url,
            source_name=i.source_name,
            source_type=i.source_type,
            published_at=i.published_at,
            retrieved_at=i.retrieved_at,
            relevance_score=i.relevance_score,
            cluster_id=i.dedup_cluster_id,
            provider=i.provider,
            cached=cached.get(i.id),
        )
        for i in response.items
    ]
    gaps = list(response.data_gaps)
    gaps.extend(
        f"{s.name}: {s.detail or 'unreachable'}" for s in response.sources if s.status == "error"
    )
    agent_input = NewsSentimentInput(
        security=agent_inputs.security_ref(security),
        analysis_period=period,
        company_name=security.name,
        window_days=days,
        as_of=now,
        articles=articles,
        news_available=response.available,
        news_reason=response.reason,
        source_gaps=gaps,
    )
    return agent_input, response


async def store_results(
    db: AsyncSession, output: NewsSentimentOutput, engine: str, now: datetime
) -> int:
    """Persist analyses computed in this run (not ones reused from the cache)."""
    stored = 0
    for a in output.articles:
        if a.from_cache:
            continue
        analysis = ArticleAnalysis(
            sentiment=a.sentiment,
            confidence=a.confidence,
            method=a.method,
            rationale=a.rationale,
            finbert=a.finbert,
            llm_label=a.llm_label,
            llm_confidence=a.llm_confidence,
            events=a.events,
            entities=a.entities,
            summary=a.summary,
            summary_method=a.summary_method,
            flags=a.flags,
        )
        await db.execute(
            update(NewsArticle)
            .where(NewsArticle.id == a.id)
            .values(
                sentiment_label=a.sentiment,
                sentiment_confidence=a.confidence,
                sentiment_method=a.method,
                sentiment_rationale=a.rationale,
                finbert_scores=a.finbert.model_dump() if a.finbert else None,
                llm_sentiment_label=a.llm_label,
                summary=a.summary,
                event_types=list(a.events),
                sentiment_analysis=analysis.model_dump(mode="json"),
                sentiment_engine=engine,
                sentiment_scored_at=now,
            )
        )
        stored += 1
    await db.commit()
    return stored
