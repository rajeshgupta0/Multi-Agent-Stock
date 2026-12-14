"""Shared fixtures for research-task tests: fake agents, sessions on the test transaction,
an inline task queue and helpers. Import with `from tests.research_fixtures import *`."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi import BackgroundTasks, FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.common.schemas import Finding, MetricValue, SecurityRef
from app.agents.fundamental.schemas import FundamentalOutput
from app.agents.news_sentiment.schemas import NewsSentimentOutput
from app.agents.risk.agent import RiskAgent
from app.agents.supervisor.agent import SupervisorAgent
from app.agents.supervisor.orchestrator import AgentSet, ResearchDeps, run_research
from app.agents.supervisor.queue import get_task_queue
from app.agents.technical.schemas import TechnicalOutput
from app.providers.base import CompanyProfile
from app.providers.registry import ProviderRegistry
from tests.fake_providers import FakeProvider, price_frame_from_fixture
from tests.helpers import auth_header, register_and_login
from tests.llm_helpers import FakeFinbert
from tests.news_helpers import make_sources

__all__ = [
    "NOW",
    "START",
    "FakeAgent",
    "InlineQueue",
    "agent_set",
    "agents_factory",
    "deps",
    "detail",
    "fake_provider",
    "fundamental_ok",
    "headers",
    "news_ok",
    "provider_registry",
    "queue",
    "raises",
    "session_factory",
    "start",
    "technical_ok",
]

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
START = {"exchange": "NSE", "symbol": "INFY", "period": "1Y"}


# ------------------------------------------------------------------ fakes


def _metric(name: str, value: float) -> MetricValue:
    return MetricValue(name=name, value=value, unit="%", formula=f"formula {name}")


class FakeAgent:
    """Returns a fixed output, raises, or sleeps (to exercise the timeout)."""

    def __init__(self, name: str, make: Callable[[Any], Any], *, sleep: float = 0.0) -> None:
        self.name, self.version, self.make, self.sleep = name, "test", make, sleep
        self.calls = 0

    def engines_signature(self) -> str:
        return "fake-engine"

    async def run(self, agent_input: Any) -> Any:
        self.calls += 1
        if self.sleep:
            await asyncio.sleep(self.sleep)
        return self.make(agent_input)


def _base(agent_input: Any, name: str) -> dict[str, Any]:
    return {
        "agent_name": name,
        "agent_version": "test",
        "security": SecurityRef.model_validate(agent_input.security.model_dump()),
        "analysis_period": agent_input.analysis_period,
    }


def fundamental_ok(x: Any) -> FundamentalOutput:
    return FundamentalOutput(
        **_base(x, "fundamental"),
        metrics=[_metric("roe", 21.5)],
        findings=[
            Finding(
                id="roe",
                title="Return on equity was 21.5%",
                detail="ROE = net income / average equity = 21.5%.",
                direction="positive",
                evidence=["roe", "https://fixture.test/INFY"],
                confidence="high",
            )
        ],
    )


def technical_ok(x: Any) -> TechnicalOutput:
    return TechnicalOutput(
        **_base(x, "technical"),
        metrics=[_metric("rsi_14", 72.4)],
        findings=[
            Finding(
                id="rsi_zone",
                title="RSI(14) is 72.4, in the overbought zone",
                detail="RSI(14) = 72.4.",
                direction="neutral",
                evidence=["rsi_14"],
                confidence="high",
            )
        ],
    )


def raises(_x: Any) -> Any:
    raise RuntimeError("provider exploded")


def news_ok(x: Any) -> NewsSentimentOutput:
    return NewsSentimentOutput(**_base(x, "news_sentiment"), news_available=False)


def agent_set(**overrides: FakeAgent) -> Callable[..., AgentSet]:
    def factory(llm: Any, scorer: Any) -> AgentSet:
        agents = {
            "fundamental": FakeAgent("fundamental", fundamental_ok),
            "technical": FakeAgent("technical", technical_ok),
            "news": FakeAgent("news_sentiment", news_ok),
            "risk": RiskAgent(None),
            "supervisor": SupervisorAgent(None),
        }
        agents.update(overrides)
        return AgentSet(**agents)  # type: ignore[arg-type]

    return factory


# ------------------------------------------------------------------ wiring


@pytest.fixture
def fake_provider() -> FakeProvider:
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
def provider_registry(fake_provider: FakeProvider) -> ProviderRegistry:
    return ProviderRegistry([fake_provider])


@pytest.fixture
def session_factory(db_session: AsyncSession) -> Callable[[], Any]:
    """New sessions on the test connection (savepoints), so the run is rolled back too."""

    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        session = AsyncSession(
            bind=db_session.bind, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )
        try:
            yield session
        finally:
            await session.close()

    return factory


class InlineQueue:
    name = "test"

    def __init__(self, deps: ResearchDeps | None) -> None:
        self.deps = deps
        self.submitted: list[uuid.UUID] = []

    async def submit(self, task_id: uuid.UUID, background: BackgroundTasks) -> None:
        self.submitted.append(task_id)
        if self.deps is not None:  # None = leave the task queued (idempotency tests)
            background.add_task(run_research, task_id, self.deps)

    async def depth(self) -> int | None:
        return None


@pytest.fixture
def agents_factory() -> Callable[..., AgentSet]:
    return agent_set()


@pytest.fixture
def deps(
    session_factory: Callable[[], Any],
    provider_registry: ProviderRegistry,
    agents_factory: Callable[..., AgentSet],
) -> ResearchDeps:
    return ResearchDeps(
        session_factory=session_factory,
        registry=provider_registry,
        news_sources=make_sources(),
        scorer=FakeFinbert(),
        llm_factory=lambda: None,
        agents_factory=agents_factory,
        now=lambda: NOW,
        agent_timeout=5.0,
    )


@pytest.fixture
def queue(app: FastAPI, deps: ResearchDeps) -> InlineQueue:
    q = InlineQueue(deps)
    app.dependency_overrides[get_task_queue] = lambda: q
    return q


@pytest.fixture
async def headers(client: AsyncClient, queue: InlineQueue) -> dict[str, str]:
    return auth_header(await register_and_login(client))


async def start(client: AsyncClient, headers: dict[str, str], **body: Any) -> dict[str, Any]:
    resp = await client.post("/api/v1/research", json={**START, **body}, headers=headers)
    assert resp.status_code == 202, resp.text
    data: dict[str, Any] = resp.json()
    return data


async def detail(client: AsyncClient, headers: dict[str, str], task_id: str) -> dict[str, Any]:
    resp = await client.get(f"/api/v1/research/{task_id}", headers=headers)
    assert resp.status_code == 200, resp.text
    data: dict[str, Any] = resp.json()
    return data
