"""Every number in a report must trace to the stored task outputs.

The report is built from stored JSON for a task whose outputs exercise every section (metrics,
fundamental history and peer tables, news events and conflicts, risk flags, conflicts,
scenarios and data confidence). The test walks the whole report model: each Num must resolve
to a stored MetricValue (same agent, name and value) or, for stored tabular fields, to the value
at its JSON pointer in that agent's stored output. No other numeric field may appear.
"""

from __future__ import annotations

import inspect
import uuid
from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any

import pytest

from app.agents.common.schemas import DataGap, Finding, MetricValue, Provenance, SecurityRef
from app.agents.fundamental.schemas import (
    FundamentalOutput,
    HistoryPoint,
    HistoryRow,
    PeerComparison,
    PeerRow,
)
from app.agents.news_sentiment.schemas import (
    ArticleOut,
    Conflict,
    CorporateEvent,
    EventSource,
    NewsSentimentOutput,
    ValueBySource,
)
from app.agents.risk.schemas import (
    ConfidenceComponent,
    ConflictFinding,
    ConflictingFinding,
    DataConfidence,
    DrawdownChart,
    DrawdownInfo,
    RiskFlag,
    RiskOutput,
    Scenario,
)
from app.agents.technical.schemas import ChartData, MethodologyEntry, TechnicalOutput
from app.core.markets import Exchange
from app.reports.builder import build_report, fmt
from app.reports.legacy import consolidated_from_legacy, is_consolidated
from app.reports.model import Image, Num, Report
from app.reports.render import to_html, to_json, to_markdown
from app.reports.summary import write_summary
from app.supervisor.conflicts import detect_conflicts
from app.supervisor.consolidate import ConsolidatedResearch, consolidate
from app.supervisor.progress import AGENT_STAGE
from app.supervisor.validation import OUTPUT_MODELS

SEC = SecurityRef(symbol="INFY", exchange=Exchange.NSE, currency="INR")
BASE: dict[str, Any] = {"agent_version": "1", "security": SEC, "analysis_period": "1Y"}
NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
PROV = Provenance(
    source="yfinance",
    source_url="https://finance.yahoo.com/quote/INFY.NS",
    retrieved_at=NOW,
    as_of_date=date(2026, 12, 3),
)


def m(name: str, value: float | None, unit: str = "%") -> MetricValue:
    return MetricValue(
        name=name,
        value=value,
        unit=unit,
        formula=f"formula of {name}",
        status="ok" if value is not None else "insufficient_data",
        reason=None if value is not None else "insufficient_history",
    )


