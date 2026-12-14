"""Supervisor synthesis: dedupe, theming, evidence, coverage, conflicts and the guarded
executive summary (fake LLM, no network)."""

from __future__ import annotations

from typing import Any

from app.agents.common.schemas import Finding, MetricValue, SecurityRef
from app.agents.fundamental.schemas import FundamentalOutput
from app.agents.news_sentiment.schemas import Conflict, NewsSentimentOutput, ValueBySource
from app.agents.risk.schemas import CrossAgentConflict, Evidence, RiskFlag, RiskOutput
from app.agents.supervisor.agent import SupervisorAgent
from app.agents.supervisor.schemas import SupervisorInput
from app.agents.supervisor.synthesis import coverage, dedupe_key, merge_findings
from app.agents.technical.schemas import TechnicalOutput
from app.core.markets import Exchange
from tests.llm_helpers import fake_llm

SEC = SecurityRef(symbol="INFY", exchange=Exchange.NSE, currency="INR")
BASE: dict[str, Any] = {"agent_version": "1", "security": SEC, "analysis_period": "1Y"}


def finding(fid: str, title: str, evidence: list[str], direction: str = "neutral") -> Finding:
    return Finding(
        id=fid,
        title=title,
        detail=title + ".",
        direction=direction,  # type: ignore[arg-type]
        evidence=evidence,
        confidence="high",
    )


def make_input(**over: Any) -> SupervisorInput:
    fundamental = FundamentalOutput(
        agent_name="fundamental",
        **BASE,
        metrics=[MetricValue(name="roe", value=21.5, unit="%", formula="ni/eq")],
        findings=[
            finding("roe", "Return on equity was 21.5%", ["roe", "https://x.test/a"], "positive")
        ],
    )
    technical = TechnicalOutput(
        agent_name="technical",
        **BASE,
        metrics=[MetricValue(name="rsi_14", value=72.4, unit="index", formula="rsi")],
        findings=[finding("rsi", "RSI(14) is 72.4", ["rsi_14"])],
    )
    news = NewsSentimentOutput(
        agent_name="news_sentiment",
        **BASE,
        conflicts=[
            Conflict(
                cluster_id="c1",
                event_title="Deal",
                field="deal_value",
                values_by_source=[
                    ValueBySource(source="A", url="https://a.test", value="$1.2 billion"),
                    ValueBySource(source="B", url="https://b.test", value="$1.5 billion"),
                ],
                method="rule",
            )
        ],
    )
    risk = RiskOutput(
        agent_name="risk",
        **BASE,
        metrics=[MetricValue(name="max_drawdown_pct", value=-40.4, unit="%", formula="mdd")],
        findings=[finding("dup", "return on equity was 21.5 %", ["max_drawdown_pct"], "negative")],
        risk_flags=[
            RiskFlag(
                id="severe_drawdown",
                category="market",
                severity="medium",
                title="Large peak-to-trough decline",
                detail="-40.4%",
                evidence=["max_drawdown_pct"],
            ),
        ],
        cross_agent_conflicts=[
            CrossAgentConflict(
                rule_id="trend_up_vs_profit_down",
                title="Trend vs profit",
                finding_a=Evidence(agent="technical", statement="Trend up"),
                finding_b=Evidence(agent="fundamental", statement="Profit down"),
            )
        ],
    )
    data: dict[str, Any] = {
        "security": SEC,
        "company_name": "Infosys Limited",
        "fundamental": fundamental,
        "technical": technical,
        "news": news,
        "risk": risk,
    }
    data.update(over)
    return SupervisorInput(**data)


def test_dedupe_key_normalises_case_and_punctuation() -> None:
    assert dedupe_key("Return on equity was 21.5%") == dedupe_key("return on equity was 21.5 %")


