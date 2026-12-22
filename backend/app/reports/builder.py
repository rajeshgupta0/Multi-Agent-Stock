"""Build a Report from a task's ConsolidatedResearch and its summary (no new numbers).

ConsolidatedResearch is the only source of content; the other arguments are cover-page facts
about the task itself (who asked, when)."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import Any

from app.agents.common.schemas import DISCLAIMER, AgentOutputBase, MetricValue
from app.agents.fundamental.schemas import FundamentalOutput
from app.agents.news_sentiment.schemas import NewsSentimentOutput
from app.agents.risk.schemas import RiskOutput
from app.agents.technical.schemas import TechnicalOutput
from app.supervisor.consolidate import ConsolidatedResearch
from app.supervisor.progress import AGENT_STAGE

from .model import (
    Cell,
    Cover,
    Image,
    MethodEntry,
    Num,
    Report,
    Section,
    SourceEntry,
    Table,
    Text,
)
from .summary import ReportSummary

AGENT_LABEL = {
    "fundamental": "Fundamental",
    "technical": "Technical",
    "news_sentiment": "News & Sentiment",
    "risk": "Risk",
    "news": "News & Sentiment",  # the Supervisor's short name
}
NA = "Not available"
CURRENCIES = {"INR", "USD"}

ChartRenderer = Callable[[str, dict[str, Any]], Image]


# ------------------------------------------------------------------ formatting


def fmt(value: float | None, unit: str | None) -> str:
    if value is None:
        return NA
    u = (unit or "").strip()
    if u.startswith("%"):
        return f"{value:,.2f}%{u[1:]}"
    if u in CURRENCIES:
        return f"{u} {value:,.2f}"
    if u in ("count", "articles", "days", "trading days", "bars") or u.endswith("days"):
        return f"{value:,.0f} {u}".strip() if float(value).is_integer() else f"{value:,.2f} {u}"
    if abs(value) >= 1e6:
        return f"{value:,.0f} {u}".strip()
    return f"{value:,.4g} {u}".strip() if abs(value) < 1 else f"{value:,.2f} {u}".strip()


def metric_num(agent: str, m: MetricValue) -> Num:
    return Num(value=m.value, unit=m.unit, agent=agent, metric=m.name, display=fmt(m.value, m.unit))


def path_num(agent: str, path: str, value: float | None, unit: str | None) -> Num:
    return Num(value=value, unit=unit, agent=agent, path=path, display=fmt(value, unit))


def label(name: str) -> str:
    return name.replace("_", " ").replace(" pct", " %").strip().capitalize()


def metrics_table(
    agent: str, out: AgentOutputBase, title: str, names: Iterable[str] | None = None
) -> Table:
    wanted = list(names) if names is not None else [m.name for m in out.metrics]
    rows: list[list[Cell]] = []
    for name in wanted:
        m = out.metric(name)
        if m is None:
            continue
        rows.append(
            [
                Text(text=label(m.name)),
                metric_num(agent, m),
                Text(text=m.period or ""),
                Text(text=m.reason or ("" if m.status == "ok" else m.status)),
            ]
        )
    return Table(title=title, columns=["Metric", "Value", "Period", "Note"], rows=rows)


def findings_bullets(out: AgentOutputBase) -> list[Text]:
    return [
        Text(text=f"{f.title} — {f.detail}" if f.detail and f.detail != f.title else f.title)
        for f in out.findings
    ]


def gaps_notes(out: AgentOutputBase) -> list[str]:
    notes = [f"{g.field}: {g.reason}" for g in out.data_gaps]
    notes += out.warnings
    if out.status == "failed":
        notes.insert(0, f"This agent failed: {out.error or 'unknown error'}")
    return notes


def unavailable(section_id: str, title: str, reason: str) -> Section:
    return Section(id=section_id, title=title, paragraphs=[f"Not available: {reason}"])


def conflicts_table(doc: ConsolidatedResearch) -> Table:
    def side(agent: str, statement: str) -> str:
        return f"{statement} ({AGENT_LABEL.get(agent, agent)})"

    return Table(
        title="Conflicting findings (both sides kept, not resolved)",
        columns=["Type", "Finding A (agent)", "Finding B (agent)", "Why it needs attention"],
        rows=[
            [
                Text(text=c.type.replace("_", " ")),
                Text(text=side(c.finding_a.agent, c.finding_a.statement)),
                Text(
                    text="; ".join(
                        side(x.agent, x.statement) for x in (c.finding_b, *c.other_findings)
                    )
                ),
                Text(text=c.needs_attention_because),
            ]
            for c in doc.conflicts
        ],
    )


# ------------------------------------------------------------------ sections


def fundamental_section(out: FundamentalOutput) -> Section:
    s = Section(id="fundamental", title="Fundamental Analysis", paragraphs=[out.summary_text])
    s.tables.append(metrics_table("fundamental", out, "Ratios and key figures"))
    if out.history:
        periods: list[str] = []
        for hist in out.history:
            for p in hist.values:
                key = p.period_end.isoformat()
                if key not in periods:
                    periods.append(key)
        periods = periods[:5]
        rows: list[list[Cell]] = []
        for i, row in enumerate(out.history):
            by_period = {p.period_end.isoformat(): (j, p) for j, p in enumerate(row.values)}
            cells: list[Cell] = [Text(text=label(row.metric))]
            for key in periods:
                if key in by_period:
                    j, p = by_period[key]
                    cells.append(
                        path_num("fundamental", f"/history/{i}/values/{j}/value", p.value, row.unit)
                    )
                else:
                    cells.append(Text(text=NA))
            cells.append(
                path_num("fundamental", f"/history/{i}/change_pct", row.change_pct, "%")
                if row.change_pct is not None
                else Text(text=NA)
            )
            rows.append(cells)
        s.tables.append(
            Table(
                title="Historical comparison (newest first)",
                columns=["Metric", *periods, "Change vs previous"],
                rows=rows,
            )
        )
    pc = out.peer_comparison
    if pc and pc.company:
        keys = list(pc.company)
        peer_rows: list[list[Cell]] = []
        for k in keys:
            peer_row: list[Cell] = [
                Text(text=label(k)),
                path_num("fundamental", f"/peer_comparison/company/{k}", pc.company.get(k), None),
                path_num(
                    "fundamental", f"/peer_comparison/peer_median/{k}", pc.peer_median.get(k), None
                ),
                Text(text=pc.position.get(k, "n/a") if pc.position else "n/a"),
            ]
            peer_rows.append(peer_row)
        s.tables.append(
            Table(
                title="Peer comparison",
                columns=["Metric", "Company", "Peer median", "Position"],
                rows=peer_rows,
                caption=(pc.note or "")
                + (
                    f" Peers: {', '.join(p.symbol for p in pc.peers)}."
                    if pc.peers
                    else " No peers with data."
                ),
            )
        )
    if out.currency_check and out.currency_check.note:
        s.notes.append(out.currency_check.note)
    s.bullets = findings_bullets(out)
    s.notes += gaps_notes(out)
    return s


def technical_section(out: TechnicalOutput, charts: ChartRenderer | None) -> Section:
    s = Section(id="technical", title="Technical Analysis", paragraphs=[out.summary_text])
    if out.trend:
        s.paragraphs.append(f"Trend classification: {out.trend} (see methodology).")
    s.tables.append(metrics_table("technical", out, "Indicators (latest values)"))
    if out.chart_data and charts is not None:
        s.images.append(charts("technical", out.chart_data.model_dump(mode="json")))
    elif out.chart_data is None:
        s.images.append(
            Image(
                title="Price and moving averages",
                alt="Price chart",
                unavailable_reason="no chart data",
            )
        )
    s.bullets = findings_bullets(out)
    s.notes += gaps_notes(out)
    return s


def news_section(out: NewsSentimentOutput) -> Section:
    s = Section(id="news", title="News & Sentiment", paragraphs=[out.summary_text])
    if not out.news_available:
        s.paragraphs.append(f"No news was available: {out.news_reason or 'no relevant articles'}.")
    s.tables.append(metrics_table("news_sentiment", out, "Sentiment breakdown"))
    if out.corporate_events:
        s.tables.append(
            Table(
                title="Corporate events",
                columns=["Type", "Event", "Confirmation", "Verification", "Sources"],
                rows=[
                    [
                        Text(text=label(e.event_type)),
                        Text(text=e.title, href=e.sources[0].url if e.sources else None),
                        Text(text=e.confirmation),
                        Text(
                            text=e.verification
                            + (" (conflicting reports)" if e.has_conflicts else "")
                        ),
                        Text(text=", ".join(src.source_name or src.url for src in e.sources)),
                    ]
                    for e in out.corporate_events
                ],
            )
        )
    for c in out.conflicts:
        s.tables.append(
            Table(
                title=f"Conflicting reports — {label(c.field)}: {c.event_title}",
                columns=["Source", "Reported value"],
                rows=[
                    [Text(text=v.source, href=v.url), Text(text=v.value)]
                    for v in c.values_by_source
                ],
            )
        )
    if out.articles:
        s.tables.append(
            Table(
                title="Articles analysed",
                columns=["Headline", "Source", "Published (UTC)", "Retrieved (UTC)", "Sentiment"],
                rows=[
                    [
                        Text(text=a.headline, href=a.url),
                        Text(text=a.source_name or a.provider),
                        Text(text=a.published_at.isoformat() if a.published_at else NA),
                        Text(text=a.retrieved_at.isoformat()),
                        Text(
                            text=f"{a.sentiment or NA}{f' ({a.confidence})' if a.confidence else ''}"
                        ),
                    ]
                    for a in out.articles[:25]
                ],
                caption=f"Showing {min(25, len(out.articles))} article(s)."
                if len(out.articles) > 25
                else None,
            )
        )
    s.bullets = findings_bullets(out)
    s.notes += gaps_notes(out)
    return s


def risk_section(out: RiskOutput, charts: ChartRenderer | None) -> Section:
    s = Section(id="risk", title="Risk Assessment", paragraphs=[out.summary_text])
    s.tables.append(metrics_table("risk", out, "Risk metrics"))
    if out.drawdown_chart and charts is not None:
        s.images.append(
            charts(
                "drawdown",
                {
                    **out.drawdown_chart.model_dump(mode="json"),
                    "peak_date": out.drawdown.peak_date.isoformat()
                    if out.drawdown and out.drawdown.peak_date
                    else None,
                    "trough_date": out.drawdown.trough_date.isoformat()
                    if out.drawdown and out.drawdown.trough_date
                    else None,
                },
            )
        )
    if out.risk_flags:
        order = {"high": 0, "medium": 1, "low": 2}
        flags = sorted(enumerate(out.risk_flags), key=lambda t: order[t[1].severity])
        s.tables.append(
            Table(
                title="Risk flags",
                columns=["Severity", "Category", "Flag", "Detail"],
                rows=[
                    [
                        Text(text=f.severity),
                        Text(text=f.category + (" (general)" if f.general else "")),
                        Text(text=f.title),
                        Text(text=f.detail),
                    ]
                    for _, f in flags
                ],
            )
        )
    for sc in out.scenarios:
        s.bullets.append(Text(text=f"Scenario — {sc.title}: {sc.description}"))
    if out.data_confidence:
        dc = out.data_confidence
        dc_rows: list[list[Cell]] = [
            [
                Text(text="Total"),
                path_num("risk", "/data_confidence/score", dc.score, "points"),
                Text(text="out of 100"),
                Text(text=dc.level),
            ]
        ]
        for i, comp in enumerate(dc.components):
            dc_rows.append(
                [
                    Text(text=comp.name),
                    path_num(
                        "risk", f"/data_confidence/components/{i}/points", comp.points, "points"
                    ),
                    path_num(
                        "risk",
                        f"/data_confidence/components/{i}/max_points",
                        comp.max_points,
                        "points",
                    ),
                    Text(text=comp.detail),
                ]
            )
        s.tables.append(
            Table(
                title="Data confidence",
                columns=["Component", "Points", "Max", "Detail"],
                rows=dc_rows,
            )
        )
    s.notes += out.sector_considerations
    s.notes += gaps_notes(out)
    return s


# ------------------------------------------------------------------ report


def _sources(doc: ConsolidatedResearch) -> list[SourceEntry]:
    return [
        SourceEntry(
            name=p.source,
            url=p.source_url,
            retrieved_at=p.retrieved_at,
            as_of=p.as_of_date.isoformat() if p.as_of_date else None,
            used_by=[AGENT_STAGE[a] for a in p.used_by],
        )
        for p in doc.provenance
    ]


def _methodology(outputs: dict[str, AgentOutputBase]) -> list[MethodEntry]:
    rows: list[MethodEntry] = []
    seen: set[tuple[str, str]] = set()
    for agent, out in outputs.items():
        if isinstance(out, TechnicalOutput):
            for tm in out.methodology:
                rows.append(
                    MethodEntry(
                        agent=agent, item=tm.indicator, formula=tm.formula, period=tm.period
                    )
                )
                seen.add((agent, tm.indicator))
        if isinstance(out, RiskOutput):
            for r in out.methodology:
                rows.append(MethodEntry(agent=agent, item=r.metric, formula=r.formula, period=None))
                seen.add((agent, r.metric))
        for mv in out.metrics:
            if (agent, mv.name) not in seen and mv.formula:
                seen.add((agent, mv.name))
                rows.append(
                    MethodEntry(
                        agent=agent, item=label(mv.name), formula=mv.formula, period=mv.period
                    )
                )
    return rows


def _summary_section(doc: ConsolidatedResearch, summary: ReportSummary) -> Section:
    ex = Section(id="summary", title="Executive Summary", paragraphs=[summary.executive_summary])
    ex.tables.append(
        Table(
            title="Agent coverage",
            columns=["Agent", "Status", "Note"],
            rows=[
                [
                    Text(text=AGENT_LABEL[a.agent]),
                    Text(text=a.status),
                    Text(text=f"{NA}: {a.error}" if a.error else ""),
                ]
                for a in summary.coverage.agents
            ],
        )
    )
    if doc.conflicts:
        ex.tables.append(conflicts_table(doc))
    for g in summary.themes:
        for f in g.findings:
            ex.bullets.append(Text(text=f"{g.label}: {f.title}"))
        if not g.available:
            ex.notes.append(f"{g.label} — {NA}: {g.reason}")
    ex.notes += summary.warnings
    return ex


def build_report(
    *,
    research: ConsolidatedResearch,
    summary: ReportSummary,
    created_at: datetime,
    completed_at: datetime | None,
    prepared_for: str,
    charts: ChartRenderer | None = None,
    now: datetime | None = None,
) -> Report:
    outputs: dict[str, AgentOutputBase] = {AGENT_STAGE[a]: o for a, o in research.outputs().items()}
    company, symbol, exchange = research.company, research.ticker, research.market
    currency = research.currency or NA
    profile = research.company_profile
    sections: list[Section] = [_summary_section(research, summary)]

    # Company profile (text fields only; numbers appear only where an agent stored them)
    prof = Section(id="profile", title="Company Profile")
    rows: list[list[Cell]] = [
        [Text(text="Name"), Text(text=company)],
        [Text(text="Symbol"), Text(text=f"{symbol} ({exchange})")],
        [Text(text="Currency"), Text(text=currency)],
    ]
    for key in ("sector", "industry", "country"):
        value = getattr(profile, key) if profile else None
        rows.append([Text(text=key.capitalize()), Text(text=value or NA)])
    website = profile.website if profile else None
    rows.append([Text(text="Website"), Text(text=website or NA, href=website)])
    prof.tables.append(Table(columns=["Field", "Value"], rows=rows))
    if profile and profile.description:
        prof.paragraphs.append(profile.description)
    if profile and profile.source:
        at = profile.retrieved_at.isoformat() if profile.retrieved_at else NA
        prof.notes.append(f"Profile source: {profile.source}, retrieved {at}.")
    sections.append(prof)

    r = research.risk
    sections += [
        fundamental_section(research.fundamental)
        if research.fundamental
        else unavailable(
            "fundamental", "Fundamental Analysis", research.unavailable_reason("fundamental")
        ),
        technical_section(research.technical, charts)
        if research.technical
        else unavailable(
            "technical", "Technical Analysis", research.unavailable_reason("technical")
        ),
        news_section(research.news)
        if research.news
        else unavailable("news", "News & Sentiment", research.unavailable_reason("news")),
        risk_section(r, charts)
        if r
        else unavailable("risk", "Risk Assessment", research.unavailable_reason("risk")),
    ]

    # Data quality & limitations
    dq = Section(id="quality", title="Data Quality & Limitations")
    dq.notes += [
        f"{AGENT_LABEL[u.agent]} — {NA}: {u.reason}" for u in research.unavailable_sections
    ]
    for agent, out in outputs.items():
        for gap in out.data_gaps:
            dq.bullets.append(
                Text(text=f"{AGENT_LABEL[agent]} — {gap.field}: {gap.reason} ({gap.impact})")
            )
    if r:
        dq.notes += r.limitations
    dq.notes.append(
        "All values describe historical data as retrieved at the times listed under Sources. "
        "Technical indicators and risk metrics are descriptive of the past and are not forecasts."
    )
    sections.append(dq)

    report = Report(
        title=f"{company} ({symbol}, {exchange}) — research report",
        cover=Cover(
            company=company,
            symbol=symbol,
            exchange=exchange,
            currency=currency,
            analysis_period=research.analysis_period,
            status=research.overall_status,
            generated_at=now or datetime.now(UTC),
            task_created_at=created_at,
            task_completed_at=completed_at,
            prepared_for=prepared_for,
            task_id=research.task_id,
        ),
        sections=sections,
        sources=_sources(research),
        methodology=_methodology(outputs),
        data_snapshot=research.data_snapshot,
        disclaimer=DISCLAIMER,
    )
    return report
