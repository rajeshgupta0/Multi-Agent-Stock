"""News retrieval: fetch from the configured sources, keep only items about the company,
normalise URLs, classify official vs news, cluster near-duplicates, store, and serve.

Nothing is fabricated: every stored item came from a source, and which one is recorded.
"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

import structlog
from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.markets import Exchange
from app.models.market_data import CompanyProfileRow, NewsArticle
from app.models.security import Security
from app.providers.base import ProviderError, ProviderNoDataError, ProviderUnavailableError
from app.providers.circuit import breaker
from app.providers.news.base import CompanyIdentity, NewsFetch, NewsProvider, RawNewsItem
from app.providers.news.registry import NewsSources
from app.schemas.news import (
    NewsItemOut,
    NewsResponse,
    NewsSourceStatus,
    NewsTypeFilter,
    NewsWindow,
    SourceStatus,
)
from app.schemas.securities import SecuritySummary
from app.services.fetch_log import latest_fetch, log_fetch
from app.services.news_text import (
    AliasSet,
    ClusterInput,
    build_aliases,
    classify_source,
    cluster_headlines,
    normalize_url,
    score_relevance,
    snippet,
)

logger = structlog.get_logger(__name__)

WINDOWS = (7, 30, 90)
OFFICIAL_TYPES = ("official_announcement", "regulatory_filing")
AGGREGATE_SOURCE = "news:aggregate"


def _now() -> datetime:
    return datetime.now(UTC)


async def company_identity(
    db: AsyncSession, security: Security
) -> tuple[CompanyIdentity, AliasSet]:
    profile = await db.get(CompanyProfileRow, security.security_id)
    names = [security.name]
    if profile is not None and profile.name and profile.name.lower() != security.name.lower():
        names.append(profile.name)
    identity = CompanyIdentity(
        symbol=security.symbol,
        exchange=Exchange(security.exchange),
        names=tuple(names),
        isin=security.isin,
        provider_symbol=security.provider_symbol,
        website=profile.website if profile else None,
    )
    return identity, build_aliases(names, security.symbol, security.isin)


async def _run_provider(
    provider: NewsProvider,
    company: CompanyIdentity,
    start: datetime,
    end: datetime,
    aliases: AliasSet,
) -> tuple[NewsFetch | None, str | None, int]:
    t0 = time.perf_counter()
    circuit = breaker(f"news:{provider.name}")
    if not circuit.allow():
        return None, f"circuit open (retry in {circuit.retry_after():.0f} s)", 0
    try:
        result = await provider.fetch(company, start, end, list(aliases.search_terms))
        circuit.record_success()
        return result, None, int((time.perf_counter() - t0) * 1000)
    except ProviderNoDataError as exc:
        circuit.record_success()
        return (
            NewsFetch(provider.name, []),
            f"no data: {exc.message}",
            int((time.perf_counter() - t0) * 1000),
        )
    except ProviderError as exc:
        circuit.record_failure(exc.message)
        return None, exc.message, int((time.perf_counter() - t0) * 1000)
    except Exception as exc:  # a broken source must not break the others
        circuit.record_failure(type(exc).__name__)
        logger.warning("news_provider_crashed", provider=provider.name, exc_type=type(exc).__name__)
        return (
            None,
            f"unexpected error: {type(exc).__name__}",
            int((time.perf_counter() - t0) * 1000),
        )


def _accept(
    raw: list[RawNewsItem], aliases: AliasSet, website: str | None
) -> tuple[list[dict[str, Any]], int]:
    accepted: list[dict[str, Any]] = []
    rejected = 0
    for item in raw:
        if not item.headline or not item.url.startswith(("http://", "https://")):
            rejected += 1
            continue
        rel = score_relevance(item, aliases)
        if not rel.accepted:
            rejected += 1
            continue
        accepted.append(
            {
                "headline": item.headline[:1000],
                "description": item.description[:2000] if item.description else None,
                "content_snippet": snippet(item.description),
                "url": normalize_url(item.url),
                "canonical_url": normalize_url(item.canonical_url)
                if item.canonical_url
                else item.url,
                "source_name": item.source_name,
                "source_type": classify_source(item, website),
                "published_at": item.published_at,
                "language": item.language,
                "relevance_score": Decimal(str(round(rel.score, 3))),
                "relevance_reason": rel.reason,
                "raw_provider": item.provider,
            }
        )
    return accepted, rejected


async def fetch_and_store(
    db: AsyncSession,
    sources: NewsSources,
    security: Security,
    days: int,
    now: datetime,
) -> tuple[list[NewsSourceStatus], list[str]]:
    company, aliases = await company_identity(db, security)
    start, end = now - timedelta(days=days), now
    statuses: list[NewsSourceStatus] = []
    gaps: list[str] = []
    retrieved_at = now

    for u in sources.unconfigured:
        if Exchange(security.exchange) not in u.exchanges:
            continue  # it would not cover this company even if it were configured
        statuses.append(
            NewsSourceStatus(name=u.name, kind=u.kind, status="not_configured", detail=u.reason)
        )
        if u.kind == "official":
            gaps.append(f"{u.name}: {u.reason}")

    def applicable(providers: list[NewsProvider]) -> list[NewsProvider]:
        out = []
        for p in providers:
            reason = p.not_applicable_reason(company)
            if reason is None:
                out.append(p)
            else:
                statuses.append(
                    NewsSourceStatus(
                        name=p.name, kind=p.kind, status="not_applicable", detail=reason
                    )
                )
        return out

    primary = applicable(sources.primary)
    official = applicable(sources.official)
    fallback = applicable(sources.fallback)

    rows: dict[str, dict[str, Any]] = {}

    async def run(group: list[NewsProvider]) -> int:
        results = await asyncio.gather(
            *(_run_provider(p, company, start, end, aliases) for p in group)
        )
        accepted_total = 0
        for provider, (fetched, error, ms) in zip(group, results, strict=True):
            if fetched is None:
                statuses.append(
                    NewsSourceStatus(
                        name=provider.name, kind=provider.kind, status="error", detail=error
                    )
                )
                if provider.kind == "official":
                    gaps.append(f"{provider.name}: unreachable ({error})")
                await log_fetch(
                    db,
                    security_id=security.security_id,
                    dataset="news",
                    source=provider.name,
                    source_url=None,
                    request_params={"days": days},
                    status="error",
                    error=error,
                    duration_ms=ms,
                    retrieved_at=retrieved_at,
                )
                continue
            accepted, rejected = _accept(fetched.items, aliases, company.website)
            for row in accepted:
                rows.setdefault(row["url"], row)  # first source wins the row; others are duplicates
            accepted_total += len(accepted)
            status: SourceStatus = "ok" if accepted else "no_data"
            statuses.append(
                NewsSourceStatus(
                    name=provider.name,
                    kind=provider.kind,
                    status=status,
                    items=len(accepted),
                    rejected=rejected,
                    detail=error,
                    source_url=fetched.source_url,
                )
            )
            await log_fetch(
                db,
                security_id=security.security_id,
                dataset="news",
                source=provider.name,
                source_url=fetched.source_url,
                request_params={"days": days},
                status="success" if accepted else "no_data",
                row_count=len(accepted),
                duration_ms=ms,
                retrieved_at=retrieved_at,
            )
        return accepted_total

    news_found = await run(primary) if primary else 0
    await run(official) if official else 0
    if fallback:
        if news_found == 0:
            await run(fallback)
        else:
            for p in fallback:
                statuses.append(
                    NewsSourceStatus(
                        name=p.name, kind=p.kind, status="skipped", detail="fallback not needed"
                    )
                )

    if rows:
        values = [
            {**r, "security_id": security.security_id, "retrieved_at": retrieved_at}
            for r in rows.values()
        ]
        stmt = insert(NewsArticle).values(values)
        ex = stmt.excluded
        stmt = stmt.on_conflict_do_update(
            constraint="uq_news_articles_security_url",
            set_={
                "retrieved_at": ex.retrieved_at,
                "relevance_score": ex.relevance_score,
                "relevance_reason": ex.relevance_reason,
                "source_type": ex.source_type,
                "description": func.coalesce(ex.description, NewsArticle.__table__.c.description),
                "content_snippet": func.coalesce(
                    ex.content_snippet, NewsArticle.__table__.c.content_snippet
                ),
                "published_at": func.coalesce(
                    NewsArticle.__table__.c.published_at, ex.published_at
                ),
            },
        )
        await db.execute(stmt)
    await recluster(db, security, start)
    await log_fetch(
        db,
        security_id=security.security_id,
        dataset="news",
        source=AGGREGATE_SOURCE,
        source_url=None,
        request_params={"days": days, "aggregate": True},
        status="success" if rows else "no_data",
        row_count=len(rows),
        retrieved_at=retrieved_at,
        validation={"sources": [s.model_dump() for s in statuses], "data_gaps": gaps},
    )
    await db.commit()
    return statuses, gaps


async def recluster(db: AsyncSession, security: Security, start: datetime) -> None:
    """Recompute near-duplicate clusters for the security's items in the window (+48 h)."""
    result = await db.execute(
        select(NewsArticle).where(
            NewsArticle.security_id == security.security_id,
            or_(
                NewsArticle.published_at >= start - timedelta(hours=48),
                NewsArticle.published_at.is_(None),
            ),
        )
    )
    articles = list(result.scalars().all())
    if not articles:
        return
    clusters = cluster_headlines(
        [ClusterInput(a.url, a.headline, a.published_at, a.dedup_cluster_id) for a in articles]
    )
    for a in articles:
        cid = clusters.get(a.url)
        if cid is not None and cid != a.dedup_cluster_id:
            await db.execute(
                update(NewsArticle).where(NewsArticle.id == a.id).values(dedup_cluster_id=cid)
            )


