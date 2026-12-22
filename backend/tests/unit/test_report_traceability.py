"""The report sections, and proof that every number in them is a stored one.

The report is built from stored JSON for a task whose outputs exercise every section. Two walks:
every MetricRef must resolve to a stored MetricValue or to the value at its JSON pointer; and
every number written in any text must be found in the stored ConsolidatedResearch.
"""

from __future__ import annotations

import io
import re
import uuid
from datetime import UTC, date, datetime
from functools import partial
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError
from pypdf import PdfReader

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
from app.reports.builder import TECHNICAL_NOTE
from app.reports.format import show
from app.reports.legacy import consolidated_from_legacy, is_consolidated
from app.reports.models import SECTION_TITLES, MetricRef, ResearchReportDoc, Statement
from app.reports.render_markdown import to_markdown
from app.reports.service import BuiltReport, build_report
from app.supervisor.conflicts import detect_conflicts
from app.supervisor.consolidate import ConsolidatedResearch, consolidate
from app.supervisor.progress import AGENT_STAGE
from app.supervisor.validation import OUTPUT_MODELS
from tests.llm_helpers import fake_llm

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


async def build(doc: ConsolidatedResearch) -> BuiltReport:
    return await build_report(doc, None, now=NOW)


@pytest.fixture
async def built() -> BuiltReport:
    return await build(research(outputs()))


@pytest.fixture
def report(built: BuiltReport) -> ResearchReportDoc:
    return built.document


# ------------------------------------------------------------------ numbers


def resolve_pointer(node: Any, pointer: str) -> Any:
    for part in pointer.lstrip("/").split("/"):
        node = node[int(part)] if isinstance(node, list) else node[part]
    return node


def leaves(node: Any) -> list[Any]:
    if isinstance(node, dict):
        return [x for v in node.values() for x in leaves(v)]
    if isinstance(node, list):
        return [x for v in node for x in leaves(v)]
    return [node]


def metric_refs(node: Any) -> list[MetricRef]:
    if isinstance(node, dict):
        if {"agent", "display", "value"} <= set(node):
            return [MetricRef.model_validate(node)]
        return [r for v in node.values() for r in metric_refs(v)]
    if isinstance(node, list):
        return [r for v in node for r in metric_refs(v)]
    return []


async def test_every_value_resolves_to_a_stored_value(report: ResearchReportDoc) -> None:
    stored = outputs()
    refs = metric_refs(report.model_dump(mode="json"))
    assert len(refs) >= 14  # metrics, history, peers and the risk score are covered
    for ref in refs:
        doc = stored[AGENT_STAGE[ref.agent]]
        if ref.metric is not None:
            [mv] = [m for m in doc["metrics"] if m["name"] == ref.metric]
            assert (mv["value"], mv["unit"]) == (ref.value, ref.unit)
        else:
            assert ref.path and resolve_pointer(doc, ref.path) == ref.value, ref
        assert ref.display == show(ref.value, ref.unit)


NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
# Names that contain digits and are not data: indicator parameters and event-count wording.
FIXED = re.compile(r"\((?:\d+ days|\d+%|1 year)\)|\b1-day\b|MACD \([\d, ]+\)")


def numbers(text: str) -> set[float]:
    return {float(n.replace(",", "")) for n in NUMBER.findall(FIXED.sub("", text))}


async def test_no_text_contains_a_number_that_is_not_stored(report: ResearchReportDoc) -> None:
    """Walks every statement, explanation, news item, conflict and table cell."""
    consolidated = research(outputs()).model_dump(mode="json")
    known: set[float] = set()
    for leaf in leaves(consolidated):
        if isinstance(leaf, str):
            known |= numbers(leaf)
        elif isinstance(leaf, (int, float)) and not isinstance(leaf, bool):
            known |= {round(abs(float(leaf)), d) for d in range(5)}
    checked = 0
    for section in report.sections:
        texts = [s.text for s in section.statements] + [section.explanation or ""]
        texts += [section.unavailable_reason or ""]
        texts += [f"{n.headline} {n.summary}" for n in section.news]
        texts += [f"{s.statement}" for c in section.conflicts for s in c.sides]
        texts += [c for t in section.tables for row in t.rows for c in row if isinstance(c, str)]
        for text in texts:
            for n in numbers(text):
                assert n in known, f"{section.id}: {n} is not a stored number: {text!r}"
                checked += 1
    assert checked >= 15