def outputs() -> dict[str, Any]:
    fundamental = FundamentalOutput(
        agent_name="fundamental",
        **BASE,
        metrics=[m("pe_ratio", 24.31, "x"), m("roe", 29.8), m("debt_to_equity", None, "x")],
        findings=[
            Finding(
                id="roe",
                title="ROE was 29.8%",
                detail="",
                direction="positive",
                evidence=["roe"],
                confidence="high",
            )
        ],
        history=[
            HistoryRow(
                metric="roe",
                unit="%",
                higher_is_better=True,
                values=[
                    HistoryPoint(period_end=date(2026, 3, 31), value=29.8),
                    HistoryPoint(period_end=date(2025, 3, 31), value=31.2),
                ],
                change_pct=-4.49,
                direction="declining",
            )
        ],
        peer_comparison=PeerComparison(
            peers=[PeerRow(symbol="TCS", exchange="NSE", metrics={"roe": 50.1})],
            company={"roe": 29.8},
            peer_median={"roe": 50.1},
            position={"roe": "below"},
        ),
        provenance=[PROV],
        data_gaps=[
            DataGap(field="debt_to_equity", reason="insufficient_history", impact="not shown")
        ],
    )
    technical = TechnicalOutput(
        agent_name="technical",
        **BASE,
        metrics=[m("rsi_14", 61.2, "index (0-100)"), m("sma_50", 1520.4, "INR")],
        chart_data=ChartData(
            dates=[date(2026, 12, 2), date(2026, 12, 3)],
            series={"close": [1500.0, 1510.0]},
            units={"close": "INR"},
        ),
        methodology=[MethodologyEntry(indicator="RSI", formula="100 - 100/(1+RS)", period="14")],
        provenance=[PROV],
    )
    news = NewsSentimentOutput(
        agent_name="news_sentiment",
        **BASE,
        metrics=[m("article_count", 2, "articles"), m("sentiment_score", 0.26, "score (-1..1)")],
        news_available=True,
        articles=[
            ArticleOut(
                id=uuid.uuid4(),
                headline="Infosys wins deal",
                summary="Infosys wins deal",
                summary_method="headline",
                url="https://news.example.com/a",
                source_name="Example",
                source_type="news",
                provider="newsapi",
                published_at=NOW,
                retrieved_at=NOW,
                sentiment="positive",
                confidence="high",
                method="finbert",
                rationale=None,
            )
        ],
        corporate_events=[
            CorporateEvent(
                cluster_id="c1",
                event_type="partnership_contract",
                title="Infosys wins deal",
                earliest_published_at=NOW,
                sources=[
                    EventSource(
                        article_id=uuid.uuid4(),
                        source_name="Example",
                        source_type="news",
                        url="https://news.example.com/a",
                        published_at=NOW,
                    )
                ],
                official_confirmed=False,
                confirmation="Reported by media only",
                verification="unverified",
                unverified_reasons=["sources disagree on deal_value"],
                has_conflicts=True,
                sentiment="positive",
            )
        ],
        conflicts=[
            Conflict(
                cluster_id="c1",
                event_title="Infosys wins deal",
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
        metrics=[
            m("max_drawdown_pct", -40.43),
            m("var_95_1d_pct", 3.35, "% (1-day, historical)"),
            m("beta", 0.74, "ratio"),
        ],
        drawdown=DrawdownInfo(
            max_drawdown=-0.4043, peak_date=date(2026, 1, 16), trough_date=date(2026, 7, 1)
        ),
        drawdown_chart=DrawdownChart(
            dates=[date(2026, 1, 16), date(2026, 7, 1)],
            drawdown=[0.0, -0.4043],
            close=[1617.0, 963.2],
        ),
        risk_flags=[
            RiskFlag(
                id="severe_drawdown",
                category="market",
                severity="medium",
                title="Large peak-to-trough decline",
                detail="-40.4%",
            )
        ],
        conflicting_findings=[
            ConflictingFinding(
                id="trend_up_vs_profit_down",
                agents=["technical", "fundamental"],
                topic="t",
                finding_a=ConflictFinding(agent="technical", statement="Trend up"),
                finding_b=ConflictFinding(agent="fundamental", statement="Profit down"),
                type="divergent_signals",
                why_it_matters="Different aspects disagree.",
            )
        ],
        scenarios=[
            Scenario(
                title="If the stock stays below its peak",
                description="The drawdown would persist.",
                based_on=["severe_drawdown"],
            )
        ],
        data_confidence=DataConfidence(
            level="high",
            score=91.7,
            components=[
                ConfidenceComponent(name="price_quality", points=29.7, max_points=30, detail="ok")
            ],
        ),
        limitations=["Metrics describe the past."],
        provenance=[PROV],
    )
    return {
        k: v.model_dump(mode="json")
        for k, v in {
            "fundamental": fundamental,
            "technical": technical,
            "news_sentiment": news,
            "risk": risk,
        }.items()
    }


def research(stored: dict[str, Any], errors: dict[str, str] | None = None) -> ConsolidatedResearch:
    """What the Supervisor hands over for these outputs; agents in `errors` are unavailable."""
    errors = errors or {}
    models: list[Any] = [
        None if a in errors else OUTPUT_MODELS[a].model_validate(stored[name])
        for a, name in AGENT_STAGE.items()
    ]
    state: Any = {
        "task_id": "t-1",
        "analysis_period": "1Y",
        "security": {
            "symbol": "INFY",
            "name": "Infosys Limited",
            "exchange": "NSE",
            "currency": "INR",
        },
        "agent_status": {a: "unavailable" if a in errors else "completed" for a in AGENT_STAGE},
        "errors": {
            a: [{"kind": "transient", "message": msg, "attempt": 3, "at": NOW.isoformat()}]
            for a, msg in errors.items()
        },
        **{f"{a}_result": stored[name] for a, name in AGENT_STAGE.items()},
        "conflicts": [c.model_dump(mode="json") for c in detect_conflicts(*models)],
        "company_profile": {
            "sector": "Technology",
            "industry": "IT Services",
            "website": "https://www.infosys.com",
        },
        "data_snapshot": {"prices": {"bars": 245}},
    }
    return consolidate(state)


def fake_chart(kind: str, data: dict[str, Any]) -> Image:
    return Image(title=kind, alt=f"{kind} chart", data_uri="data:image/png;base64,AAAA")


async def build(doc: ConsolidatedResearch) -> Report:
    return build_report(
        research=doc,
        summary=await write_summary(doc, None),
        created_at=NOW,
        completed_at=NOW,
        prepared_for="Alice Example",
        charts=fake_chart,
        now=NOW,
    )


def resolve_pointer(doc: Any, pointer: str) -> Any:
    node = doc
    for part in pointer.lstrip("/").split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        node = node[int(part)] if isinstance(node, list) else node[part]
    return node


def walk(node: Any, path: str = "") -> list[tuple[str, Any]]:
    """Yield (path, value) for every Num and every stray number in the report model dump."""
    found: list[tuple[str, Any]] = []
    if isinstance(node, dict):
        if {"agent", "display", "value"} <= set(node):
            found.append((path, Num.model_validate(node)))
            return found
        for k, v in node.items():
            found += walk(v, f"{path}/{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            found += walk(v, f"{path}/{i}")
    elif isinstance(node, (int, float)) and not isinstance(node, bool):
        found.append((path, node))
    return found


@pytest.fixture
async def report_and_outputs() -> tuple[Report, dict[str, Any]]:
    stored = outputs()
    return await build(research(stored)), stored


async def test_every_number_in_the_report_traces_to_a_stored_value(
    report_and_outputs: tuple[Report, dict[str, Any]],
) -> None:
    report, docs = report_and_outputs
    dump = report.model_dump(mode="json")
    nums = 0
    for path, item in walk(dump):
        if path.startswith("/data_snapshot"):
            continue  # references to stored rows (counts, ids), not analysis values
        assert isinstance(item, Num), f"untraceable number at {path}: {item!r}"
        nums += 1
        doc = docs[item.agent]
        if item.metric is not None:
            matches = [mv for mv in doc["metrics"] if mv["name"] == item.metric]
            assert len(matches) == 1, f"{path}: no stored metric {item.agent}.{item.metric}"
            assert matches[0]["value"] == item.value, path
            assert matches[0]["unit"] == item.unit, path
        else:
            assert item.path, f"{path}: Num without metric or path"
            assert resolve_pointer(doc, item.path) == item.value, f"{path} -> {item.path}"
        assert item.display == fmt(item.value, item.unit)
    assert nums >= 15  # metrics, history, peers and data confidence are all covered


async def test_report_has_every_section_and_sources(
    report_and_outputs: tuple[Report, dict[str, Any]],
) -> None:
    report, _ = report_and_outputs
    assert [s.id for s in report.sections] == [
        "summary",
        "profile",
        "fundamental",
        "technical",
        "news",
        "risk",
        "quality",
    ]
    assert report.cover.prepared_for == "Alice Example"
    assert {s.name for s in report.sources} >= {"yfinance", "Example"}
    assert any(e.item == "RSI" for e in report.methodology)
    assert report.disclaimer == "For research and educational purposes only. Not investment advice."
    unavailable = [
        n
        for s in report.sections
        for t in s.tables
        for row in t.rows
        for n in row
        if isinstance(n, Num) and n.value is None
    ]
    assert unavailable and all(n.display == "Not available" for n in unavailable)


async def test_renderers(report_and_outputs: tuple[Report, dict[str, Any]]) -> None:
    report, stored = report_and_outputs
    html = to_html(report)
    assert html.startswith("<!DOCTYPE html>")
    for title in (
        "Executive Summary",
        "Fundamental Analysis",
        "Technical Analysis",
        "News &amp; Sentiment",
        "Risk Assessment",
        "Data Quality &amp; Limitations",
        "Sources &amp; Methodology",
        "Disclaimer",
    ):
        assert title in html
    assert "data:image/png;base64,AAAA" in html and "@media print" in html
    assert "INR 1,520.40" in html and "29.80%" in html and "Not available" in html
    md = to_markdown(report)
    assert md.startswith("# Infosys Limited (INFY, NSE)")
    assert "| Roe | 29.80% | 31.20% | -4.49% |" in md
    assert "[Infosys wins deal](https://news.example.com/a)" in md
    raw = to_json(report, {"agent_outputs": stored})
    assert '"report"' in raw and '"outputs"' in raw


async def test_html_escapes_untrusted_text() -> None:
    stored = outputs()
    stored["news_sentiment"]["articles"][0]["headline"] = "<script>alert(1)</script>"
    html = to_html(await build(research(stored)))
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


async def test_conflicts_show_both_findings_once(
    report_and_outputs: tuple[Report, dict[str, Any]],
) -> None:
    md = to_markdown(report_and_outputs[0])
    assert md.count("Trend up (Technical)") == 1 and "Profit down (Fundamental)" in md


@pytest.mark.parametrize(
    ("agent", "section"),
    [
        ("fundamental", "fundamental"),
        ("technical", "technical"),
        ("news", "news"),
        ("risk", "risk"),
    ],
)
async def test_unavailable_section_says_why(agent: str, section: str) -> None:
    report = await build(research(outputs(), {agent: "timed out (TimeoutError)"}))
    [s] = [s for s in report.sections if s.id == section]
    assert s.paragraphs == ["Not available: timed out (TimeoutError)"]
    assert s.tables == [] and s.images == []
    assert report.cover.status == "partial"
    assert "Not available: timed out (TimeoutError)" in to_html(report)


def test_reports_read_only_the_consolidated_research() -> None:
    """The builder gets no agent output, provider or database access of its own."""
    params = set(inspect.signature(build_report).parameters)
    assert params == {
        "research",
        "summary",
        "created_at",
        "completed_at",
        "prepared_for",
        "charts",
        "now",
    }


async def test_tasks_stored_before_module_7_still_open() -> None:
    task = SimpleNamespace(
        task_id="t-0",
        security=SimpleNamespace(
            name="Infosys Limited", symbol="INFY", exchange="NSE", currency="INR"
        ),
        analysis_period="1Y",
        requested_agents=["fundamental", "technical", "news", "risk"],
        agent_outputs={k: v for k, v in outputs().items() if k != "technical"},
        supervisor_output={
            "executive_summary": "old",
            "coverage": {"agents": [{"agent": "technical", "error": "timed out after 120 s"}]},
        },
        data_snapshot_ids={},
        completed_at=NOW,
        created_at=NOW,
    )
    assert not is_consolidated(task.supervisor_output)
    doc = consolidated_from_legacy(task)  # type: ignore[arg-type]
    assert doc.overall_status == "partial"
    assert doc.unavailable_reason("technical") == "timed out after 120 s"
    assert "Not available: timed out after 120 s" in to_markdown(await build(doc))
