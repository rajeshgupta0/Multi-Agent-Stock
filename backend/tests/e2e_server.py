"""TEST-ONLY API server for the Playwright end-to-end suite.

    python -m tests.e2e_server            # API on http://127.0.0.1:8100

- Uses its own database (DATABASE_URL with "_e2e" appended), dropped, recreated and migrated
  on every start, then loaded with the labelled listing excerpts in tests/fixtures/listings.
- Market data comes from tests.e2e_support.fixture_provider (the real verification fixtures:
  INFY on NSE, AAPL on Nasdaq); no network calls. No news sources, no LLM, no FinBERT, so
  those parts show their documented "not available" states.
- Relaxed rate limits (many accounts register from one IP during a run).
- LIVE_TESTS=1 keeps the real data providers and report charts instead (network needed).
Never use this for anything but tests.
"""

from __future__ import annotations

import asyncio
import os

from sqlalchemy.engine import make_url

LIVE = os.environ.get("LIVE_TESTS") == "1"
PORT = int(os.environ.get("E2E_API_PORT", "8100"))
FRONTEND = os.environ.get("E2E_FRONTEND_ORIGIN", "http://127.0.0.1:5180")

_base = make_url(
    os.environ.get(
        "DATABASE_URL", "postgresql+asyncpg://stocksage:stocksage@localhost:5432/stocksage"
    )
)
E2E_DB_URL = os.environ.get("E2E_DATABASE_URL") or _base.set(
    database=f"{_base.database or 'stocksage'}_e2e"
).render_as_string(hide_password=False)

os.environ.update(
    {
        "DATABASE_URL": E2E_DB_URL,
        "ENVIRONMENT": "test",
        "JWT_SECRET": os.environ.get(
            "E2E_JWT_SECRET", "e2e-only-jwt-secret-0123456789abcdef-not-for-prod"
        ),
        "COOKIE_SECURE": "false",
        "FRONTEND_ORIGIN": FRONTEND,
        "LLM_API_KEY": "",
        "REDIS_URL": "",
        "REPORT_CHARTS_ENABLED": os.environ.get(
            "REPORT_CHARTS_ENABLED", "true" if LIVE else "false"
        ),
        "AUTH_RATE_LIMIT_PER_MINUTE": "1000",
        "AUTH_RATE_LIMIT_PER_IP_PER_MINUTE": "1000",
        "SEARCH_RATE_LIMIT_PER_MINUTE": "1000",
        "RESEARCH_RATE_LIMIT_PER_HOUR": "1000",
        "LOG_JSON": "false",
    }
)
if not LIVE:
    os.environ.update(
        {
            "FMP_API_KEY": "",
            "NEWSAPI_KEY": "",
            "FINNHUB_API_KEY": "",
            "SEC_USER_AGENT": "",
            "FINBERT_ENABLED": "false",
            "NEWS_GDELT_ENABLED": "false",
            "NEWS_YFINANCE_FALLBACK": "false",
        }
    )

import uvicorn  # noqa: E402

import app.providers.news.registry as news_registry  # noqa: E402
import app.providers.registry as market_registry  # noqa: E402
from app.providers.news.registry import NewsSources  # noqa: E402
from tests.e2e_support.fixture_provider import FixtureProvider  # noqa: E402


def _fixture_registry(*_: object) -> market_registry.ProviderRegistry:
    return market_registry.ProviderRegistry([FixtureProvider()])


def _no_news(*_: object) -> NewsSources:
    return NewsSources()


# Patched before first use, so FastAPI dependencies and background tasks both get them.
if not LIVE:
    market_registry.build_registry = _fixture_registry  # type: ignore[assignment]
    news_registry.build_news_sources = _no_news  # type: ignore[assignment]


async def prepare_database() -> None:
    from pathlib import Path

    import asyncpg
    from alembic import command
    from alembic.config import Config

    from app.db.session import get_sessionmaker
    from app.services.listings import discover_listing_files, upsert_listing

    target = make_url(E2E_DB_URL)
    assert target.database and target.database.endswith("_e2e"), "refusing a non-e2e database"
    admin = target.set(drivername="postgresql", database="postgres").render_as_string(
        hide_password=False
    )
    conn = await asyncpg.connect(admin)
    try:
        await conn.execute(f'DROP DATABASE IF EXISTS "{target.database}" WITH (FORCE)')
        await conn.execute(f'CREATE DATABASE "{target.database}"')
    finally:
        await conn.close()

    backend = Path(__file__).resolve().parents[1]  # noqa: ASYNC240 - one-off startup path
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "migrations"))
    cfg.attributes["db_url"] = E2E_DB_URL
    cfg.attributes["configure_logger"] = False
    await asyncio.to_thread(command.upgrade, cfg, "head")

    async with get_sessionmaker()() as session:
        for listing in discover_listing_files(backend / "tests" / "fixtures" / "listings"):
            await upsert_listing(session, listing)
        await session.commit()


def main() -> None:
    asyncio.run(prepare_database())
    from app.db.session import get_engine, get_sessionmaker

    get_engine.cache_clear()  # the engine above belonged to the setup event loop
    get_sessionmaker.cache_clear()
    from app.main import create_app

    uvicorn.run(create_app(), host="127.0.0.1", port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
