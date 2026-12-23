"""Builds the seven report sections from a ConsolidatedResearch.

Deterministic: every number is copied from a stored field (MetricRef) and every sentence is
either a template around those values or text an agent already stored. The optional LLM text is
added afterwards by explain.py. A section whose agent is unavailable holds only the reason.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

from app.agents.common.schemas import DISCLAIMER, AgentOutputBase
from app.agents.fundamental.schemas import FundamentalOutput
from app.agents.news_sentiment.schemas import CorporateEvent, NewsSentimentOutput
from app.agents.risk.schemas import FinancialRisk, RiskOutput
from app.agents.technical.schemas import TechnicalOutput
from app.supervisor.consolidate import ConsolidatedResearch
from app.supervisor.state import AgentName

from .format import CURRENCIES, NA, label, show
from .models import (
    SECTION_TITLES,
    ChartRef,
    ConflictItem,
    ConflictSide,
    MetricRef,
    NewsItem,
    ReportMeta,
    ReportTable,
    ResearchReportDoc,
    Section,
    SectionId,
    Statement,
    StatementKind,
    citation_coverage,
    completeness,
)
from .sources import SourceBook

TECHNICAL_NOTE = (
    "Technical indicators describe historical conditions and cannot guarantee future price "
    "movements."
)
AGENT_LABEL: dict[str, str] = {
    "fundamental": "Fundamental",
    "technical": "Technical",
    "news": "News & Sentiment",
    "news_sentiment": "News & Sentiment",
    "risk": "Risk",
}
PRICE_BASED = {"pe_ratio", "pb_ratio", "market_cap"}
# topic -> metrics, in reading order. History rows come first in "Revenue and earnings".
FUNDAMENTAL_TOPICS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "Revenue and earnings",
        (
            "revenue_growth_yoy",
            "revenue_cagr",
            "net_income_growth",
            "eps_diluted",
            "eps_diluted_growth",
        ),
    ),
    (
        "Profitability",
        ("gross_margin", "operating_margin", "net_margin", "roe", "roa", "fcf_margin"),
    ),
    ("Debt levels", ("debt_to_equity", "net_debt", "interest_coverage")),
    ("Financial stability", ("current_ratio", "free_cash_flow", "ocf_to_net_income")),
    ("Valuation", ("pe_ratio", "pb_ratio", "market_cap")),
)
FUNDAMENTAL_REQUIRED = ("net_margin", "roe", "debt_to_equity", "pe_ratio", "pb_ratio")
TECHNICAL_TOPICS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Price trend", ("close", "trend_slope")),
    ("SMA", ("sma_5", "sma_20", "sma_50", "sma_200")),
    ("EMA", ("ema_12", "ema_20", "ema_26", "ema_50")),
    ("RSI", ("rsi_14",)),
    ("MACD", ("macd_line", "macd_signal", "macd_histogram")),
    ("Historical volatility", ("hv_20", "hv_60", "hv_full_period", "hv_20_median_1y")),
)
TECHNICAL_REQUIRED = ("sma_20", "sma_50", "ema_12", "ema_26", "rsi_14", "macd_line", "hv_20")
RISK_TOPICS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Volatility", ("volatility_annualised", "benchmark_volatility_annualised", "beta")),
    ("Maximum drawdown", ("max_drawdown_pct", "current_drawdown_pct")),
    ("Daily loss measures", ("var_95_1d_pct", "cvar_95_1d_pct", "worst_day_pct")),
)
# Why an event type can matter to someone researching the company. General background, not a
# claim about this company or its price.
EVENT_RELEVANCE: dict[str, str] = {
    "earnings_results": "Results show how revenue and profit actually developed.",
    "guidance": "Guidance is management's own view of coming periods and is not a fact.",
    "acquisition_merger": "Acquisitions can change size, debt and the business mix.",
    "partnership_contract": "Contracts and partnerships can affect future revenue sources.",
    "product_launch": "New products can change what the company sells and to whom.",
    "management_change": "Leadership changes can lead to changes in strategy.",
    "regulatory_legal": "Regulatory and legal matters can bring costs or restrictions.",
    "dividend_buyback": "Dividends and buybacks change how cash is used.",
    "credit_rating": "Rating changes can affect borrowing costs.",
    "layoffs_restructuring": "Restructuring can change costs and capacity.",
    "other": "It was reported about the company in the analysis window.",
}
EVENT_TOPICS: dict[str, str] = {
    "earnings_results": "Earnings",
    "guidance": "Earnings",
    "acquisition_merger": "Acquisitions and partnerships",
    "partnership_contract": "Acquisitions and partnerships",
    "regulatory_legal": "Regulatory developments",
}


# ------------------------------------------------------------------ helpers


def metric_ref(agent: AgentName, out: AgentOutputBase, name: str) -> MetricRef | None:
    m = out.metric(name)
    if m is None:
        return None
    return MetricRef(
        agent=agent,
        metric=name,
        label=label(name),
        value=m.value,
        unit=m.unit,
        period=m.period,
        display=show(m.value, m.unit),
        reason=m.reason,
    )


def path_ref(
    agent: AgentName,
    path: str,
    text: str,
    value: float | None,
    unit: str | None,
    period: str | None = None,
) -> MetricRef:
    return MetricRef(
        agent=agent,
        path=path,
        label=text,
        value=value,
        unit=unit,
        period=period,
        display=show(value, unit),
    )


def value_statement(ref: MetricRef, topic: str, source_ids: list[str]) -> Statement:
    """'Net margin: 16.44% (FY ending 2026-03-31).' or a limitation that says why not."""
    if ref.value is None:
        return Statement(
            text=f"{ref.label}: not available ({ref.reason or 'no value stored'}).",
            kind="limitation",
            topic=topic,
        )
    when = f" ({ref.period})" if ref.period else ""
    return Statement(
        text=f"{ref.label}: {ref.display}{when}.",
        kind="calculated",
        topic=topic,
        values=[ref],
        source_ids=source_ids,
    )


def _say(kind: StatementKind, topic: str, text: str, ids: list[str] | None = None) -> Statement:
    if kind in ("fact", "calculated") and not ids:
        # Never presented as a sourced fact when the agent stored no provenance.
        kind, text = "limitation", f"{text} (source not recorded)"
    return Statement(text=text, kind=kind, topic=topic, source_ids=ids or [])


def unavailable(section_id: SectionId, reason: str) -> Section:
    return Section(
        id=section_id,
        title=SECTION_TITLES[section_id],
        status="unavailable",
        unavailable_reason=reason,
    )


def _finish(section_id: SectionId, missing: list[str], **content: object) -> Section:
    return Section(
        id=section_id,
        title=SECTION_TITLES[section_id],
        status="partial" if missing else "complete",
        unavailable_reason="; ".join(missing) or None,
        **content,  # type: ignore[arg-type]
    )


def _missing_metrics(out: AgentOutputBase, names: Iterable[str]) -> list[str]:
    missing = []
    for name in names:
        m = out.metric(name)
        if m is None or m.value is None:
            missing.append(f"{label(name)}: {(m.reason if m else None) or 'no value stored'}")
    return missing


# ------------------------------------------------------------------ A-E


def company_overview(doc: ConsolidatedResearch, book: SourceBook) -> Section:
    p = doc.company_profile
    listing = book.market or book.profile or book.statements
    ids = book.profile
    st: list[Statement] = []
    quoted = f", quoted in {doc.currency}" if doc.currency else ""
    line = f"{doc.company} is listed on {doc.market} under the ticker {doc.ticker}{quoted}."
    st.append(_say("fact" if listing else "limitation", "Listing", line, listing[:1]))
    missing: list[str] = []
    fields = (
        ("Sector", p.sector if p else None),
        ("Industry", p.industry if p else None),
        ("Country", p.country if p else None),
        ("Website", p.website if p else None),
        ("Description", p.description if p else None),
    )
    for name, value in fields:
        if value and ids:
            st.append(
                _say("fact", name, value if name == "Description" else f"{name}: {value}.", ids)
            )
        elif name in ("Sector", "Industry", "Description"):
            st.append(_say("limitation", name, f"{name}: not available from the provider."))
            missing.append(f"{name.lower()} not available")
    return _finish("company_overview", missing, statements=st)


def fundamental_analysis(out: FundamentalOutput, book: SourceBook) -> Section:
    st: list[Statement] = []
    missing = _missing_metrics(out, FUNDAMENTAL_REQUIRED)
    rows = {r.metric: (i, r) for i, r in enumerate(out.history)}
    for name in ("total_revenue", "net_income"):
        if name in rows and rows[name][1].values and rows[name][1].values[0].value is not None:
            i, row = rows[name]
            point = row.values[0]
            ref = path_ref(
                "fundamental",
                f"/history/{i}/values/0/value",
                label(name),
                point.value,
                row.unit,
                f"period ending {point.period_end.isoformat()}",
            )
            st.append(
                Statement(
                    text=f"{ref.label}: {ref.display} ({ref.period}), as reported.",
                    kind="fact",
                    topic="Revenue and earnings",
                    values=[ref],
                    source_ids=book.statements or book.market,
                )
            )
        else:
            missing.append(f"{label(name)}: not reported")
    for topic, names in FUNDAMENTAL_TOPICS:
        for name in names:
            metric = metric_ref("fundamental", out, name)
            if metric is None:
                continue
            ids = book.statements or book.market
            if name in PRICE_BASED:
                ids = [*book.market, *book.statements]
                if name != "market_cap":
                    ids += book.rates
            st.append(value_statement(metric, topic, ids))
    for f in out.findings:
        st.append(_say("interpretation", "Findings", _sentence(f.title, f.detail), book.statements))
    if out.currency_check and out.currency_check.note:
        st.append(_say("limitation", "Currency", out.currency_check.note, book.rates))
    tables = [_history_table(out)] if out.history else []
    if not out.history:
        missing.append("historical performance: no annual statements")
    peers = _peer_table(out)
    if peers:
        tables.append(peers)
        pc = out.peer_comparison
        symbols = ", ".join(p.symbol for p in pc.peers) if pc else ""
        basis = f" (chosen by: {pc.basis})" if pc and pc.basis else ""
        st.append(_say("fact", "Peer comparison", f"Compared with {symbols}{basis}.", book.peers))
    else:
        note = out.peer_comparison.note if out.peer_comparison else None
        reason = note or "no peer companies with stored statements in the same industry"
        st.append(
            _say(
                "limitation",
                "Peer comparison",
                f"Peer comparison not available: {reason.rstrip('.')}.",
            )
        )
    return _finish("fundamental_analysis", missing, statements=st, tables=tables)


def _sentence(title: str, detail: str) -> str:
    title = title.rstrip(".") + "."
    return title if not detail or detail.rstrip(".") + "." == title else f"{title} {detail}"


def _history_table(out: FundamentalOutput) -> ReportTable:
    periods = sorted({v.period_end for r in out.history for v in r.values}, reverse=True)[:5]
    rows: list[list[MetricRef | str]] = []
    for i, r in enumerate(out.history):
        cells: list[MetricRef | str] = [label(r.metric)]
        by_period = {v.period_end: (j, v) for j, v in enumerate(r.values)}
        for p in periods:
            j, v = by_period.get(p, (None, None))
            if v is None:
                cells.append(NA)
                continue
            path = f"/history/{i}/values/{j}/value"
            cells.append(
                path_ref("fundamental", path, label(r.metric), v.value, r.unit, p.isoformat())
            )
        cells.append(
            path_ref("fundamental", f"/history/{i}/change_pct", "Change", r.change_pct, "%")
        )
        rows.append(cells)
    return ReportTable(
        title="Historical performance (newest first)",
        columns=["Metric", *(p.isoformat() for p in periods), "Change vs previous"],
        rows=rows,
    )


def _peer_table(out: FundamentalOutput) -> ReportTable | None:
    pc = out.peer_comparison
    if pc is None or not any(v is not None for v in pc.peer_median.values()):
        return None
    rows: list[list[MetricRef | str]] = []
    for k in pc.company:
        if pc.peer_median.get(k) is None:
            continue
        m = out.metric(k)
        unit = m.unit if m else None
        rows.append(
            [
                label(k),
                path_ref(
                    "fundamental",
                    f"/peer_comparison/company/{k}",
                    label(k),
                    pc.company.get(k),
                    unit,
                ),
                path_ref(
                    "fundamental",
                    f"/peer_comparison/peer_median/{k}",
                    label(k),
                    pc.peer_median.get(k),
                    unit,
                ),
                str(pc.position.get(k, "")),
            ]
        )
    names = ", ".join(f"{p.symbol} ({p.exchange})" for p in pc.peers)
    return ReportTable(
        title="Peer comparison",
        columns=["Metric", "Company", "Peer median", "Position"],
        rows=rows,
        note=f"Peers: {names}. {pc.note or ''}".strip(),
    )


def technical_analysis(out: TechnicalOutput, book: SourceBook, charts: list[ChartRef]) -> Section:
    st: list[Statement] = []
    if out.trend:
        st.append(
            _say(
                "calculated",
                "Price trend",
                f"The price trend over the trend window is classified as {out.trend}.",
                book.market,
            )
        )
    for topic, names in TECHNICAL_TOPICS:
        for name in names:
            ref = metric_ref("technical", out, name)
            if ref is not None:
                st.append(value_statement(ref, topic, book.market))
    for f in out.findings:
        st.append(
            _say(
                "interpretation", "Identified conditions", _sentence(f.title, f.detail), book.market
            )
        )
    st.append(_say("limitation", "Note", TECHNICAL_NOTE))
    missing = _missing_metrics(out, TECHNICAL_REQUIRED)
    shown = [c for c in charts if c.id != "drawdown"]
    return _finish("technical_analysis", missing, statements=st, charts=shown)


def _event_statement(e: CorporateEvent, book: SourceBook) -> Statement:
    when = f" ({e.earliest_published_at.date().isoformat()})" if e.earliest_published_at else ""
    text = f"{e.title.rstrip('.')}{when}. {e.confirmation}."
    if e.verification == "unverified":
        text += " Could not be verified"
        text += f": {'; '.join(e.unverified_reasons)}." if e.unverified_reasons else "."
    text += f" Why it may be relevant: {EVENT_RELEVANCE[e.event_type]}"
    ids = [book.by_url[s.url] for s in e.sources if s.url in book.by_url]
    topic = "Official announcements" if e.official_confirmed else EVENT_TOPICS.get(e.event_type)
    return _say("fact" if ids else "limitation", topic or "Other events", text, ids)


OFFICIAL_SOURCES = {
    "sec_edgar_filings": "SEC EDGAR filings",
    "nse_announcements": "NSE announcements",
    "bse_announcements": "BSE announcements",
    "investor_relations_rss": "investor relations feeds",
}


def _official_gaps(out: NewsSentimentOutput) -> list[str]:
    names = [g.reason.split(":")[0] for g in out.data_gaps if g.field == "news_source"]
    return [OFFICIAL_SOURCES[n] for n in names if n in OFFICIAL_SOURCES]


def news_and_sentiment(out: NewsSentimentOutput, book: SourceBook) -> Section:
    st: list[Statement] = []
    news_ids = list(dict.fromkeys(book.by_url.values()))
    missing: list[str] = []
    items: list[NewsItem] = []
    for a in out.articles:
        items.append(
            NewsItem(
                headline=a.headline,
                summary=a.summary,
                source_name=a.source_name or a.provider,
                source_type=a.source_type,
                url=a.url,
                published_at=a.published_at,
                sentiment=a.sentiment,
                confidence=a.confidence,
                source_id=book.by_url[a.url],
            )
        )
        if a.published_at is None:
            st.append(
                _say(
                    "limitation", "Recent news", f"No publication date was given for: {a.headline}"
                )
            )
    if out.articles:
        for name in (
            "article_count",
            "positive_count",
            "negative_count",
            "neutral_count",
            "sentiment_score",
        ):
            ref = metric_ref("news", out, name)
            if ref is not None:
                st.append(value_statement(ref, "Sentiment", news_ids))
        if (score := out.metric("sentiment_score")) is None or score.value is None:
            missing.append("sentiment could not be scored")
    else:
        reason = out.news_reason or "no relevant articles were found"
        missing.append(reason)
        st.append(_say("limitation", "Recent news", f"No recent news is shown: {reason}."))
    st += [_event_statement(e, book) for e in out.corporate_events]
    found = {s.topic for s in st}
    if "Official announcements" not in found and (lost := _official_gaps(out)):
        missing.append(f"official sources not searched: {', '.join(lost)}")
    for topic in (
        "Official announcements",
        "Earnings",
        "Acquisitions and partnerships",
        "Regulatory developments",
    ):
        if topic not in found:
            st.append(
                _say("limitation", topic, f"{topic}: none found in the sources that were searched.")
            )
    return _finish("news_and_sentiment", missing, statements=st, news=items)


def _risk_sources(item: FinancialRisk, book: SourceBook) -> list[str]:
    times = {e.retrieved_at for e in item.evidence if e.retrieved_at}
    exact = [e.source_id for e in book.entries.values() if e.retrieved_at in times]
    return exact or book.statements or book.market


def risk_assessment(out: RiskOutput, book: SourceBook, charts: list[ChartRef]) -> Section:
    st: list[Statement] = []
    missing = _missing_metrics(out, ("volatility_annualised", "max_drawdown_pct"))
    price_ids = [*book.market, *book.benchmark]
    if out.overall_risk:
        o = out.overall_risk
        ref = path_ref("risk", "/overall_risk/score", "Overall risk score", o.score, "points")
        text = f"Overall historical risk level: {o.level} ({o.score} of {o.max_score} points)."
        st.append(
            Statement(
                text=text,
                kind="calculated",
                topic="Overall risk",
                values=[ref],
                source_ids=price_ids,
            )
        )
    for topic, names in RISK_TOPICS:
        for name in names:
            metric = metric_ref("risk", out, name)
            if metric is not None:
                ids = price_ids if name in ("beta",) or "benchmark" in name else book.market
                st.append(value_statement(metric, topic, ids))
    hv = out.historical_volatility
    if hv and hv.label:
        text = f"Volatility is {hv.label}: {hv.label_reason}."
        st.append(_say("interpretation", "Volatility", text, price_ids))
    mdd = out.maximum_drawdown
    if mdd and mdd.peak_date and mdd.trough_date:
        text = (
            f"The largest fall ran from {mdd.peak_date.isoformat()} to "
            f"{mdd.trough_date.isoformat()}: {mdd.recovery_status or 'recovery not known'}."
        )
        st.append(_say("calculated", "Maximum drawdown", text, book.market))
    outcome = {
        "identified": "identified",
        "not_identified": "not identified",
        "cannot_confirm": "cannot be confirmed",
    }
    for item in out.financial_risks:
        severity = f" ({item.severity})" if item.severity else ""
        text = f"{item.name}: {outcome[item.status]}{severity}. {item.reason}"
        if item.status == "cannot_confirm":
            st.append(_say("limitation", "Financial risks", text))
            missing.append(f"{item.name} cannot be confirmed")
        else:
            st.append(_say("calculated", "Financial risks", text, _risk_sources(item, book)))
    sector = out.sector_risks
    if sector is None or not sector.available:
        reason = (sector.reason if sector else None) or "sector not available"
        st.append(_say("limitation", "Sector risks", f"Sector risks cannot be assessed: {reason}."))
        missing.append("sector risks could not be assessed")
    else:
        for r in sector.items:
            ids = [book.by_url[a.url] for a in r.articles if a.url in book.by_url]
            if r.status == "supported_by_news" and ids:
                text = f"{r.category.capitalize()}: {r.theme} Supported by recent news."
                st.append(_say("interpretation", "Sector risks", text, ids))
            else:
                text = f"{r.category.capitalize()}: {r.theme} General sector consideration."
                st.append(_say("interpretation", "Sector risks", text))
    for issue in out.missing_or_outdated:
        text = f"{issue.title.rstrip('.')}: {issue.detail}"
        st.append(_say("limitation", "Missing or outdated information", text))
        if issue.kind == "unavailable":
            missing.append(issue.title)
    for sc in out.scenarios:
        text = f"{sc.title}: {sc.description} {sc.label}"
        st.append(_say("interpretation", "Alternative scenarios", text))
    if out.uncertainty:
        st += [
            _say("limitation", "Uncertainty and limitations", t)
            for t in dict.fromkeys([*out.uncertainty.uncertain, *out.uncertainty.limitations])
        ]
    tables = []
    if out.overall_risk:
        tables.append(
            ReportTable(
                title="Overall risk score",
                columns=["Component", "Points", "Maximum", "Basis"],
                rows=[
                    [
                        label(c.name),
                        path_ref(
                            "risk",
                            f"/overall_risk/score_breakdown/{i}/points",
                            label(c.name),
                            c.points,
                            None,
                        ),
                        path_ref(
                            "risk",
                            f"/overall_risk/score_breakdown/{i}/max_points",
                            label(c.name),
                            c.max_points,
                            None,
                        ),
                        c.detail,
                    ]
                    for i, c in enumerate(out.overall_risk.score_breakdown)
                ],
            )
        )
    shown = [c for c in charts if c.id == "drawdown"]
    return _finish("risk_assessment", missing, statements=st, tables=tables, charts=shown)


# ------------------------------------------------------------------ F, G


def conflicting_findings(doc: ConsolidatedResearch) -> Section:
    """Every conflict, with every side. An unavailable agent makes this section partial,
    because some comparisons could not be made."""
    items = [
        ConflictItem(
            type=c.type,
            topic=c.topic.replace("_", " "),
            severity=c.severity,
            sides=[
                ConflictSide(agent=s.agent, statement=s.statement, evidence=s.evidence)
                for s in (c.finding_a, c.finding_b, *c.other_findings)
            ],
            why_it_matters=c.needs_attention_because,
            reported_by=list(c.reported_by),
        )
        for c in doc.conflicts
    ]
    if len(doc.outputs()) < 2 and not items:
        return unavailable(
            "conflicting_findings", "at least two agents are needed to compare findings"
        )
    st = []
    if not items:
        st.append(
            _say(
                "interpretation",
                "Conflicts",
                "No conflicting findings were detected between the available agents and sources.",
            )
        )
    missing = [
        f"no comparison with {AGENT_LABEL[u.agent]} ({u.reason})" for u in doc.unavailable_sections
    ]
    return _finish("conflicting_findings", missing, statements=st, conflicts=items)


def sources_and_limitations(doc: ConsolidatedResearch, book: SourceBook) -> Section:
    if not book.entries:
        return unavailable("sources_and_limitations", "no source was stored for this research")
    st: list[Statement] = []
    for u in doc.unavailable_sections:
        st.append(
            _say(
                "limitation",
                "Missing information",
                f"{AGENT_LABEL[u.agent]} analysis: not available ({u.reason}).",
            )
        )
    for agent, out in doc.outputs().items():
        for g in out.data_gaps:
            text = f"{AGENT_LABEL[agent]}: {label(g.field)}: {g.reason.rstrip('.')}. {g.impact[:1].upper()}{g.impact[1:]}"
            st.append(_say("limitation", "Missing information", text.rstrip(".") + "."))
    confidence = doc.risk.data_confidence if doc.risk else None
    if confidence:
        text = f"Confidence in the data: {confidence.level} ({confidence.score:g} of 100 points)."
        st.append(_say("limitation", "Overall uncertainty", text))
    n = len(doc.conflicts)
    text = (
        "Some findings point in different directions; see Conflicting Findings."
        if n
        else "The available findings were not found to contradict each other."
    )
    st.append(_say("limitation", "Overall uncertainty", text))
    st.append(
        _say(
            "limitation",
            "Data limitations",
            "All values describe the past, as retrieved at the times listed for each source.",
        )
    )
    return _finish("sources_and_limitations", [], statements=st)


# ------------------------------------------------------------------ report


def build_sections(
    doc: ConsolidatedResearch, book: SourceBook, charts: list[ChartRef]
) -> list[Section]:
    f, t, n, r = doc.fundamental, doc.technical, doc.news, doc.risk
    why = doc.unavailable_reason
    sections = [
        company_overview(doc, book),
        fundamental_analysis(f, book)
        if f
        else unavailable("fundamental_analysis", why("fundamental")),
        technical_analysis(t, book, charts)
        if t
        else unavailable("technical_analysis", why("technical")),
        news_and_sentiment(n, book) if n else unavailable("news_and_sentiment", why("news")),
        risk_assessment(r, book, charts) if r else unavailable("risk_assessment", why("risk")),
        conflicting_findings(doc),
        sources_and_limitations(doc, book),
    ]
    for s in sections:
        cited = [i for st in s.statements for i in st.source_ids]
        book.mark_used(s.id, cited + [item.source_id for item in s.news])
    return sections


def assemble(
    doc: ConsolidatedResearch,
    sections: list[Section],
    book: SourceBook,
    *,
    executive_summary: str,
    method: str,
    warnings: list[str],
    now: datetime,
) -> ResearchReportDoc:
    sources = book.all()
    times = [s.retrieved_at for s in sources]
    return ResearchReportDoc(
        title=f"{doc.company} ({doc.ticker}, {doc.market}): research report",
        meta=ReportMeta(
            task_id=doc.task_id,
            company=doc.company,
            ticker=doc.ticker,
            exchange=doc.market,
            currency=doc.currency if doc.currency in CURRENCIES else None,
            analysis_period=doc.analysis_period,
            overall_status=doc.overall_status,
            generated_at=now,
            data_retrieved_from=min(times, default=None),
            data_retrieved_to=max(times, default=None),
        ),
        executive_summary=executive_summary,
        executive_summary_method=method,  # type: ignore[arg-type]
        sections=sections,
        sources=sources,
        completeness=completeness(sections),
        citation_coverage=citation_coverage(sections, sources),
        warnings=warnings,
        disclaimer=DISCLAIMER,
    )
