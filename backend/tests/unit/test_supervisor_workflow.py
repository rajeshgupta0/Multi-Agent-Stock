"""The LangGraph workflow with fake agent runners: parallel fan-out, join, bounded retries,
unavailable agents, Risk after the others, conflicts and the consolidated status. No network."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.agents.common.schemas import AgentRequest, UpstreamOutputs
from app.agents.risk.agent import RiskAgent
from app.providers.base import ProviderNoDataError
from app.supervisor.consolidate import ConsolidatedResearch
from app.supervisor.registry import AgentRegistry, UnresolvedCompanyError
from app.supervisor.state import SupervisorSettings
from app.supervisor.workflow import (
    RECURSION_LIMIT,
    build_workflow,
    mermaid,
    open_checkpointer,
    run_config,
)
from tests.unit.test_risk import fundamental, risk_input
from tests.unit.test_supervisor_foundation import news_output, technical_output

TECHNICAL = technical_output()
RISK = asyncio.run(RiskAgent(None).run(risk_input()))
SECURITY = {
    "security_id": "s-1",
    "symbol": "INFY",
    "name": "Infosys Limited",
    "exchange": "NSE",
    "currency": "INR",
    "provider_symbol": "INFY.NS",
}


def explode(exc: Exception) -> Callable[[], Any]:
    def f() -> Any:
        raise exc

    return f


class Fakes:
    """Each agent plays a script: one entry per attempt, the last entry repeats."""

    def __init__(self, **scripts: list[Callable[[], Any]]) -> None:
        self.scripts: dict[str, Any] = {
            "fundamental": [fundamental],
            "technical": [lambda: TECHNICAL],
            "news": [news_output],
            "risk": [lambda: RISK],
        } | scripts
        self.calls: dict[str, int] = dict.fromkeys(self.scripts, 0)
        self.upstream: list[UpstreamOutputs] = []
        self.requests: list[AgentRequest] = []
        self.sleeps: list[float] = []
        self.active = self.max_active = 0
        self.report_error: Exception | None = None
        self.reported: list[dict[str, Any]] = []

    async def _run(self, agent: str, req: AgentRequest) -> Any:
        self.requests.append(req)
        script = self.scripts[agent]
        step = script[min(self.calls[agent], len(script) - 1)]
        self.calls[agent] += 1
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            await asyncio.sleep(0.01)
            out = step()
            return await out if asyncio.iscoroutine(out) else out
        finally:
            self.active -= 1

    async def _report(self, final_data: dict[str, Any]) -> dict[str, Any]:
        assert self.active == 0 and self.calls["risk"] >= 1  # every analysis is finished
        self.reported.append(final_data)
        if self.report_error:
            raise self.report_error
        return {"status": "generated", "error": None, "report_id": "r-1"}

    def registry(self, **settings: Any) -> AgentRegistry:
        async def risk(req: AgentRequest, upstream: UpstreamOutputs) -> Any:
            self.upstream.append(upstream)
            assert self.active == 0  # the analysis agents are finished
            return await self._run("risk", req)

        async def resolve(ticker: str, name: str, market: str) -> dict[str, Any]:
            if ticker != "INFY":
                raise UnresolvedCompanyError(f"No listed security {ticker} found on {market}")
            return SECURITY

        async def sleep(seconds: float) -> None:
            self.sleeps.append(seconds)

        return AgentRegistry(
            fundamental=lambda r: self._run("fundamental", r),
            technical=lambda r: self._run("technical", r),
            news=lambda r: self._run("news", r),
            risk=risk,
            resolve=resolve,
            report=self._report,
            settings=SupervisorSettings(**{"agent_timeout_seconds": 5.0, **settings}),
            sleep=sleep,
        )


async def run(
    fakes: Fakes, request: dict[str, Any] | None = None, **settings: Any
) -> tuple[dict[str, Any], ConsolidatedResearch]:
    state = await build_workflow(fakes.registry(**settings)).ainvoke(
        {
            "task_id": "t-1",
            "user_id": "u-1",
            "company_name": "Infosys",
            "ticker": "INFY",
            "market": "NSE",
            "analysis_period": "1Y",
            **(request or {}),
        },
        run_config("t-1"),
    )
    return state, ConsolidatedResearch.model_validate(state["final_data"])


# ------------------------------------------------------------------ happy path


async def test_all_agents_valid_is_completed() -> None:
    fakes = Fakes()
    state, doc = await run(fakes)
    assert doc.overall_status == "completed"
    assert set(state["agent_status"].values()) == {"completed"}
    assert fakes.calls == {"fundamental": 1, "technical": 1, "news": 1, "risk": 1}
    assert fakes.max_active == 3  # the three ran at the same time
    up = fakes.upstream[0]
    assert up.fundamental and up.technical and up.news
    assert (doc.company, doc.ticker, doc.market, doc.currency) == (
        "Infosys Limited",
        "INFY",
        "NSE",
        "INR",
    )
    assert all(doc.outputs()) and doc.unavailable_sections == []
    assert all(p.retrieved_at for p in doc.provenance)
    assert fakes.requests[0].user_id == "u-1"
    # hand-off only: no report text (rule 14)
    assert not {"executive_summary", "summary_text", "report"} & set(state["final_data"])


async def test_report_is_generated_after_consolidation() -> None:
    fakes = Fakes()
    state, doc = await run(fakes)
    [handed_over] = fakes.reported
    assert handed_over["overall_status"] == "completed" and handed_over["user_id"] == "u-1"
    assert ConsolidatedResearch.model_validate(handed_over) == doc
    assert state["report_result"]["status"] == "generated"


async def test_report_failure_keeps_the_analysis_results() -> None:
    fakes = Fakes()
    fakes.report_error = RuntimeError("boom api_key=sk-secret")
    state, doc = await run(fakes)
    assert state["report_result"] == {
        "status": "failed",
        "error": "RuntimeError",
        "report_id": None,
    }
    assert doc.overall_status == "completed" and len(doc.outputs()) == 4


# ------------------------------------------------------------------ retries


async def test_transient_failure_is_retried_and_only_that_agent_reruns() -> None:
    fakes = Fakes(news=[explode(httpx.ConnectError("refused")), news_output])
    state, doc = await run(fakes)
    assert fakes.calls == {"fundamental": 1, "technical": 1, "news": 2, "risk": 1}
    assert doc.overall_status == "completed" and doc.retry_count["news"] == 1
    assert [e.kind for e in doc.agent_errors["news"]] == ["transient"]  # kept for the record
    assert fakes.sleeps == [1.0]
    assert state["validation"]["news"]["valid"] is True


async def test_retry_limit_then_unavailable_and_risk_gets_none() -> None:
    fakes = Fakes(news=[explode(httpx.ReadTimeout("slow"))])
    state, doc = await run(fakes)
    assert fakes.calls["news"] == 3 and fakes.sleeps == [1.0, 3.0]
    assert doc.overall_status == "partial"
    assert doc.agent_status["news"] == "unavailable" and doc.news is None
    assert fakes.upstream[0].news is None and fakes.upstream[0].technical is not None
    assert any(w.startswith("News analysis unavailable after 3 attempts:") for w in doc.warnings)
    assert "comparison not possible: news unavailable" in doc.warnings
    assert not any("news" in c.agents for c in doc.conflicts)
    [section] = doc.unavailable_sections
    assert section.agent == "news" and "timed out" in section.reason
    assert [e["attempt"] for e in state["errors"]["news"]] == [1, 2, 3]


async def test_timeout_is_a_retryable_failure() -> None:
    fakes = Fakes(technical=[lambda: asyncio.sleep(5)])
    _, doc = await run(fakes, agent_timeout_seconds=0.05)
    assert fakes.calls["technical"] == 3
    assert doc.agent_status["technical"] == "unavailable"
    assert "timed out" in doc.unavailable_sections[0].reason


@pytest.mark.parametrize("bad", [None, {"status": "completed"}, "not an object"])
async def test_empty_or_invalid_output_is_retried_once(bad: Any) -> None:
    fakes = Fakes(fundamental=[lambda: bad])
    _, doc = await run(fakes)
    assert fakes.calls["fundamental"] == 2
    assert doc.overall_status == "partial" and doc.fundamental is None


async def test_invalid_then_empty_output_shares_one_retry() -> None:
    fakes = Fakes(fundamental=[lambda: "bad", lambda: None, fundamental])
    await run(fakes)
    assert fakes.calls["fundamental"] == 2


@pytest.mark.parametrize("exc", [ProviderNoDataError("yfinance", "no data"), KeyError("bug")])
async def test_non_retryable_failure_is_not_retried(exc: Exception) -> None:
    fakes = Fakes(fundamental=[explode(exc)])
    _, doc = await run(fakes)
    assert fakes.calls["fundamental"] == 1 and fakes.sleeps == []
    assert doc.agent_status["fundamental"] == "unavailable"
    assert any("after 1 attempt:" in w for w in doc.warnings)


async def test_non_retryable_failure_waits_for_the_other_agents_retry() -> None:
    fakes = Fakes(
        fundamental=[explode(KeyError("bug"))],
        technical=[explode(httpx.ConnectError("x")), lambda: TECHNICAL],
    )
    _, doc = await run(fakes)
    assert fakes.calls == {"fundamental": 1, "technical": 2, "news": 1, "risk": 1}
    assert doc.agent_status["fundamental"] == "unavailable"
    assert doc.agent_status["technical"] == "completed"


async def test_risk_has_its_own_bounded_retry() -> None:
    fakes = Fakes(risk=[explode(httpx.ConnectError("x")), lambda: RISK])
    _, doc = await run(fakes)
    assert doc.overall_status == "completed" and doc.retry_count["risk"] == 1

    fakes = Fakes(risk=[explode(httpx.ConnectError("x"))])
    _, doc = await run(fakes)
    assert fakes.calls["risk"] == 3 and fakes.calls["news"] == 1
    assert doc.overall_status == "partial" and doc.agent_status["risk"] == "unavailable"
    assert any(w.startswith("Risk analysis unavailable after 3 attempts") for w in doc.warnings)


async def test_everything_failing_ends_as_failed_within_the_recursion_limit() -> None:
    boom = [explode(httpx.ConnectError("x"))]
    fakes = Fakes(fundamental=boom, technical=boom, news=boom, risk=boom)
    _, doc = await run(fakes, max_retries=5)  # the largest value the settings allow
    assert doc.overall_status == "failed" and doc.outputs() == {}
    assert set(fakes.calls.values()) == {6}
    assert RECURSION_LIMIT >= 22


async def test_errors_never_leak_secrets_or_traces() -> None:
    fakes = Fakes(news=[explode(RuntimeError("bad api_key=sk-abcdefghijkl\nTraceback: x"))])
    state, _ = await run(fakes)
    text = str(state["final_data"])
    assert "sk-abcdefghijkl" not in text and "Traceback" not in text


# ------------------------------------------------------------------ request handling


async def test_only_requested_agents_run() -> None:
    fakes = Fakes()
    state, doc = await run(fakes, {"requested_agents": ["technical"]})
    assert fakes.calls == {"fundamental": 0, "technical": 1, "news": 0, "risk": 0}
    assert state["agent_status"]["news"] == "skipped"
    assert doc.overall_status == "completed"
    assert {u.reason for u in doc.unavailable_sections} == {"not requested"}
    assert not any("comparison not possible" in w for w in doc.warnings)


async def test_risk_alone_runs_with_no_upstream() -> None:
    fakes = Fakes()
    await run(fakes, {"requested_agents": ["risk"]})
    assert fakes.calls["risk"] == 1 and fakes.upstream[0].fundamental is None


@pytest.mark.parametrize("request_", [{"ticker": "NOPE"}, {"market": "LSE"}])
async def test_unresolved_company_ends_without_running_agents(request_: dict[str, str]) -> None:
    fakes = Fakes()
    _, doc = await run(fakes, request_)
    assert sum(fakes.calls.values()) == 0
    assert doc.overall_status == "failed" and doc.currency is None
    assert doc.reason and "could not be identified" in doc.reason


async def test_partial_output_adds_its_warning_once_even_after_a_retry_round() -> None:
    partial = fundamental()
    partial.status = "partial"
    fakes = Fakes(
        fundamental=[lambda: partial], news=[explode(httpx.ConnectError("x")), news_output]
    )
    _, doc = await run(fakes)
    assert doc.overall_status == "completed"
    assert len([w for w in doc.warnings if w.startswith("fundamental output is partial")]) == 1


# ------------------------------------------------------------------ graph


async def test_stream_reports_running_and_retrying_live() -> None:
    fakes = Fakes(news=[explode(httpx.ConnectError("x")), news_output])
    graph: Any = build_workflow(fakes.registry())
    events: list[str] = []
    async for mode, chunk in graph.astream(
        {"user_id": "u", "ticker": "INFY", "market": "NSE", "analysis_period": "1Y"},
        run_config("t"),
        stream_mode=["updates", "custom"],
    ):
        if mode == "custom" and chunk.get("agent") == "news":
            events.append(chunk["event"])
    assert events == [
        "agent_running",
        "attempt_finished",
        "agent_retrying",
        "agent_running",
        "attempt_finished",
    ]


async def test_checkpointer_is_keyed_by_task(settings: Any, monkeypatch: Any) -> None:
    monkeypatch.setattr(settings, "SUPERVISOR_CHECKPOINTER", "memory")
    async with open_checkpointer(settings, "t-9") as saver:
        graph = build_workflow(Fakes().registry(), saver)
        await graph.ainvoke(
            {"user_id": "u", "ticker": "INFY", "market": "NSE", "analysis_period": "1Y"},
            run_config("t-9"),
        )
        assert (await graph.aget_state(run_config("t-9"))).values["final_data"]
        assert not (await graph.aget_state(run_config("other"))).values
    monkeypatch.setattr(settings, "SUPERVISOR_CHECKPOINTER", "none")
    async with open_checkpointer(settings, "t-9") as saver:
        assert saver is None


def test_published_diagram_matches_the_graph() -> None:
    doc = Path(__file__).resolve().parents[3] / "docs" / "supervisor-workflow.md"
    assert mermaid().strip() in doc.read_text(encoding="utf-8")
