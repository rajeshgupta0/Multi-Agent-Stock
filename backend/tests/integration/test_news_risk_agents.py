"""POST /agents/news/run and /agents/risk/run with mocked news sources, a fake FinBERT, the
fake market-data provider (SYNTHETIC fixtures) and no LLM key. No network."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.agents import get_sentiment_scorer
from app.api.v1.deps import get_now
from app.models.market_data import NewsArticle
from app.providers.base import CompanyProfile
from app.providers.news.registry import get_news_sources
from app.providers.registry import ProviderRegistry
from tests.fake_providers import FakeProvider, price_frame_from_fixture
from tests.helpers import assert_error, auth_header, register_and_login
from tests.llm_helpers import FakeFinbert
from tests.news_helpers import make_sources

pytestmark = pytest.mark.usefixtures("listings")

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


@pytest.fixture
def scorer() -> FakeFinbert:
    return FakeFinbert()


@pytest.fixture
def fake() -> FakeProvider:
    return FakeProvider(
        "yfinance",
        prices=price_frame_from_fixture("clean.csv"),
        profile=CompanyProfile(
            name="Infosys Limited",
            sector="Technology",
            industry="Information Technology Services",
            currency="INR",
        ),
    )


@pytest.fixture
def provider_registry(fake: FakeProvider) -> ProviderRegistry:
    return ProviderRegistry([fake])


@pytest.fixture
def wired(app: FastAPI, scorer: FakeFinbert) -> FastAPI:
    app.dependency_overrides[get_news_sources] = lambda: make_sources()
    app.dependency_overrides[get_now] = lambda: NOW
    app.dependency_overrides[get_sentiment_scorer] = lambda: scorer
    return app


@pytest.fixture
async def headers(client: AsyncClient, wired: FastAPI) -> dict[str, str]:
    return auth_header(await register_and_login(client))


async def test_news_run_scores_articles_and_stores_results(
    client: AsyncClient, headers: dict[str, str], db_session: AsyncSession, scorer: FakeFinbert
) -> None:
    resp = await client.post(
        "/api/v1/agents/news/run",
        json={"exchange": "NSE", "symbol": "INFY", "days": 30},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["agent_name"] == "news_sentiment" and body["news_available"]
    assert body["methods"] == {"finbert": "used", "llm": "not configured"}
    arts = body["articles"]
    assert arts and all(a["sentiment"] in ("positive", "negative", "neutral") for a in arts)
    assert all(
        a["method"] == "finbert" and a["url"].startswith("https://") and a["retrieved_at"]
        for a in arts
    )
    agg = body["aggregate"]
    assert agg["scored_count"] == len(arts) and -1 <= agg["recency_weighted_score"] <= 1
    official = [e for e in body["corporate_events"] if e["official_confirmed"]]
    assert official and all(
        e["confirmation"] == "Confirmed by official announcement" for e in official
    )
    assert any(e["confirmation"] == "Reported by media only" for e in body["corporate_events"])
    assert body["disclaimer"].endswith("Not investment advice.")

    rows = (
        (
            await db_session.execute(
                select(NewsArticle).where(NewsArticle.sentiment_label.is_not(None))
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == len(arts)
    assert all(r.sentiment_engine and r.sentiment_analysis and r.summary for r in rows)

    seen = len(scorer.seen)
    again = (
        await client.post(
            "/api/v1/agents/news/run",
            json={"exchange": "NSE", "symbol": "INFY", "days": 30},
            headers=headers,
        )
    ).json()
    assert len(scorer.seen) == seen  # nothing re-scored
    assert all(a["from_cache"] for a in again["articles"])


async def test_news_run_validation(client: AsyncClient, headers: dict[str, str]) -> None:
    resp = await client.post(
        "/api/v1/agents/news/run",
        json={"exchange": "NSE", "symbol": "INFY", "days": 14},
        headers=headers,
    )
    assert_error(resp, 422, "VALIDATION_ERROR")
    resp = await client.post(
        "/api/v1/agents/news/run",
        json={"exchange": "NSE", "symbol": "NOPE", "days": 30},
        headers=headers,
    )
    assert_error(resp, 404, "SECURITY_NOT_FOUND")


async def test_news_run_requires_auth(client: AsyncClient, wired: FastAPI) -> None:
    resp = await client.post("/api/v1/agents/news/run", json={"exchange": "NSE", "symbol": "INFY"})
    assert resp.status_code == 401


async def test_risk_run_combines_agents(client: AsyncClient, headers: dict[str, str]) -> None:
    resp = await client.post(
        "/api/v1/agents/risk/run",
        json={"exchange": "NSE", "symbol": "INFY", "period": "1Y"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["agent_name"] == "risk"
    assert set(body["agent_statuses"]) == {"fundamental", "technical", "news_sentiment"}
    assert body["agent_statuses"]["news_sentiment"] in ("completed", "partial")
    m = {x["name"]: x for x in body["metrics"]}
    assert m["max_drawdown_pct"]["value"] is not None
    # 10 synthetic bars: too short for VaR (30 returns) and beta (60 overlapping returns)
    assert m["var_95_1d_pct"]["value"] is None and m["beta"]["value"] is None
    assert body["drawdown_chart"]["dates"] and body["data_confidence"]["level"] in (
        "high",
        "medium",
        "low",
    )
    assert any(f["category"] == "sector" and f["general"] for f in body["risk_flags"])
    assert body["limitations"] and body["disclaimer"].endswith("Not investment advice.")


async def test_risk_run_survives_failed_inputs(
    client: AsyncClient, headers: dict[str, str], fake: FakeProvider
) -> None:
    fake.profile = RuntimeError("profile endpoint broken")
    resp = await client.post(
        "/api/v1/agents/risk/run",
        json={"exchange": "NSE", "symbol": "INFY", "period": "1Y"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["agent_name"] == "risk"
