"""Workflow-level conflicts: types, both findings kept, dedupe with the Risk agent's view."""

from __future__ import annotations

from typing import Any

from app.agents.news_sentiment.schemas import Conflict, ValueBySource
from app.agents.risk.conflicts import conflicting_findings
from app.agents.risk.schemas import RiskConfig, RiskOutput
from app.supervisor.conflicts import RISK_TOPICS, detect_conflicts, fundamental_direction
from tests.unit.test_risk import SEC, fundamental, news, technical
from tests.unit.test_risk_module6 import fundamental_out, technical_out


def risk_with(f: Any, t: Any, n: Any) -> RiskOutput:
    return RiskOutput(
        agent_name="risk",
        agent_version="t",
        security=SEC,
        analysis_period="1Y",
        conflicting_findings=conflicting_findings(f, t, n, RiskConfig()),
    )


def test_opposite_aspects_are_divergent_signals_not_contradictions() -> None:
    f, t, n = fundamental(margins="declining"), technical("upward"), news(-0.5)
    got = {c.topic: c for c in detect_conflicts(f, t, n, None)}
    assert set(got) == {"trend_vs_profitability", "trend_vs_news"}
    assert {c.type for c in got.values()} == {"divergent_signals"}
    c = got["trend_vs_profitability"]
    assert (c.finding_a.agent, c.finding_b.agent) == ("technical", "fundamental")
    assert "upward" in c.finding_a.statement and "declining" in c.finding_b.statement
    assert c.finding_a.evidence and c.finding_b.evidence and c.needs_attention_because


def test_fundamental_direction_vs_news() -> None:
    f = fundamental(margins="improving")
    way, evidence = fundamental_direction(f)
    assert way == "up" and evidence
    got = detect_conflicts(f, None, news(-0.5), None)
    assert [c.topic for c in got] == ["fundamentals_vs_news"]
    assert fundamental_direction(fundamental())[0] is None  # stable: no direction


def test_agreement_or_weak_signal_is_no_conflict() -> None:
    assert (
        detect_conflicts(fundamental(margins="improving"), technical("upward"), news(0.5), None)
        == []
    )
    assert detect_conflicts(None, technical("upward"), news(-0.1), None) == []
    assert detect_conflicts(None, None, None, None) == []


def test_risk_findings_are_merged_without_duplicates() -> None:
    f, t, n = fundamental(margins="declining"), technical("upward"), news(-0.5)
    got = detect_conflicts(f, t, n, risk_with(f, t, n))
    topics = [c.topic for c in got]
    assert len(topics) == len(set(topics))
    shared = next(c for c in got if c.topic == "trend_vs_profitability")
    assert shared.reported_by == ["supervisor", "risk"]


def test_same_fact_difference_stays_a_contradiction() -> None:
    f = fundamental_out("stable", price=100.0, price_date="2026-08-03")
    t = technical_out("mixed", close=110.0, as_of="2026-08-03")
    [c] = detect_conflicts(f, t, None, risk_with(f, t, None))
    assert (c.type, c.severity, c.reported_by) == ("contradiction", "high", ["risk"])


def test_news_conflicting_reports_become_data_conflicts_with_every_value() -> None:
    n = news(0.0)
    n.conflicts = [
        Conflict(
            cluster_id="c1",
            event_title="Deal",
            field="deal_value",
            values_by_source=[
                ValueBySource(source=s, url=f"https://{s}.test", value=v)
                for s, v in (("a", "$1 billion"), ("b", "$2 billion"), ("c", "$3 billion"))
            ],
            method="rule",
        )
    ]
    [c] = detect_conflicts(None, None, n, None)
    assert c.type == "data_conflict" and c.agents == ["news"]
    assert c.finding_a.evidence == ["https://a.test"] and "$2 billion" in c.finding_b.statement
    assert len(c.other_findings) == 1 and "$3 billion" in c.other_findings[0].statement


def test_every_risk_rule_has_a_topic() -> None:
    from app.agents.risk.conflicts import RULES

    assert {r.id for r in RULES} == set(RISK_TOPICS)