# ------------------------------------------------------------------ sections


async def test_the_seven_sections_are_mapped_from_the_outputs(report: ResearchReportDoc) -> None:
    assert [s.id for s in report.sections] == list(SECTION_TITLES)

    def topics(section_id: Any) -> set[str]:
        return {s.topic for s in report.section(section_id).statements}

    assert {"Listing", "Sector", "Industry"} <= topics("company_overview")
    assert {"Profitability", "Debt levels", "Valuation"} <= topics("fundamental_analysis")
    assert {"SMA", "RSI"} <= topics("technical_analysis")
    assert TECHNICAL_NOTE in [s.text for s in report.section("technical_analysis").statements]
    assert "Acquisitions and partnerships" in topics("news_and_sentiment")
    assert {"Maximum drawdown", "Alternative scenarios"} <= topics("risk_assessment")
    tables = [t.title for t in report.section("fundamental_analysis").tables]
    assert tables == ["Historical performance (newest first)", "Peer comparison"]
    [event] = [s for s in report.section("news_and_sentiment").statements if "wins deal" in s.text]
    assert "Could not be verified" in event.text and "Why it may be relevant" in event.text
    [article] = report.section("news_and_sentiment").news
    assert (article.published_at, article.sentiment) == (NOW, "positive")


async def test_a_missing_required_value_makes_the_section_partial(
    report: ResearchReportDoc,
) -> None:
    section = report.section("fundamental_analysis")
    assert section.status == "partial"
    assert "Debt to equity: insufficient_history" in (section.unavailable_reason or "")
    gap = next(s for s in section.statements if s.text.startswith("Debt to equity"))
    assert gap.kind == "limitation" and "not available" in gap.text


async def test_no_peers_says_why() -> None:
    stored = outputs()
    stored["fundamental"]["peer_comparison"] = None
    section = (await build(research(stored))).document.section("fundamental_analysis")
    [line] = [s.text for s in section.statements if s.topic == "Peer comparison"]
    assert line.startswith("Peer comparison not available: no peer companies")


SECTION_OF = {
    "fundamental": "fundamental_analysis",
    "technical": "technical_analysis",
    "news": "news_and_sentiment",
    "risk": "risk_assessment",
}


@pytest.mark.parametrize("agent", list(SECTION_OF))
async def test_an_unavailable_agent_leaves_only_the_reason(agent: str) -> None:
    b = await build(research(outputs(), {agent: "timed out (TimeoutError)"}))
    section = b.document.section(SECTION_OF[agent])  # type: ignore[arg-type]
    assert section.status == "unavailable"
    assert section.unavailable_reason == "timed out (TimeoutError)"
    assert not (section.statements or section.tables or section.charts or section.news)
    assert section.explanation is None
    assert b.status == "partial" and b.document.meta.overall_status == "partial"
    assert "Not available: timed out" in b.markdown
    assert b.document.completeness < 1


async def test_conflicts_are_always_shown_with_both_sides(report: ResearchReportDoc) -> None:
    doc = research(outputs())
    items = report.section("conflicting_findings").conflicts
    assert len(items) == len(doc.conflicts) >= 2
    for item, conflict in zip(items, doc.conflicts, strict=True):
        shown = [s.statement for s in item.sides]
        assert conflict.finding_a.statement in shown and conflict.finding_b.statement in shown
        assert item.why_it_matters == conflict.needs_attention_because
    md = to_markdown(report)
    assert "Trend up" in md and "Profit down" in md


# ------------------------------------------------------------------ sources


async def test_every_fact_is_cited_and_every_source_is_listed(report: ResearchReportDoc) -> None:
    ids = {s.source_id for s in report.sources}
    claims = [
        s for sec in report.sections for s in sec.statements if s.kind in ("fact", "calculated")
    ]
    assert claims and all(s.values or s.source_ids for s in claims)
    assert all(set(s.source_ids) <= ids for s in claims)
    assert report.citation_coverage == 1.0
    keys = [(s.url, s.retrieved_at) for s in report.sources]
    assert len(keys) == len(set(keys))
    assert all(s.used_in_sections for s in report.sources)
    news = next(s for s in report.sources if s.source_type == "news")
    assert (news.url, news.published_at) == ("https://news.example.com/a", NOW)


