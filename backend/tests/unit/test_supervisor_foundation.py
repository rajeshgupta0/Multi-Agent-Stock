"""Supervisor foundation (Module 7, Prompt 23): error classification, output validation and the
state reducers that let parallel LangGraph nodes write to shared keys.

Agent outputs are built from synthetic inputs (no market data is invented for app code paths).
"""

from __future__ import annotations

import asyncio
import math
from datetime import UTC, date, datetime
from typing import Any

import httpx
import pandas as pd
import pytest
from langgraph.errors import InvalidUpdateError
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from app.agents.common.runtime import AgentInputError
from app.agents.common.schemas import DataGap, MetricValue
from app.agents.fundamental.schemas import FundamentalOutput
from app.agents.news_sentiment.schemas import NewsSentimentOutput
from app.agents.risk.agent import RiskAgent
from app.agents.technical.agent import TechnicalAgent
from app.agents.technical.schemas import Bar, TechnicalInput, TechnicalOutput
from app.core.errors import AppError
from app.llm.client import LLMTransportError, LLMValidationError
from app.providers.base import (
    ProviderNoDataError,
    ProviderNotSupportedError,
    ProviderUnavailableError,
)
from app.supervisor.errors import AgentError, classify_exception, sanitize
from app.supervisor.state import ResearchState, SupervisorSettings, merge_dicts
from app.supervisor.validation import validate_agent_output
from tests.unit.test_risk import SEC, fundamental, risk_input
from tests.unit.test_risk_module6 import article, news_out

# ------------------------------------------------------------------ errors


def _http_error(status: int) -> httpx.HTTPStatusError:
    req = httpx.Request("GET", "https://provider.example/x")
    return httpx.HTTPStatusError("boom", request=req, response=httpx.Response(status, request=req))


@pytest.mark.parametrize(
    ("exc", "kind", "retryable"),
    [
        (TimeoutError(), "transient", True),
        (TimeoutError(), "transient", True),
        (httpx.ReadTimeout("slow"), "transient", True),
        (httpx.ConnectError("refused"), "transient", True),
        (_http_error(429), "transient", True),
        (_http_error(503), "transient", True),
        (_http_error(404), "data_unavailable", False),
        (_http_error(422), "invalid_input", False),
        (ProviderUnavailableError("yfinance", "rate limited"), "transient", True),
        (ProviderNoDataError("yfinance", "no statements"), "data_unavailable", False),
        (ProviderNotSupportedError("finnhub", "BSE not covered"), "data_unavailable", False),
        (AgentInputError("SECURITY_NOT_FOUND", "unknown symbol"), "invalid_input", False),
        (AppError(404, "SECURITY_NOT_FOUND", "no such listing"), "invalid_input", False),
        (AppError(503, "PROVIDER_UNAVAILABLE", "down"), "transient", True),
        (LLMValidationError("bad json"), "invalid_output", True),
        (LLMTransportError("overloaded"), "transient", True),
        (KeyError("oops"), "internal", False),
        (ZeroDivisionError("division by zero"), "internal", False),
    ],
)
def test_classify_exception(exc: BaseException, kind: str, retryable: bool) -> None:
    err = classify_exception(exc, "news")
    assert (err.agent, err.kind, err.retryable) == ("news", kind, retryable)


def test_pydantic_validation_error_is_invalid_output_retry_once() -> None:
    class M(BaseModel):
        x: int

    try:
        M.model_validate({"x": "not a number"})
    except Exception as exc:
        err = classify_exception(exc, "fundamental")
    assert err.kind == "invalid_output" and err.retryable
    assert err.max_retries_for_kind == 1
    assert AgentError("x", "transient", "t").max_retries_for_kind is None  # general limit
    assert AgentError("x", "internal", "bug").max_retries_for_kind == 0


