"""The Supervisor proven scenario by scenario (Module 7 document), through the whole stack:
task service -> LangGraph workflow -> database.

The agent runners are FAKES injected through the AgentRegistry. A successful fake returns the
output the real agent produced from the stored, labelled INFY fixtures (tests/fixtures/
verification: real market data; tests/fixtures/news: synthetic articles). A failing fake raises
a specific error or returns a broken value. Risk is the real agent unless a test replaces it.
No network."""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.common.runtime import RunnerDeps
from app.agents.common.schemas import AgentRequest, UpstreamOutputs
from app.core.markets import Exchange
from app.models.user import User
from app.models.user_data import AgentResult, ResearchTask
from app.providers.base import ProviderNoDataError
from app.providers.registry import ProviderRegistry
from app.services import research_service, search_service
from app.supervisor.consolidate import ConsolidatedResearch
from app.supervisor.registry import AgentRegistry, default_registry
from app.supervisor.service import ResearchDeps, run_research
from app.supervisor.state import SupervisorSettings
from app.supervisor.workflow import build_workflow, run_config
from tests.e2e_support.fixture_provider import FixtureProvider
from tests.research_fixtures import *  # noqa: F403 (fixtures)

pytestmark = pytest.mark.usefixtures("listings")

AGENTS = ("fundamental", "technical", "news", "risk")
Step = Callable[[Any], Any]  # gets the recorded real output; returns the attempt's result

_recorded: dict[str, Any] = {}


def ok(real: Any) -> Any:
    return real.model_copy(deep=True)


def fail(exc: Exception) -> Step:
    def step(_real: Any) -> Any:
        raise exc

    return step


def gives(value: Any) -> Step:
    return lambda _real: value


TRANSIENT = fail(httpx.ReadTimeout("provider timeout"))


class Fakes:
    """`scripts` holds one step per attempt and agent; the last step repeats."""

    def __init__(self, sleep: float = 0.0, **scripts: list[Step]) -> None:
        self.scripts: dict[str, list[Step]] = scripts
        self.sleep = sleep
        self.calls = dict.fromkeys(AGENTS, 0)
        self.spans: dict[str, tuple[float, float]] = {}
        self.upstream: UpstreamOutputs | None = None

    def factory(self, deps: RunnerDeps, settings: SupervisorSettings) -> AgentRegistry:
        reg = default_registry(deps, settings)
        real_risk = reg.risk

        def analysis(agent: str) -> Callable[[AgentRequest], Awaitable[Any]]:
            async def run(_req: AgentRequest) -> Any:
                start = time.perf_counter()
                await asyncio.sleep(self.sleep)
                try:
                    return self._step(agent)(_recorded[agent])
                finally:
                    self.spans[agent] = (start, time.perf_counter())

            return run

        async def risk(req: AgentRequest, upstream: UpstreamOutputs) -> Any:
            self.upstream = upstream
            scripted = "risk" in self.scripts
            step = self._step("risk")
            return step(None) if scripted and step is not ok else await real_risk(req, upstream)

        reg.fundamental, reg.technical, reg.news = map(analysis, AGENTS[:3])
        reg.risk = risk
        return reg

    def _step(self, agent: str) -> Step:
        steps = self.scripts.get(agent, [ok])
        self.calls[agent] += 1
        step: Step = steps[min(self.calls[agent], len(steps)) - 1]
        return step


# Replaces the synthetic provider of research_fixtures; the name must stay the same.
@pytest.fixture  # type: ignore[no-redef]
def provider_registry() -> ProviderRegistry:
    return ProviderRegistry([FixtureProvider()])


def runner_deps(deps: ResearchDeps) -> RunnerDeps:
    return RunnerDeps(
        session_factory=deps.session_factory,
        registry=deps.registry,
        news_sources=deps.news_sources,
        scorer=deps.scorer,
        llm_factory=deps.llm_factory,
        now=deps.now,
    )


@pytest.fixture
async def recorded(deps: ResearchDeps) -> dict[str, Any]:
    """The real agents' outputs on the stored INFY fixtures, produced once."""
    if not _recorded:
        reg = default_registry(runner_deps(deps))
        req = AgentRequest(
            company_name="Infosys Limited",
            ticker="INFY",
            market="NSE",
            analysis_period="1Y",
            user_id="recording",
        )
        for agent in AGENTS[:3]:
            _recorded[agent] = await getattr(reg, agent)(req)
    return _recorded


Run = Callable[..., Awaitable[tuple[ResearchTask, ConsolidatedResearch, list[AgentResult]]]]


