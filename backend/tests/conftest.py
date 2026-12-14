"""Test configuration.

* Uses a separate database: TEST_DATABASE_URL, or DATABASE_URL with `_test` appended to the
  database name. It is dropped, recreated and migrated (alembic upgrade head) once per session.
* Each test runs inside an outer transaction that is rolled back afterwards; application
  commits become savepoint releases, so tests never see each other's data.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

from sqlalchemy.engine import make_url

# ---- Environment must be prepared before the app (and its settings) is imported. ----------
_DEFAULT_DB_URL = "postgresql+asyncpg://stocksage:stocksage@localhost:5432/stocksage"


def _resolve_test_db_url() -> str:
    explicit = os.environ.get("TEST_DATABASE_URL")
    if explicit:
        return explicit
    base = make_url(os.environ.get("DATABASE_URL", _DEFAULT_DB_URL))
    name = base.database or "stocksage"
    return base.set(database=f"{name}_test").render_as_string(hide_password=False)


TEST_DATABASE_URL = _resolve_test_db_url()
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["ENVIRONMENT"] = "test"
os.environ["JWT_SECRET"] = "test-only-jwt-secret-0123456789abcdef-not-for-prod"
os.environ["COOKIE_SECURE"] = "true"  # the test client talks https://
os.environ["LOG_JSON"] = "false"
os.environ["LOG_LEVEL"] = "WARNING"
os.environ["REPORT_CHARTS_ENABLED"] = "false"  # kaleido needs Chrome; chart tests opt in

import asyncpg  # noqa: E402
import httpx  # noqa: E402
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

from app.core.config import Settings, get_settings  # noqa: E402
from app.core.rate_limit import get_rate_limiter  # noqa: E402
from app.db.session import get_db  # noqa: E402
from app.main import create_app  # noqa: E402
from app.providers.circuit import reset_breakers  # noqa: E402
from app.providers.registry import ProviderRegistry, get_provider_registry  # noqa: E402
from app.services.listings import discover_listing_files, upsert_listing  # noqa: E402
from tests.provider_helpers import Handler, make_fmp_registry  # noqa: E402

BACKEND_DIR = Path(__file__).resolve().parents[1]
LISTINGS_FIXTURE_DIR = BACKEND_DIR / "tests" / "fixtures" / "listings"


async def _recreate_database(url: str) -> None:
    target = make_url(url)
    admin_dsn = target.set(drivername="postgresql", database="postgres").render_as_string(
        hide_password=False
    )
    db_name = target.database
    assert db_name and db_name.endswith("_test"), f"refusing to drop non-test database {db_name!r}"
    conn = await asyncpg.connect(admin_dsn)
    try:
        await conn.execute(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')
        await conn.execute(f'CREATE DATABASE "{db_name}"')
    finally:
        await conn.close()


@pytest.fixture(scope="session", autouse=True)
def _test_database() -> Iterator[None]:
    """Create a clean test database and run every migration (sync: alembic runs its own loop)."""
    asyncio.run(_recreate_database(TEST_DATABASE_URL))
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.attributes["db_url"] = TEST_DATABASE_URL
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head")
    yield


@pytest.fixture
def settings() -> Settings:
    return get_settings()


@pytest_asyncio.fixture
async def db_engine() -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def db_session(db_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    async with db_engine.connect() as conn:
        outer = await conn.begin()
        session = AsyncSession(
            bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )
        try:
            yield session
        finally:
            await session.close()
            await outer.rollback()


@pytest.fixture
def provider_handler() -> Handler:
    """HTTP handler behind the test provider (FMP over httpx.MockTransport). Default: the
    provider answers with no matches. Override this fixture in a test module to change it.
    Tests never reach the network."""
    return lambda request: httpx.Response(200, json=[])


@pytest.fixture
def provider_registry(provider_handler: Handler) -> ProviderRegistry:
    return make_fmp_registry(provider_handler)


@pytest_asyncio.fixture
async def listings(db_session: AsyncSession) -> int:
    """Load the labelled listing-file excerpts in tests/fixtures/listings."""
    total = 0
    for listing in discover_listing_files(LISTINGS_FIXTURE_DIR):
        total += await upsert_listing(db_session, listing)
    await db_session.commit()
    return total


@pytest_asyncio.fixture
async def app(
    db_session: AsyncSession, provider_registry: ProviderRegistry
) -> AsyncIterator[FastAPI]:
    application = create_app()

    async def _override_get_db() -> AsyncIterator[AsyncSession]:
        yield db_session

    application.dependency_overrides[get_db] = _override_get_db
    application.dependency_overrides[get_provider_registry] = lambda: provider_registry
    await get_rate_limiter().reset()
    reset_breakers()
    yield application
    await get_rate_limiter().reset()
    reset_breakers()


@pytest_asyncio.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as c:
        yield c
