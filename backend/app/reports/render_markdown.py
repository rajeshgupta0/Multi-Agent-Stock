"""Markdown export: headings A-G, metric tables, [n] references and the numbered source list."""

from __future__ import annotations

import re
from datetime import datetime

from .models import MetricRef, ReportTable, ResearchReportDoc, Section, Statement

KIND_LABEL = {
    "complete": "Complete",
    "partial": "Partial",
    "unavailable": "Not available",
}
_SPECIAL = re.compile(r"([\\`*_\[\]<>|])")


def esc(text: str) -> str:
    """Third-party text (headlines) must not become markup, links or HTML."""
    return _SPECIAL.sub(r"\\\1", " ".join(text.split()))


def utc(at: datetime | None) -> str:
    return f"{at:%Y-%m-%d %H:%M:%S} UTC" if at else "not given"


def refs(ids: list[str], numbers: dict[str, int]) -> str:
    """Footnote markers. A run of three or more is written as a range: [3-8]."""
    found = sorted({numbers[i] for i in ids if i in numbers})
    runs: list[list[int]] = []
    for n in found:
        if runs and n == runs[-1][-1] + 1:
            runs[-1].append(n)
        else:
            runs.append([n])
    out = ""
    for run in runs:
        out += f" [{run[0]}-{run[-1]}]" if len(run) > 2 else "".join(f" [{n}]" for n in run)
    return out


def link(title: str, url: str | None) -> str:
    if not url:
        return esc(title)
    return f"[{esc(title)}]({url.replace(' ', '%20').replace('(', '%28').replace(')', '%29')})"


def by_topic(statements: list[Statement]) -> list[tuple[str, list[Statement]]]:
    groups: dict[str, list[Statement]] = {}
    for s in statements:
        groups.setdefault(s.topic, []).append(s)
    return list(groups.items())


def _table(t: ReportTable) -> list[str]:
    def cell(c: MetricRef | str) -> str:
        return c.display if isinstance(c, MetricRef) else esc(c)

    out = [f"#### {t.title}", "", "| " + " | ".join(t.columns) + " |"]
    out.append("|" + " --- |" * len(t.columns))
    out += ["| " + " | ".join(cell(c) for c in row) + " |" for row in t.rows]
    return [*out, "", *([esc(t.note), ""] if t.note else [])]


def _section(s: Section, numbers: dict[str, int]) -> list[str]:
    out = [f"## {s.title}", "", f"Status: **{KIND_LABEL[s.status]}**"]
    if s.unavailable_reason:
        prefix = "Not available" if s.status == "unavailable" else "Missing"
        out[-1] += f". {prefix}: {esc(s.unavailable_reason)}"
    out.append("")
    if s.explanation:
        out += [esc(s.explanation), ""]
    for topic, items in by_topic(s.statements):
        if topic:
            out += [f"### {topic}", ""]
        out += [f"- {esc(st.text)}{refs(st.source_ids, numbers)}" for st in items]
        out.append("")
    for t in s.tables:
        out += _table(t)
    for c in s.charts:
        why = "" if c.rendered else f" ({esc(c.reason or 'not rendered')})"
        out.append(
            f"- Chart: {c.title}, {'shown in the PDF' if c.rendered else 'not available'}{why}"
        )
    if s.charts:
        out.append("")
    if s.news:
        out += ["### Recent news", ""]
        for n in s.news:
            out += [
                f"- {link(n.headline, n.url)}{refs([n.source_id], numbers)}",
                f"  - {esc(n.source_name)}, published {utc(n.published_at)}, "
                f"sentiment: {n.sentiment or 'not available'}",
                f"  - {esc(n.summary)}",
            ]
        out.append("")
    for item in s.conflicts:
        out += [f"### {item.topic.capitalize()} ({item.type.replace('_', ' ')})", ""]
        out += ["| Agent | Finding |", "| --- | --- |"]
        out += [f"| {side.agent.capitalize()} | {esc(side.statement)} |" for side in item.sides]
        out += ["", f"Why it needs attention: {esc(item.why_it_matters)}", ""]
    return out


def to_markdown(r: ResearchReportDoc) -> str:
    numbers = {s.source_id: s.number for s in r.sources}
    m = r.meta
    out = [
        f"# {esc(r.title)}",
        "",
        f"- Company: {esc(m.company)}",
        f"- Ticker: {m.ticker}",
        f"- Exchange: {m.exchange}",
        f"- Currency: {m.currency or 'not available'}",
        f"- Analysis period: {m.analysis_period}",
        f"- Report generated: {utc(m.generated_at)}",
        f"- Data retrieved: {utc(m.data_retrieved_from)} to {utc(m.data_retrieved_to)}",
        "",
        f"> {r.disclaimer}",
        "",
        "## Executive Summary",
        "",
        esc(r.executive_summary),
        "",
    ]
    for s in r.sections:
        out += _section(s, numbers)
    out += ["### Sources", ""]
    for src in r.sources:
        published = f"published {utc(src.published_at)}, " if src.published_at else ""
        as_of = f"data as of {src.as_of.isoformat()}, " if src.as_of else ""
        out.append(
            f"{src.number}. {link(src.title, src.url)}, {esc(src.source_name)}, "
            f"{published}{as_of}retrieved {utc(src.retrieved_at)}"
            + ("" if src.url else " (no link)")
        )
    if not r.sources:
        out.append("No sources were stored.")
    return "\n".join([*out, "", "## Disclaimer", "", r.disclaimer, ""])