@pytest.fixture
async def run(deps: ResearchDeps, recorded: dict[str, Any], db_session: AsyncSession) -> Run:
    async def go(fakes: Fakes, **settings: Any) -> Any:
        user = User(email=f"{uuid.uuid4().hex}@example.com", password_hash="x", full_name="Test")
        db_session.add(user)
        await db_session.commit()
        security = await search_service.get_security(db_session, "INFY", Exchange.NSE)
        assert security is not None
        task, _ = await research_service.create_task(db_session, user.user_id, security, "1Y", None)
        deps.agents_factory = fakes.factory
        deps.settings = SupervisorSettings(
            **{"agent_timeout_seconds": 20.0, "backoff_seconds": (), **settings}
        )
        await run_research(task.task_id, deps)
        await db_session.refresh(task)
        runs = await research_service.agent_runs(db_session, user.user_id, task.task_id)
        return task, ConsolidatedResearch.model_validate(task.supervisor_output), runs

    return go


def attempts(runs: list[AgentResult], agent: str) -> list[str]:
    name = "news_sentiment" if agent == "news" else agent
    return [r.status for r in runs if r.agent_name == name]


# ------------------------------------------------------------------ the document's scenarios


async def test_all_four_agents_succeed(run: Run) -> None:
    task, doc, _ = await run(Fakes())
    assert task.status == doc.overall_status == "completed"
    assert set(doc.outputs()) == set(AGENTS)
    assert doc.retry_count == dict.fromkeys(AGENTS, 0)
    assert doc.agent_errors == {} and doc.unavailable_sections == []
    # the fakes really carry the stored INFY data
    assert doc.currency == "INR" and doc.technical is not None
    assert next(m.value for m in doc.technical.metrics if m.name == "rsi_14") is not None


async def test_news_fails_once_then_succeeds(run: Run) -> None:
    fakes = Fakes(news=[TRANSIENT, ok])
    task, doc, runs = await run(fakes)
    assert task.status == "completed" and doc.news is not None
    assert doc.retry_count == {"fundamental": 0, "technical": 0, "news": 1, "risk": 0}
    assert fakes.calls == {"fundamental": 1, "technical": 1, "news": 2, "risk": 1}
    # the history of the failed attempt is kept, in the result and in the audit table
    assert [(e.kind, e.attempt) for e in doc.agent_errors["news"]] == [("transient", 1)]
    assert len(attempts(runs, "news")) == 2


async def test_news_fails_repeatedly(run: Run) -> None:
    fakes = Fakes(news=[TRANSIENT])
    task, doc, _ = await run(fakes)
    assert fakes.calls["news"] == 3  # the first attempt + MAX_RETRIES
    assert task.status == doc.overall_status == "partial"
    assert doc.agent_status["news"] == "unavailable" and doc.news is None
    # Risk still ran, was told there is no news, and says so itself
    assert fakes.upstream is not None and fakes.upstream.news is None
    assert doc.risk is not None
    [gap] = [m for m in doc.risk.missing_or_outdated if m.id == "unavailable_news_sentiment"]
    assert gap.kind == "unavailable" and "News analysis unavailable" in gap.detail


async def test_empty_output_is_detected_and_retried_at_most_once(run: Run) -> None:
    fakes = Fakes(technical=[gives({})])
    task, doc, _ = await run(fakes)
    assert fakes.calls["technical"] == 2
    assert [e.kind for e in doc.agent_errors["technical"]] == ["empty_output"] * 2
    assert doc.agent_status["technical"] == "unavailable" and task.status == "partial"


async def test_invalid_structure_is_rejected_and_never_stored_as_completed(run: Run) -> None:
    broken = {"agent_name": "fundamental", "metrics": "not a list"}
    fakes = Fakes(fundamental=[gives(broken)])
    task, doc, runs = await run(fakes)
    assert fakes.calls["fundamental"] == 2
    assert {e.kind for e in doc.agent_errors["fundamental"]} == {"invalid_output"}
    assert attempts(runs, "fundamental") == ["failed", "failed"]
    assert all(r.output is None for r in runs if r.agent_name == "fundamental")
    assert "fundamental" not in task.agent_outputs and doc.fundamental is None


async def test_different_findings_are_recorded_side_by_side(run: Run) -> None:
    def upward(real: Any) -> Any:
        return real.model_copy(deep=True, update={"trend": "upward"})

    def declining(real: Any) -> Any:
        out = ok(real)
        rows = [r for r in out.history if r.metric in ("operating_margin", "net_margin")]
        assert rows
        for r in rows:
            r.direction = "declining"
        return out

    _, doc, _ = await run(Fakes(technical=[upward], fundamental=[declining]))
    found = [c for c in doc.conflicts if c.topic == "trend_vs_profitability"]
    assert len(found) == 1
    c = found[0]
    assert c.type == "divergent_signals"
    assert (c.finding_a.agent, c.finding_b.agent) == ("technical", "fundamental")
    assert "upward" in c.finding_a.statement and "declining" in c.finding_b.statement
    # both agents' own results are untouched: nothing was resolved in favour of one side
    assert doc.technical is not None and doc.technical.trend == "upward"
    assert doc.fundamental is not None and doc.overall_status == "completed"