async def get_news(
    db: AsyncSession,
    sources: NewsSources,
    security: Security,
    *,
    days: int = 30,
    type_filter: NewsTypeFilter = "all",
    refresh: bool = False,
    now: datetime | None = None,
) -> NewsResponse:
    now = now or _now()
    start = now - timedelta(days=days)
    settings = get_settings()
    _company, aliases = await company_identity(db, security)

    previous = await latest_fetch(
        db, security.security_id, "news", params={"days": days, "aggregate": True}
    )
    fresh = (
        previous is not None
        and (now - previous.retrieved_at).total_seconds() < settings.NEWS_TTL_SECONDS
    )
    if fresh and not refresh and previous is not None:
        report = previous.validation or {}
        statuses = [NewsSourceStatus.model_validate(s) for s in report.get("sources", [])]
        gaps = list(report.get("data_gaps", []))
        served_from: Literal["cache", "provider", "none"] = "cache"
        retrieved_at = previous.retrieved_at
    else:
        statuses, gaps = await fetch_and_store(db, sources, security, days, now)
        served_from = "provider"
        retrieved_at = now

    query = select(NewsArticle).where(
        NewsArticle.security_id == security.security_id,
        or_(
            NewsArticle.published_at >= start,
            (NewsArticle.published_at.is_(None)) & (NewsArticle.retrieved_at >= start),
        ),
    )
    if type_filter == "news":
        query = query.where(NewsArticle.source_type == "news")
    elif type_filter == "official":
        query = query.where(NewsArticle.source_type.in_(OFFICIAL_TYPES))
    query = query.order_by(
        NewsArticle.published_at.desc().nulls_last(), NewsArticle.headline
    ).execution_options(populate_existing=True)
    articles = list((await db.execute(query)).scalars().all())
    sizes: dict[Any, int] = {}
    for a in articles:
        if a.dedup_cluster_id is not None:
            sizes[a.dedup_cluster_id] = sizes.get(a.dedup_cluster_id, 0) + 1

    items = [
        NewsItemOut(
            id=a.id,
            headline=a.headline,
            description=a.description,
            content_snippet=a.content_snippet,
            url=a.url,
            canonical_url=a.canonical_url,
            source_name=a.source_name,
            source_type=a.source_type,  # type: ignore[arg-type]
            published_at=a.published_at,
            retrieved_at=a.retrieved_at,
            language=a.language,
            relevance_score=float(a.relevance_score),
            relevance_reason=a.relevance_reason,
            dedup_cluster_id=a.dedup_cluster_id,
            cluster_size=sizes.get(a.dedup_cluster_id, 1) if a.dedup_cluster_id else 1,
            provider=a.raw_provider,
        )
        for a in articles
    ]

    reason = None
    if not items:
        usable = [s for s in statuses if s.status in ("ok", "no_data", "error", "skipped")]
        failed = [s for s in statuses if s.status == "error"]
        label = {
            "all": "news or announcements",
            "news": "news",
            "official": "official announcements",
        }[type_filter]
        if not usable:
            reason = "no news source is configured for this company"
        elif failed and len(failed) == len([s for s in usable if s.status != "skipped"]):
            reason = "news sources were unreachable: " + "; ".join(
                f"{s.name} ({s.detail})" for s in failed
            )
        else:
            reason = f"no {label} about {security.name} found in the last {days} days"

    return NewsResponse(
        security=SecuritySummary.model_validate(security),
        available=bool(items),
        reason=reason,
        window=NewsWindow(days=days, start=start, end=now),
        type=type_filter,
        items=items,
        clusters=len({i.dedup_cluster_id for i in items if i.dedup_cluster_id}),
        aliases=[*aliases.strong, *aliases.ambiguous],
        sources=statuses,
        data_gaps=gaps,
        retrieved_at=retrieved_at,
        served_from=served_from if items or statuses else "none",
    )


__all__ = ["WINDOWS", "ProviderUnavailableError", "fetch_and_store", "get_news"]