def test_error_messages_are_sanitised() -> None:
    msg = sanitize("call failed api_key=sk-abcdefghijklmnop\nTraceback (most recent call last):")
    assert "sk-abc" not in msg and "Traceback" not in msg and "[redacted]" in msg
    err = classify_exception(RuntimeError("x" * 1000), "risk")
    assert len(err.message) <= 300
    d = err.to_dict(attempt=2, at="2026-12-14T10:00:00Z")
    assert d == {
        "kind": "internal",
        "message": err.message,
        "retryable": False,
        "attempt": 2,
        "at": "2026-12-14T10:00:00Z",
    }


# ------------------------------------------------------------------ state


def test_merge_dicts_and_settings() -> None:
    assert merge_dicts({"news": "running", "technical": "running"}, {"news": "completed"}) == {
        "news": "completed",
        "technical": "running",
    }
    assert merge_dicts(None, {"a": 1}) == {"a": 1}
    s = SupervisorSettings(max_retries=2, agent_timeout_seconds=120, backoff_seconds=(1.0, 3.0))
    assert [s.backoff(i) for i in (1, 2, 3)] == [1.0, 3.0, 3.0]
    assert SupervisorSettings.from_settings().agent_timeout_seconds == 120


def _parallel_graph(state_type: type) -> Any:
    def start(_s: Any) -> dict[str, Any]:
        return {}

    def node(agent: str):  # type: ignore[no-untyped-def]
        def run(_s: Any) -> dict[str, Any]:
            return {"agent_status": {agent: "completed"}, "warnings": [f"{agent} done"]}

        return run

    g: Any = StateGraph(state_type)
    g.add_node("start", start)
    for a in ("fundamental", "technical", "news"):
        g.add_node(a, node(a))
        g.add_edge("start", a)
        g.add_edge(a, END)
    g.add_edge(START, "start")
    return g.compile()


async def test_reducers_allow_parallel_writes() -> None:
    out = await _parallel_graph(ResearchState).ainvoke({"agent_status": {}, "warnings": []})
    assert out["agent_status"] == {
        "fundamental": "completed",
        "technical": "completed",
        "news": "completed",
    }
    assert sorted(out["warnings"]) == ["fundamental done", "news done", "technical done"]


async def test_without_reducers_parallel_writes_fail() -> None:
    from typing import TypedDict

    class Plain(TypedDict, total=False):
        agent_status: dict[str, str]
        warnings: list[str]

    with pytest.raises(InvalidUpdateError):
        await _parallel_graph(Plain).ainvoke({"agent_status": {}, "warnings": []})


# ------------------------------------------------------------------ validation: valid outputs


def technical_output() -> TechnicalOutput:
    days = pd.bdate_range(date(2025, 1, 6), periods=260).date
    bars = [
        Bar(
            date=d,
            open=None,
            high=None,
            low=None,
            close=100 + 10 * math.sin(i / 9) + i * 0.05,
            volume=None,
        )
        for i, d in enumerate(days)
    ]
    return asyncio.run(
        TechnicalAgent(None).run(
            TechnicalInput(security=SEC, analysis_period="1Y", bars=bars, currency="INR")
        )
    )


def news_output() -> NewsSentimentOutput:
    n = news_out([article(1, "https://example.com/1", datetime(2026, 7, 30, tzinfo=UTC))])
    n.metrics = [MetricValue(name="article_count", value=1, unit="count", formula="count")]
    return n


def test_valid_outputs() -> None:
    f = fundamental()
    r = validate_agent_output("fundamental", f)
    assert (r.valid, r.kind, r.issues) == (True, "ok", [])
    assert isinstance(r.model, FundamentalOutput)

    t = validate_agent_output("technical", technical_output())
    assert t.valid, t.issues

    n = validate_agent_output("news", news_output().model_dump(mode="json"))  # dict input
    assert n.valid, n.issues

    risk = asyncio.run(RiskAgent(None).run(risk_input()))
    rv = validate_agent_output("risk", risk)
    assert rv.valid, rv.issues
    assert rv.summary()["valid"] is True