async def test_one_agent_without_data_is_not_retried(run: Run) -> None:
    fakes = Fakes(fundamental=[fail(ProviderNoDataError("yfinance", "no statements"))])
    task, doc, _ = await run(fakes)
    assert fakes.calls == {"fundamental": 1, "technical": 1, "news": 1, "risk": 1}
    assert [e.kind for e in doc.agent_errors["fundamental"]] == ["data_unavailable"]
    assert task.status == "partial"
    assert set(doc.outputs()) == {"technical", "news", "risk"}


# ------------------------------------------------------------------ beyond the table


@pytest.mark.parametrize(("ticker", "market"), [("NOPE", "NSE"), ("INFY", "LSE")])
async def test_invalid_ticker_or_market_fails_before_any_agent(
    deps: ResearchDeps, recorded: dict[str, Any], ticker: str, market: str
) -> None:
    fakes = Fakes()
    graph = build_workflow(fakes.factory(runner_deps(deps), deps.settings))
    seen: list[str] = []
    final: dict[str, Any] = {}
    async for chunk in graph.astream(
        {"user_id": "u", "ticker": ticker, "market": market, "analysis_period": "1Y"},
        run_config("t"),
        stream_mode="updates",
    ):
        for node, changed in chunk.items():
            seen.append(node)
            final = changed.get("final_data") or final
    assert seen == ["understand_request"]
    assert sum(fakes.calls.values()) == 0
    assert final["overall_status"] == "failed" and final["reason"]


async def test_risk_agent_is_retried_on_its_own(run: Run) -> None:
    fakes = Fakes(risk=[TRANSIENT, ok])
    task, doc, _ = await run(fakes)
    assert fakes.calls == {"fundamental": 1, "technical": 1, "news": 1, "risk": 2}
    assert task.status == "completed" and doc.retry_count["risk"] == 1


async def test_analysis_agents_overlap_in_time_and_risk_runs_last(run: Run) -> None:
    fakes = Fakes(sleep=0.3)
    _, _, runs = await run(fakes)
    starts, ends = zip(*fakes.spans.values(), strict=True)
    assert len(fakes.spans) == 3 and max(starts) < min(ends)
    # the audit rows show the same: Risk started after the last of the three finished
    by_name = {r.agent_name: r for r in runs}
    others = [r.finished_at for n, r in by_name.items() if n != "risk"]
    assert all(t is not None and by_name["risk"].started_at >= t for t in others)


async def test_worst_case_stays_within_the_recursion_limit(run: Run) -> None:
    """Every agent fails on every attempt, with the most retries the settings allow. Reaching
    the limit would raise GraphRecursionError and end as 'internal error'."""
    fakes = Fakes(
        fundamental=[TRANSIENT], technical=[TRANSIENT], news=[TRANSIENT], risk=[TRANSIENT]
    )
    task, doc, _ = await run(fakes, max_retries=5)
    assert fakes.calls == dict.fromkeys(AGENTS, 6)
    assert task.status == doc.overall_status == "failed"
    assert task.error is not None and task.error.startswith("No agent produced results")


async def test_failed_agents_leave_nulls_and_no_invented_values(run: Run) -> None:
    fakes = Fakes(fundamental=[TRANSIENT], news=[gives(None)])
    task, doc, _ = await run(fakes)
    raw = task.supervisor_output
    assert raw is not None and raw["fundamental"] is None and raw["news"] is None
    assert set(task.agent_outputs) == {"technical", "risk"}
    reasons = {u.agent: u.reason for u in doc.unavailable_sections}
    assert set(reasons) == {"fundamental", "news"} and all(reasons.values())
    # what did succeed is passed on exactly as the agent returned it
    assert raw["technical"] == _recorded["technical"].model_dump(mode="json")
    # Risk falls back to the stored statements, says so, and shows evidence for what it found
    assert doc.risk is not None and doc.risk.financial_risks
    [gap] = [m for m in doc.risk.missing_or_outdated if m.id == "unavailable_fundamental"]
    assert "assessed from the stored financial statements only" in gap.detail
    for r in doc.risk.financial_risks:
        assert r.reason and (r.status != "identified" or r.evidence)