def test_findings_are_grouped_by_theme_with_evidence_values() -> None:
    groups = {g.theme: g for g in merge_findings(make_input())}
    assert [g for g in groups] == [
        "financial_health",
        "price_trend_momentum",
        "news_events",
        "risk",
    ]
    roe = groups["financial_health"].findings[0]
    assert [(e.kind, e.ref, e.value) for e in roe.evidence] == [
        ("metric", "roe", 21.5),
        ("url", "https://x.test/a", None),
    ]
    risk_titles = [f.title for f in groups["risk"].findings]
    assert "Large peak-to-trough decline" in risk_titles
    flag = next(f for f in groups["risk"].findings if f.id == "risk:flag:severe_drawdown")
    assert flag.evidence[0].value == -40.4
    assert groups["news_events"].findings == [] and groups["news_events"].reason


def test_duplicates_within_a_theme_merge_and_keep_all_evidence() -> None:
    x = make_input()
    assert x.risk is not None
    x.risk.findings.append(
        finding("dup2", "Large Peak-to-Trough decline", ["https://r.test/x"], "neutral")
    )
    risk = next(g for g in merge_findings(x) if g.theme == "risk")
    merged = [
        f
        for f in risk.findings
        if dedupe_key(f.title) == dedupe_key("Large peak-to-trough decline")
    ]
    assert len(merged) == 1
    assert merged[0].merged_ids == ["risk:flag:severe_drawdown", "risk:dup2"] or merged[
        0
    ].merged_ids == ["risk:dup2", "risk:flag:severe_drawdown"]
    assert {e.ref for e in merged[0].evidence} == {"max_drawdown_pct", "https://r.test/x"}
    assert merged[0].direction == "mixed"


def test_coverage_lists_failed_and_timed_out_agents() -> None:
    cov = coverage(
        make_input(
            technical=None,
            news=None,
            agent_errors={"technical": "boom", "news_sentiment": "timed out after 120 s"},
        )
    )
    status = {a.agent: a.status for a in cov.agents}
    assert status == {
        "fundamental": "completed",
        "technical": "failed",
        "news_sentiment": "timeout",
        "risk": "completed",
    }
    assert cov.succeeded == ["fundamental", "risk"] and cov.failed == [
        "technical",
        "news_sentiment",
    ]
    assert cov.ratio == 0.5


async def test_output_carries_all_conflicts_and_template_summary_without_llm() -> None:
    out = await SupervisorAgent(None).run(make_input())
    assert out.status == "completed"
    assert len(out.cross_agent_conflicts) == 1 and len(out.news_conflicts) == 1
    assert out.summary_method == "template"
    assert "conflicting signal" in out.executive_summary
    assert out.disclaimer == "For research and educational purposes only. Not investment advice."


async def test_partial_when_an_agent_failed() -> None:
    out = await SupervisorAgent(None).run(
        make_input(technical=None, agent_errors={"technical": "boom"})
    )
    assert out.status == "partial"
    assert out.coverage is not None and out.coverage.failed == ["technical"]
    assert "Not available: technical" in out.executive_summary


async def test_llm_summary_used_when_it_passes_the_guardrails() -> None:
    llm, transport = fake_llm(
        lambda s, u: {
            "summary_text": "Return on equity was 21.5% and RSI(14) was 72.4. This summary describes past data and is not investment advice."
        }
    )
    out = await SupervisorAgent(llm).run(make_input())
    assert out.summary_method == "llm" and out.llm_used
    assert "21.5%" in out.executive_summary
    prompt = transport.calls[0]
    assert "Return on equity was 21.5%" in prompt and "No recommendations" in prompt


async def test_llm_summary_with_new_numbers_falls_back_to_template() -> None:
    llm, transport = fake_llm(lambda s, u: {"summary_text": "Revenue grew 37.9% last year."})
    out = await SupervisorAgent(llm).run(make_input())
    assert out.summary_method == "template"
    assert len(transport.calls) == 2  # one regeneration attempt, then the template
    assert "37.9" not in out.executive_summary


async def test_llm_summary_with_advice_language_falls_back_to_template() -> None:
    llm, _ = fake_llm(lambda s, u: {"summary_text": "Investors should buy the stock now."})
    out = await SupervisorAgent(llm).run(make_input())
    assert out.summary_method == "template"
    assert any("advice" in w for w in out.warnings)
