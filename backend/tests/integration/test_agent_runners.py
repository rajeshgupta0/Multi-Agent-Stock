"""Each agent runs ON ITS OWN through its runner (app/agents/<agent>/runner.py), with the fake
provider serving SYNTHETIC fixtures (no network)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.common.runtime import AgentInputError, RunnerDeps
from app.agents.common.schemas import AgentRequest, UpstreamOutputs
from app.agents.fundamental.runner import run_fundamental_agent
from app.agents.fundamental.schemas import FundamentalOutput
from app.agents.news_sentiment.runner import run_news_agent
from app.agents.news_sentiment.schemas import NewsSentimentOutput
from app.agents.risk.runner import run_risk_agent, upstream_errors
from app.agents.risk.schemas import RiskOutput
from app.agents.technical.runner import run_technical_agent
from app.agents.technical.schemas import TechnicalOutput
from app.providers.news.registry import NewsSources
from app.providers.registry import ProviderRegistry
from tests.integration.test_agent_runs import fake  # noqa: F401 - shared fake provider fixture

pytestmark = pytest.mark.usefixtures("listings")

REQ = AgentRequest(
    company_name="Infosys", ticker="INFY", market="NSE", analysis_period="1Y", user_id="u-1"
)


@pytest.fixture
def provider_registry(fake):  # type: ignore[no-untyped-def]  # noqa: F811
    return ProviderRegistry([fake])


@pytest.fixture
def deps(db_session: AsyncSession, provider_registry: ProviderRegistry) -> RunnerDeps:
    @asynccontextmanager
    async def session() -> AsyncIterator[AsyncSession]:
        yield db_session

    return RunnerDeps(
        session_factory=session,
        registry=provider_registry,
        news_sources=NewsSources(),  # no news source configured: an explained gap
        scorer=None,
        llm_factory=lambda: None,
        now=lambda: datetime(2026, 12, 1, 12, tzinfo=UTC),
    )


async def test_fundamental_runner(deps: RunnerDeps) -> None:
    out = await run_fundamental_agent(REQ, deps=deps)
    assert isinstance(out, FundamentalOutput)
    assert out.status != "failed"
    assert out.security.symbol == "INFY" and out.security.exchange.value == "NSE"
    assert out.metric("revenue_growth_yoy") is not None


async def test_technical_runner(deps: RunnerDeps) -> None:
    out = await run_technical_agent(REQ, deps=deps)
    assert isinstance(out, TechnicalOutput)
    assert out.status != "failed"
    assert out.metrics


async def test_news_runner_reports_missing_sources(deps: RunnerDeps) -> None:
    out = await run_news_agent(REQ, deps=deps)
    assert isinstance(out, NewsSentimentOutput)
    assert out.status != "failed"
    assert out.data_gaps  # nothing configured: said so, nothing invented


async def test_risk_runner_alone_and_with_upstream(deps: RunnerDeps) -> None:
    alone = await run_risk_agent(REQ, UpstreamOutputs(), deps=deps)
    assert isinstance(alone, RiskOutput)
    assert alone.status != "failed"
    assert alone.metric("volatility_annualised") is not None

    upstream = UpstreamOutputs(
        fundamental=await run_fundamental_agent(REQ, deps=deps),
        technical=await run_technical_agent(REQ, deps=deps),
        news=await run_news_agent(REQ, deps=deps),
    )
    full = await run_risk_agent(REQ, upstream, deps=deps)
    assert full.status != "failed"


def test_upstream_errors_name_unavailable_agents() -> None:
    assert upstream_errors(UpstreamOutputs()) == {
        "fundamental": "fundamental analysis unavailable",
        "technical": "technical analysis unavailable",
        "news_sentiment": "news_sentiment analysis unavailable",
    }


async def test_unknown_ticker_is_an_input_error(deps: RunnerDeps) -> None:
    bad = REQ.model_copy(update={"ticker": "NOSUCH"})
    with pytest.raises(AgentInputError) as exc:
        await run_technical_agent(bad, deps=deps)
    assert exc.value.code == "SECURITY_NOT_FOUND"


@pytest.mark.parametrize(
    "change", [{"market": "LSE"}, {"ticker": "BAD TICKER!"}, {"analysis_period": "2Y"}]
)
def test_agent_request_validation(change: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        AgentRequest(**{**REQ.model_dump(), **change})