def test_partial_output_is_valid_with_warning() -> None:
    f = fundamental()
    f.status = "partial"
    f.data_gaps = [DataGap(field="pe_ratio", reason="no EPS", impact="P/E not shown")]
    r = validate_agent_output("fundamental", f)
    assert r.valid and r.kind == "ok"
    assert r.warnings == ["fundamental output is partial (data gaps: pe_ratio)."]


# ------------------------------------------------------------------ validation: failures


@pytest.mark.parametrize("raw", [None, {}])
def test_empty_output(raw: Any) -> None:
    r = validate_agent_output("news", raw)
    assert (r.valid, r.kind) == (False, "empty_output")


@pytest.mark.parametrize("raw", ["some text", 42, ["a list"]])
def test_wrong_type_is_invalid(raw: Any) -> None:
    r = validate_agent_output("technical", raw)
    assert (r.valid, r.kind) == (False, "invalid_output")
    assert "expected an object" in r.issues[0]


def test_schema_error_lists_fields() -> None:
    raw = fundamental().model_dump(mode="json")
    raw["metrics"][0]["status"] = "great"
    del raw["security"]
    r = validate_agent_output("fundamental", raw)
    assert (r.valid, r.kind) == (False, "invalid_output")
    assert any(i.startswith("security") for i in r.issues)
    assert any(i.startswith("metrics.0.status") for i in r.issues)


def test_completed_with_nothing_is_empty_output() -> None:
    f = FundamentalOutput(
        agent_name="fundamental", agent_version="t", security=SEC, analysis_period="1Y"
    )
    r = validate_agent_output("fundamental", f)
    assert (r.valid, r.kind) == (False, "empty_output")


def test_agent_reported_failure_is_not_valid() -> None:
    f = fundamental()
    f.status = "failed"
    f.error = "provider returned nothing"
    r = validate_agent_output("fundamental", f)
    assert not r.valid and "agent reported failure: provider returned nothing" in r.issues


def test_news_article_without_source_url_is_invalid() -> None:
    n = news_output()
    n.articles[0].url = ""
    n.articles[0].published_at = None
    r = validate_agent_output("news", n)
    assert (r.valid, r.kind) == (False, "invalid_output")
    assert r.issues == [f"article {n.articles[0].id} missing url, published_at"]


def test_news_without_articles_needs_a_reason() -> None:
    n = news_output()
    n.articles = []
    assert not validate_agent_output("news", n).valid
    n.data_gaps = [DataGap(field="news", reason="no articles in 30 days", impact="no sentiment")]
    assert validate_agent_output("news", n).valid


def test_fundamental_without_ok_metric_needs_explanations() -> None:
    f = fundamental()
    for m in f.metrics:
        m.status, m.value, m.reason = "unavailable", None, None
    r = validate_agent_output("fundamental", f)
    assert not r.valid and "debt_to_equity" in r.issues[0]
    f.data_gaps = [
        DataGap(field=m.name, reason="not reported", impact="not shown") for m in f.metrics
    ]
    assert validate_agent_output("fundamental", f).valid


def test_technical_missing_indicator_family() -> None:
    t = technical_output()
    t.metrics = [m for m in t.metrics if not m.name.startswith("macd")]
    r = validate_agent_output("technical", t)
    assert not r.valid and "no MACD entries" in r.issues


def test_technical_insufficient_without_reason() -> None:
    t = technical_output()
    rsi = next(m for m in t.metrics if m.name.startswith("rsi_"))
    rsi.status, rsi.value, rsi.reason = "insufficient_data", None, None
    r = validate_agent_output("technical", t)
    assert not r.valid and f"{rsi.name} is insufficient_data without a reason" in r.issues


def test_risk_requires_three_scenarios_and_sections() -> None:
    risk = asyncio.run(RiskAgent(None).run(risk_input()))
    risk.scenarios = risk.scenarios[:2]
    risk.maximum_drawdown = None
    r = validate_agent_output("risk", risk)
    assert not r.valid
    assert set(r.issues) == {"maximum_drawdown missing", "expected 3 scenarios, got 2"}
