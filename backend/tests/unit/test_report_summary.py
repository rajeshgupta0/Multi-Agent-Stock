"""Report summary (Module 8): dedupe, theming, evidence, coverage, conflicts and the guarded
executive summary (fake LLM, no network)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.agents.common.schemas import Finding, MetricValue, SecurityRef
from app.agents.fundamental.schemas import FundamentalOutput
from app.agents.news_sentiment.schemas import Conflict, NewsSentimentOutput, ValueBySource
from app.agents.risk.schemas import (
    ConflictFinding,
    ConflictingFinding,
    RiskFlag,
    RiskOutput,
)
from app.agents.technical.schemas import TechnicalOutput
from app.core.markets import Exchange
from app.reports.summary import write_summary
from app.reports.synthesis import coverage, dedupe_key, merge_findings
from app.supervisor.conflicts import detect_conflicts
from app.supervisor.consolidate import ConsolidatedResearch, UnavailableSection, overall_status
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


def make_doc(errors: dict[str, str] | None = None) -> ConsolidatedResearch:
    """Four valid outputs, minus the agents named in `errors`."""
    errors = errors or {}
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
        conflicting_findings=[
            ConflictingFinding(
                id="trend_up_vs_profit_down",
                agents=["technical", "fundamental"],
                topic="Trend vs profit",
                finding_a=ConflictFinding(agent="technical", statement="Trend up"),
                finding_b=ConflictFinding(agent="fundamental", statement="Profit down"),
                type="divergent_signals",
                why_it_matters="Different aspects disagree.",
            )
        ],
    )
    outputs: dict[str, Any] = {
        "fundamental": fundamental,
        "technical": technical,
        "news": news,
        "risk": risk,
    }
    status = {a: "unavailable" if a in errors else "completed" for a in outputs}
    kept: dict[str, Any] = {a: None if a in errors else o for a, o in outputs.items()}
    return ConsolidatedResearch(
        task_id="t-1",
        company="Infosys Limited",
        ticker="INFY",
        market="NSE",
        currency="INR",
        analysis_period="1Y",
        generated_at=datetime(2026, 12, 4, tzinfo=UTC),
        overall_status=overall_status(status),
        agent_status=status,  # type: ignore[arg-type]
        fundamental=kept["fundamental"],
        technical=kept["technical"],
        news=kept["news"],
        risk=kept["risk"],
        conflicts=detect_conflicts(*kept.values()),
        unavailable_sections=[
            UnavailableSection(agent=a, reason=reason)  # type: ignore[arg-type]
            for a, reason in errors.items()
        ],
    )


def test_dedupe_key_normalises_case_and_punctuation() -> None:
    assert dedupe_key("Return on equity was 21.5%") == dedupe_key("return on equity was 21.5 %")


def test_findings_are_grouped_by_theme_with_evidence_values() -> None:
    groups = {g.theme: g for g in merge_findings(make_doc())}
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
    x = make_doc()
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


def test_coverage_and_themes_give_the_reason_for_a_missing_agent() -> None:
    doc = make_doc({"technical": "boom", "news": "timed out (TimeoutError)"})
    cov = coverage(doc)
    assert {a.agent: a.status for a in cov.agents} == {
        "fundamental": "completed",
        "technical": "unavailable",
        "news_sentiment": "unavailable",
        "risk": "completed",
    }
    assert cov.succeeded == ["fundamental", "risk"]
    assert cov.failed == ["technical", "news_sentiment"] and cov.ratio == 0.5
    trend = next(g for g in merge_findings(doc) if g.theme == "price_trend_momentum")
    assert (trend.available, trend.reason, trend.findings) == (False, "boom", [])


async def test_template_summary_without_llm_mentions_conflicts() -> None:
    out = await write_summary(make_doc(), None)
    assert {c.type for c in out.conflicts} == {"divergent_signals", "data_conflict"}
    assert out.summary_method == "template"
    assert "2 conflicting signal(s)" in out.executive_summary
    assert out.disclaimer == "For research and educational purposes only. Not investment advice."


async def test_summary_names_the_missing_agent() -> None:
    out = await write_summary(make_doc({"technical": "boom"}), None)
    assert "Not available: technical" in out.executive_summary


async def test_llm_summary_used_when_it_passes_the_guardrails() -> None:
    llm, transport = fake_llm(
        lambda s, u: {
            "summary_text": "Return on equity was 21.5% and RSI(14) was 72.4. This summary describes past data and is not investment advice."
        }
    )
    out = await write_summary(make_doc(), llm)
    assert out.summary_method == "llm"
    assert "21.5%" in out.executive_summary
    prompt = transport.calls[0]
    assert "Return on equity was 21.5%" in prompt and "No recommendations" in prompt


async def test_llm_summary_with_new_numbers_falls_back_to_template() -> None:
    llm, transport = fake_llm(lambda s, u: {"summary_text": "Revenue grew 37.9% last year."})
    out = await write_summary(make_doc(), llm)
    assert out.summary_method == "template"
    assert len(transport.calls) == 2  # one regeneration attempt, then the template
    assert "37.9" not in out.executive_summary


async def test_llm_summary_with_advice_language_falls_back_to_template() -> None:
    llm, _ = fake_llm(lambda s, u: {"summary_text": "Investors should buy the stock now."})
    out = await write_summary(make_doc(), llm)
    assert out.summary_method == "template"
    assert any("advice" in w for w in out.warnings)
