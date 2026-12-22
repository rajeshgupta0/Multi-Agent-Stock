"""When something is down or missing the API answers with a clear message, never a crash."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core.config import Settings
from app.db.session import get_db
from app.models.user import User
from app.models.user_data import ResearchReport, ResearchTask, SavedStock
from app.providers.base import ProviderUnavailableError
from tests.fake_providers import FakeProvider
from tests.helpers import DEFAULT_PASSWORD, assert_error
from tests.research_fixtures import *  # noqa: F403 (fixtures)
from tests.research_fixtures import start

pytestmark = pytest.mark.usefixtures("listings")


async def test_no_response_may_be_cached_by_a_shared_cache(client: AsyncClient) -> None:
    for path in ("/api/v1/health", "/api/v1/research", "/api/v1/nothing"):
        assert "no-store" in (await client.get(path)).headers["cache-control"], path


async def test_invalid_ticker(client: AsyncClient, headers: dict[str, str]) -> None:
    r = await client.get("/api/v1/securities/NSE/NOSUCH/prices", headers=headers)
    error = assert_error(r, 404, "SECURITY_NOT_FOUND")
    assert "NOSUCH" in error["message"]


@pytest.mark.parametrize(
    ("reason", "code", "text"),
    [
        ("HTTP 503", "PROVIDER_UNAVAILABLE", "unavailable right now"),
        ("timeout", "PROVIDER_UNAVAILABLE", "unavailable right now"),
        ("network error: ConnectError", "PROVIDER_UNAVAILABLE", "unavailable right now"),
        ("HTTP 429", "PROVIDER_BUSY", "busy"),
        ("history failed: YFRateLimitError", "PROVIDER_BUSY", "busy"),
    ],
)
async def test_provider_down(
    client: AsyncClient,
    headers: dict[str, str],
    fake_provider: FakeProvider,
    monkeypatch: pytest.MonkeyPatch,
    reason: str,
    code: str,
    text: str,
) -> None:
    async def down(*_a: Any, **_k: Any) -> Any:
        raise ProviderUnavailableError("yfinance", reason)

    monkeypatch.setattr(fake_provider, "get_price_history", down)
    r = await client.get("/api/v1/securities/NSE/INFY/prices", headers=headers)
    error = assert_error(r, 503, code)
    assert text in error["message"] and reason not in error["message"]
    assert int(r.headers["Retry-After"]) > 0


async def test_missing_financial_data_is_explained(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    """The test provider has no statements: 200 with a reason, and no invented values."""
    r = await client.get(
        "/api/v1/securities/NSE/INFY/financials?statement=balance", headers=headers
    )
    assert r.status_code == 200, r.text
    assert r.json()["available"] is False and "balance sheet" in r.json()["reason"]


@pytest.fixture
async def database_down(app: FastAPI) -> AsyncIterator[None]:
    """Sessions that point at a port where nothing listens."""
    engine = create_async_engine("postgresql+asyncpg://x:y@127.0.0.1:9/none")

    async def broken() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(engine) as session:
            yield session

    app.dependency_overrides[get_db] = broken
    yield
    await engine.dispose()


async def test_database_down(
    app: FastAPI, client: AsyncClient, headers: dict[str, str], database_down: None
) -> None:
    health = await client.get("/api/v1/health")
    assert health.status_code == 200
    assert health.json()["status"] == "degraded" and health.json()["db"] == "down"
    r = await client.get("/api/v1/watchlist", headers=headers)
    error = assert_error(r, 503, "DATABASE_UNAVAILABLE")
    assert "database" in error["message"] and "127.0.0.1" not in r.text
    login = {"email": "alice@example.com", "password": DEFAULT_PASSWORD}
    assert_error(await client.post("/api/v1/auth/login", json=login), 503, "DATABASE_UNAVAILABLE")


async def test_account_deletion_removes_everything_the_user_owns(
    client: AsyncClient, headers: dict[str, str], db_session: AsyncSession
) -> None:
    await start(client, headers)
    item = {"exchange": "NSE", "symbol": "TCS"}
    await client.post("/api/v1/watchlist", headers=headers, json=item)

    async def remove(password: str) -> httpx.Response:
        return await client.request(
            "DELETE", "/api/v1/auth/me", headers=headers, json={"password": password}
        )

    assert_error(await remove("wrong-password-1"), 400, "INVALID_CURRENT_PASSWORD")
    assert (await remove(DEFAULT_PASSWORD)).status_code == 204
    for model in (User, ResearchTask, ResearchReport, SavedStock):
        assert (await db_session.execute(select(func.count()).select_from(model))).scalar() == 0
    assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 401


async def test_cookie_endpoints_refuse_other_origins(client: AsyncClient) -> None:
    for path in ("refresh", "logout"):
        r = await client.post(f"/api/v1/auth/{path}", headers={"Origin": "https://evil.example"})
        assert_error(r, 403, "ORIGIN_NOT_ALLOWED")


def test_cross_site_cookie_needs_https() -> None:
    secret = "x" * 40
    with pytest.raises(ValueError, match="COOKIE_SECURE"):
        Settings(JWT_SECRET=secret, COOKIE_SAMESITE="none", COOKIE_SECURE=False)  # type: ignore[arg-type]
    assert Settings(JWT_SECRET=secret, ENVIRONMENT="production").sentiment_engine == "llm"  # type: ignore[arg-type]
