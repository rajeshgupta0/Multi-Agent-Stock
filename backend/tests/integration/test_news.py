"""GET /securities/{exchange}/{symbol}/news over mocked sources (fixtures), clock pinned."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.deps import get_now
from app.models.market_data import CompanyProfileRow, DataFetchLog, NewsArticle
from app.models.security import Security
from app.providers.news.registry import NewsSources, get_news_sources
from app.providers.news.sources import YFinanceNewsProvider
from tests.helpers import assert_error, auth_header, register_and_login
from tests.news_helpers import make_sources, router

pytestmark = pytest.mark.usefixtures("listings")

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
INFY = "/api/v1/securities/NSE/INFY/news"


@pytest.fixture
def calls() -> Counter[str]:
    return Counter()


@pytest.fixture
def sources(calls: Counter[str]) -> NewsSources:
    base = router()

    def counting(req: httpx.Request) -> httpx.Response:
        calls[req.url.host] += 1
        return base(req)

    return make_sources(counting)


@pytest.fixture
def wired(app: FastAPI, sources: NewsSources) -> FastAPI:
    app.dependency_overrides[get_news_sources] = lambda: sources
    app.dependency_overrides[get_now] = lambda: NOW
    return app


@pytest.fixture
async def headers(client: AsyncClient, wired: FastAPI) -> dict[str, str]:
    return auth_header(await register_and_login(client))


async def _infosys_website(db: AsyncSession) -> None:
    sec = (
        await db.execute(
            select(Security).where(Security.symbol == "INFY", Security.exchange == "NSE")
        )
    ).scalar_one()
    db.add(
        CompanyProfileRow(
            security_id=sec.security_id,
            name="Infosys Limited",
            exchange="NSE",
            website="https://www.infosys.com",
            currency="INR",
            source="test",
            retrieved_at=NOW,
        )
    )
    await db.commit()


def by_status(body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {s["name"]: s for s in body["sources"]}


async def test_news_items_with_provenance_relevance_and_clusters(
    client: AsyncClient, headers: dict[str, str], db_session: AsyncSession
) -> None:
    await _infosys_website(db_session)
    resp = await client.get(INFY, headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["available"] is True and body["served_from"] == "provider"
    assert body["window"]["days"] == 30
    headlines = [i["headline"] for i in body["items"]]
    assert headlines == [
        "Infosys shares rise after quarterly results beat estimates - Example Daily",
        "Infosys shares rise after quarterly results beat estimates",
        "Infosys Limited - Outcome of Board Meeting",
        "European bank signs multi-year technology deal",
        "Infosys announces board meeting date",
        "Infosys expands development campus in Mysuru",
    ]
    items = {i["headline"]: i for i in body["items"]}

    wire = items["Infosys shares rise after quarterly results beat estimates"]
    assert (
        wire["url"] == "https://example-wire.test/markets/infosys-results?id=42"
    )  # tracking params removed
    assert wire["provider"] == "newsapi" and wire["source_name"] == "Example Wire"
    assert (
        wire["relevance_score"] == 1.0 and wire["relevance_reason"] == "alias 'Infosys' in headline"
    )
    assert wire["published_at"].startswith("2026-12-02T06:30") and wire["retrieved_at"].startswith(
        "2026-12-04T12:00"
    )

    daily = items["Infosys shares rise after quarterly results beat estimates - Example Daily"]
    assert daily["dedup_cluster_id"] == wire["dedup_cluster_id"] and daily["cluster_size"] == 2
    assert body["clusters"] == 5  # 6 items, the two copies of one story share a cluster

    deal = items["European bank signs multi-year technology deal"]
    assert deal["relevance_score"] == 0.8 and "description" in deal["relevance_reason"]
    assert (
        items["Infosys announces board meeting date"]["source_type"] == "official_announcement"
    )  # infosys.com
    nse = items["Infosys Limited - Outcome of Board Meeting"]
    assert nse["source_type"] == "official_announcement" and nse["provider"] == "nse_announcements"

    s = by_status(body)
    assert (s["newsapi"]["status"], s["newsapi"]["items"], s["newsapi"]["rejected"]) == ("ok", 4, 1)
    assert (s["gdelt"]["items"], s["gdelt"]["rejected"]) == (2, 1)
    assert (
        s["finnhub"]["status"] == "not_applicable"
        and s["sec_edgar_filings"]["status"] == "not_applicable"
    )
    assert (s["nse_announcements"]["items"], s["nse_announcements"]["rejected"]) == (1, 1)
    assert s["yfinance"]["status"] == "skipped"
    assert s["bse_announcements"]["status"] == "not_configured"
    assert any(g.startswith("bse_announcements") for g in body["data_gaps"])
    assert {"Infosys", "INFY", "INE009A01021"} <= set(body["aliases"])


async def test_stored_rows_keep_only_snippets_and_record_the_provider(
    client: AsyncClient, headers: dict[str, str], db_session: AsyncSession
) -> None:
    await client.get(INFY, headers=headers)
    rows = (await db_session.execute(select(NewsArticle))).scalars().all()
    assert rows and all(r.raw_provider for r in rows)
    assert all(r.content_snippet is None or len(r.content_snippet) <= 500 for r in rows)
    assert not any(
        "Long article text" in (r.description or "") + (r.content_snippet or "") for r in rows
    )
    assert all(
        Decimal("0") < r.relevance_score <= Decimal("1") and r.relevance_reason for r in rows
    )
    logs = (
        (await db_session.execute(select(DataFetchLog).where(DataFetchLog.dataset == "news")))
        .scalars()
        .all()
    )
    assert {log.source for log in logs} >= {
        "newsapi",
        "gdelt",
        "nse_announcements",
        "news:aggregate",
    }


async def test_type_filter_and_cache(
    client: AsyncClient, headers: dict[str, str], calls: Counter[str]
) -> None:
    official = (await client.get(INFY, params={"type": "official"}, headers=headers)).json()
    assert [i["provider"] for i in official["items"]] == ["nse_announcements"]
    news = (await client.get(INFY, params={"type": "news"}, headers=headers)).json()
    assert news["served_from"] == "cache" and all(i["source_type"] == "news" for i in news["items"])
    assert calls["newsapi.org"] == 1  # the second request was served from the database
    await client.get(INFY, params={"refresh": "true"}, headers=headers)
    assert calls["newsapi.org"] == 2


async def test_us_listing_uses_finnhub_and_sec_filings(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    body = (await client.get("/api/v1/securities/NYSE/INFY/news", headers=headers)).json()
    s = by_status(body)
    assert (
        s["finnhub"]["items"] == 1
        and s["finnhub"]["rejected"] == 1
        and s["sec_edgar_filings"]["items"] == 2
    )
    assert s["nse_announcements"]["status"] == "not_applicable"
    filings = [i for i in body["items"] if i["source_type"] == "regulatory_filing"]
    assert len(filings) == 2 and all(i["provider"] == "sec_edgar_filings" for i in filings)
    headlines = {i["headline"] for i in body["items"]}
    # company-filtered by Finnhub, but no alias in the text -> rejected
    assert "ADR holders weigh outlook after guidance update" not in headlines
    assert "Infosys ADR trading volume picks up" in headlines


async def test_ambiguous_ticker_false_positives_rejected(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    body = (await client.get("/api/v1/securities/NSE/TCS/news", headers=headers)).json()
    headlines = {i["headline"] for i in body["items"]}
    assert headlines == {
        "TCS shares climb 3% in early trade",
        "Tata Consultancy Services wins contract",
    }
    assert by_status(body)["newsapi"]["rejected"] == 2  # conference and marathon


async def test_no_source_configured(
    app: FastAPI, client: AsyncClient, headers: dict[str, str]
) -> None:
    app.dependency_overrides[get_news_sources] = lambda: NewsSources()
    body = (await client.get(INFY, headers=headers)).json()
    assert body["available"] is False and body["items"] == []
    assert body["reason"] == "no news source is configured for this company"


async def test_all_sources_unreachable(
    app: FastAPI, client: AsyncClient, headers: dict[str, str]
) -> None:
    def down(req: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    def broken(ps: str) -> list[dict[str, Any]]:
        raise RuntimeError("down")

    sources = make_sources(down, yfinance_items=[])
    sources.fallback[0] = YFinanceNewsProvider(loader=broken)
    app.dependency_overrides[get_news_sources] = lambda: sources
    body = (await client.get(INFY, headers=headers)).json()
    assert body["available"] is False
    assert body["reason"].startswith("news sources were unreachable")
    assert any(g.startswith("nse_announcements: unreachable") for g in body["data_gaps"])


async def test_nothing_found(app: FastAPI, client: AsyncClient, headers: dict[str, str]) -> None:
    empty = {
        "newsapi.org": httpx.Response(200, json={"status": "ok", "articles": []}),
        "api.gdeltproject.org": httpx.Response(200, text="{}"),
        "feeds.example.test": httpx.Response(200, text="<rss><channel></channel></rss>"),
    }
    app.dependency_overrides[get_news_sources] = lambda: make_sources(
        router(empty), yfinance_items=[]
    )
    body = (await client.get(INFY, headers=headers)).json()
    assert body["available"] is False
    assert (
        body["reason"] == "no news or announcements about Infosys Limited found in the last 30 days"
    )


async def test_window_validation_and_auth(client: AsyncClient, headers: dict[str, str]) -> None:
    assert_error(
        await client.get(INFY, params={"days": 15}, headers=headers), 422, "VALIDATION_ERROR"
    )
    assert_error(
        await client.get(INFY, params={"type": "rumours"}, headers=headers), 422, "VALIDATION_ERROR"
    )
    assert_error(await client.get(INFY), 401, "UNAUTHORIZED")
    resp = await client.get(INFY, params={"days": 7}, headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["window"]["days"] == 7
    assert all(i["published_at"] >= "2026-11-27" for i in body["items"])  # within 7 days of NOW