def test_a_fact_without_support_is_rejected() -> None:
    with pytest.raises(ValidationError, match="without a source or metric"):
        Statement(text="Revenue doubled.", kind="fact")


async def test_source_ids_stay_the_same_when_regenerated() -> None:
    a, b = [(await build(research(outputs()))).document.sources for _ in range(2)]
    assert [s.source_id for s in a] == [s.source_id for s in b]


# ------------------------------------------------------------------ exports


async def test_markdown_has_all_headings_sources_and_dates(built: BuiltReport) -> None:
    md, report = built.markdown, built.document
    for title in SECTION_TITLES.values():
        assert f"## {title}" in md
    for source in report.sources:
        assert source.url and f"]({source.url})" in md
    assert "published 2026-12-04 12:00:00 UTC" in md
    assert "retrieved 2026-12-04 12:00:00 UTC" in md
    assert "| Return on equity (ROE) | 29.80% | 31.20% | -4.49% |" in md
    assert report.disclaimer in md and " [1]" in md


async def test_pdf_opens_and_contains_headings_sources_and_disclaimer(built: BuiltReport) -> None:
    assert built.pdf is not None
    pdf = PdfReader(io.BytesIO(built.pdf))
    pages = [p.extract_text() for p in pdf.pages]
    text = " ".join("\n".join(pages).split())
    for title in SECTION_TITLES.values():
        assert title in text
    links = {
        a.get_object()["/A"]["/URI"]
        for p in pdf.pages
        for a in p.get("/Annots", [])
        if "/URI" in a.get_object().get("/A", {})
    }
    for source in built.document.sources:
        assert source.url and source.url in links and source.url in text
    assert all(built.document.disclaimer in p for p in pages)  # footer of every page
    assert all(f"Page {i}" in p for i, p in enumerate(pages, 1))
    assert "Contents" in pages[0] and "Infosys Limited" in pages[0]


async def test_untrusted_text_cannot_add_markup() -> None:
    stored = outputs()
    evil = "<script>alert(1)</script> [x](javascript:alert(1)) <b>"
    stored["news_sentiment"]["articles"][0]["headline"] = evil
    b = await build(research(stored))
    assert "<script>" not in b.markdown and "[x](javascript" not in b.markdown
    assert b.pdf is not None  # escaped, so ReportLab does not parse it as tags
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(b.pdf)).pages)
    assert "<script>" in text  # shown as plain text


async def test_a_failed_pdf_keeps_the_rest(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_: Any) -> bytes:
        raise RuntimeError("no fonts")

    monkeypatch.setattr("app.reports.service.to_pdf", boom)
    b = await build(research(outputs()))
    assert b.pdf is None and b.status == "partial" and b.pdf_error
    assert b.markdown.startswith("# ")


# ------------------------------------------------------------------ LLM text


def reply(text: str, _system: str, _user: str) -> dict[str, Any]:
    return {"summary_text": text}


async def test_llm_text_with_a_new_number_or_advice_is_replaced() -> None:
    for bad in ("Revenue reached 987654.", "You should buy this stock."):
        b = await build_report(research(outputs()), fake_llm(partial(reply, bad))[0], now=NOW)
        for section in b.document.sections:
            assert bad not in (section.explanation or "")
            assert section.explanation_method != "llm"
        assert b.document.warnings


async def test_llm_text_built_from_the_statements_is_used() -> None:
    good = "The statements below describe past results."
    b = await build_report(research(outputs()), fake_llm(partial(reply, good))[0], now=NOW)
    section = b.document.section("technical_analysis")
    assert (section.explanation, section.explanation_method) == (good, "llm")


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
    assert "Not available: timed out after 120 s" in (await build(doc)).markdown


@pytest.mark.parametrize(
    ("value", "unit", "text"),
    [
        (20158000000.0, "USD", "USD 20.16 billion"),
        (3500000.0, "USD", "USD 3.50 million"),
        (4516485900000.0, "INR", "INR 4,51,648.59 crore"),
        (250000.0, "INR", "INR 2.50 lakh"),
        (1115.0, "INR", "INR 1,115.00"),
        (-40.43, "%", "-40.43%"),
        (None, "%", "Not available"),
    ],
)
def test_number_formats(value: float | None, unit: str, text: str) -> None:
    assert show(value, unit) == text
