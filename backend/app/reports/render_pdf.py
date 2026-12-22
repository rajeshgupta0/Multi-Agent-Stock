"""PDF export with ReportLab (pure Python: no system libraries needed)."""

from __future__ import annotations

import io
from typing import Any
from xml.sax.saxutils import escape, quoteattr

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    Image,
    KeepTogether,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)
from reportlab.platypus.tableofcontents import TableOfContents

from .models import MetricRef, ReportTable, ResearchReportDoc, Section
from .render_markdown import KIND_LABEL, by_topic, refs, utc

BRAND = colors.HexColor("#0f766e")
MUTED = colors.HexColor("#475569")
GRID = colors.HexColor("#cbd5e1")
STATUS_COLOR = {"complete": "#047857", "partial": "#b45309", "unavailable": "#b91c1c"}
WIDTH = A4[0] - 36 * mm

# The built-in Helvetica covers Latin-1 only. Common symbols get a readable spelling.
_SYMBOLS = str.maketrans(
    {
        "\u2212": "-", "\u2013": "-", "\u2014": "-", "\u2011": "-", "\u00a0": " ",
        "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2026": "...",
        "\u20b9": "INR ", "\u221a": "sqrt", "\u03b1": "alpha", "\u03b2": "beta",
        "\u03c3": "sigma", "\u03a3": "sum", "\u2264": "<=", "\u2265": ">=", "\u2192": "->",
        "\u2248": "~", "\u200b": "",
    }
)  # fmt: skip


def plain(text: str) -> str:
    return text.translate(_SYMBOLS).encode("latin-1", "replace").decode("latin-1")


def x(text: str) -> str:
    """Text from agents and news is data: escape it, so it cannot add PDF markup."""
    return escape(plain(text))


def _styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()["BodyText"]
    body = ParagraphStyle("body", parent=base, fontSize=9.5, leading=13, spaceAfter=3)

    def make(name: str, **kw: Any) -> ParagraphStyle:
        return ParagraphStyle(name, parent=body, **kw)

    return {
        "body": body,
        "title": make("title", fontSize=22, leading=27, textColor=BRAND, fontName="Helvetica-Bold"),
        "h1": make(
            "h1",
            fontSize=15,
            leading=19,
            spaceBefore=12,
            spaceAfter=5,
            textColor=BRAND,
            fontName="Helvetica-Bold",
            keepWithNext=1,
        ),
        "h2": make("h2", fontSize=11, spaceBefore=7, fontName="Helvetica-Bold", keepWithNext=1),
        "bullet": make("bullet", leftIndent=10, bulletIndent=1),
        "small": make("small", fontSize=8, leading=10.5, textColor=MUTED),
        "cell": make("cell", fontSize=7.8, leading=9.8, spaceAfter=0),
        "note": make("note", fontSize=9, textColor=MUTED, alignment=TA_CENTER),
    }


class _Doc(BaseDocTemplate):  # type: ignore[misc]  # reportlab has no type stubs
    """Adds the table of contents entries, page numbers and the disclaimer on every page."""

    def __init__(self, target: io.BytesIO, r: ResearchReportDoc) -> None:
        super().__init__(
            target,
            pagesize=A4,
            leftMargin=18 * mm,
            rightMargin=18 * mm,
            topMargin=17 * mm,
            bottomMargin=20 * mm,
            title=plain(r.title),
            author="StockSage",
            subject=plain(r.disclaimer),
        )
        self.report = r
        frame = Frame(
            self.leftMargin, self.bottomMargin, self.width, self.height, id="main", showBoundary=0
        )
        self.addPageTemplates(PageTemplate(id="page", frames=[frame], onPage=self._footer))

    def _footer(self, canvas: Any, _doc: Any) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(self.leftMargin, 11 * mm, plain(self.report.disclaimer))
        canvas.drawRightString(A4[0] - self.rightMargin, 11 * mm, f"Page {canvas.getPageNumber()}")
        canvas.restoreState()

    def afterFlowable(self, flowable: Any) -> None:  # noqa: N802 - ReportLab hook name
        if isinstance(flowable, Paragraph) and flowable.style.name == "h1":
            text = flowable.getPlainText()
            key = f"s{self.seq.nextf('section')}"
            self.canv.bookmarkPage(key)
            self.canv.addOutlineEntry(text, key, 0, False)
            self.notify("TOCEntry", (0, escape(text), self.page, key))


def _a(url: str, text: str) -> str:
    return f'<a href={quoteattr(url)} color="#1d4ed8">{x(text)}</a>'


def _grid(rows: list[list[Any]], widths: list[float], header: bool = True) -> Table:
    style: list[Any] = [
        ("GRID", (0, 0), (-1, -1), 0.4, GRID),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
    ]
    if header:
        style.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")))
    return Table(rows, colWidths=widths, style=TableStyle(style), repeatRows=1 if header else 0)


def _table(t: ReportTable, st: dict[str, ParagraphStyle]) -> list[Any]:
    def cell(c: MetricRef | str) -> Paragraph:
        return Paragraph(x(c.display if isinstance(c, MetricRef) else c), st["cell"])

    first = 0.24 * WIDTH
    widths = [first] + [(WIDTH - first) / (len(t.columns) - 1)] * (len(t.columns) - 1)
    head = [Paragraph(f"<b>{x(c)}</b>", st["cell"]) for c in t.columns]
    out: list[Any] = [Paragraph(x(t.title), st["h2"])]
    out.append(_grid([head, *([cell(c) for c in row] for row in t.rows)], widths))
    if t.note:
        out.append(Paragraph(x(t.note), st["small"]))
    return [*out, Spacer(1, 5)]


def _section(
    s: Section, images: dict[str, bytes], numbers: dict[str, int], st: dict[str, ParagraphStyle]
) -> list[Any]:
    out: list[Any] = [Paragraph(x(s.title), st["h1"])]
    status = f'Status: <font color="{STATUS_COLOR[s.status]}"><b>{KIND_LABEL[s.status]}</b></font>'
    if s.unavailable_reason:
        prefix = "Not available" if s.status == "unavailable" else "Missing"
        status += f". {prefix}: {x(s.unavailable_reason)}"
    out.append(Paragraph(status, st["body"]))
    if s.explanation:
        out.append(Paragraph(x(s.explanation), st["body"]))
    for topic, items in by_topic(s.statements):
        if topic:
            out.append(Paragraph(x(topic), st["h2"]))
        out += [
            Paragraph(x(i.text) + refs(i.source_ids, numbers), st["bullet"], bulletText="\u2022")
            for i in items
        ]
    for t in s.tables:
        out += _table(t, st)
    for c in s.charts:
        if c.id in images:
            img = Image(io.BytesIO(images[c.id]))
            img.drawWidth, img.drawHeight = WIDTH, WIDTH * img.imageHeight / img.imageWidth
            out.append(KeepTogether([Paragraph(x(c.title), st["h2"]), img]))
        else:
            why = x(c.reason or "not rendered")
            out.append(Paragraph(f"Chart not available: {x(c.title)} ({why})", st["small"]))
    if s.news:
        out.append(Paragraph("Recent news", st["h2"]))
    for n in s.news:
        out.append(
            KeepTogether(
                [
                    Paragraph(f"{_a(n.url, n.headline)}{refs([n.source_id], numbers)}", st["body"]),
                    Paragraph(
                        f"{x(n.source_name)}, published {utc(n.published_at)}, sentiment: "
                        f"{n.sentiment or 'not available'}",
                        st["small"],
                    ),
                    Paragraph(x(n.summary), st["body"]),
                ]
            )
        )
    for item in s.conflicts:
        title = f"{item.topic.capitalize()} ({item.type.replace('_', ' ')})"
        sides = item.sides
        cells = [
            Paragraph(f"<b>{side.agent.capitalize()}</b><br/>{x(side.statement)}", st["cell"])
            for side in sides
        ]
        out.append(
            KeepTogether(
                [
                    Paragraph(x(title), st["h2"]),
                    _grid([cells], [WIDTH / len(sides)] * len(sides), header=False),
                    Paragraph(f"Why it needs attention: {x(item.why_it_matters)}", st["body"]),
                ]
            )
        )
    return out


def _sources(r: ResearchReportDoc, st: dict[str, ParagraphStyle]) -> list[Any]:
    out: list[Any] = [Paragraph("Sources", st["h2"])]
    for s in r.sources:
        when = f"published {utc(s.published_at)}, " if s.published_at else ""
        when += f"data as of {s.as_of.isoformat()}, " if s.as_of else ""
        text = (
            f"[{s.number}] {x(s.title)}, {x(s.source_name)}, {when}retrieved {utc(s.retrieved_at)}"
        )
        text += f"<br/>{_a(s.url, s.url)}" if s.url else " (no link)"
        out.append(Paragraph(text, st["small"]))
    return out


def to_pdf(r: ResearchReportDoc, images: dict[str, bytes]) -> bytes:
    st = _styles()
    numbers = {s.source_id: s.number for s in r.sources}
    m = r.meta
    cover = [
        ("Company", m.company),
        ("Ticker", m.ticker),
        ("Exchange", m.exchange),
        ("Currency", m.currency or "not available"),
        ("Analysis period", m.analysis_period),
        ("Report generated", utc(m.generated_at)),
        ("Data retrieved", f"{utc(m.data_retrieved_from)} to {utc(m.data_retrieved_to)}"),
        ("Sections complete", f"{sum(s.status == 'complete' for s in r.sections)} of 7"),
    ]
    toc = TableOfContents()
    toc.levelStyles = [ParagraphStyle("toc", parent=st["body"], fontSize=10, leading=16)]
    story: list[Any] = [
        Paragraph("StockSage research report", st["small"]),
        Paragraph(x(m.company), st["title"]),
        Spacer(1, 6),
        _grid(
            [[Paragraph(f"<b>{k}</b>", st["cell"]), Paragraph(x(v), st["cell"])] for k, v in cover],
            [0.28 * WIDTH, 0.72 * WIDTH],
            header=False,
        ),
        Spacer(1, 8),
        Paragraph(x(r.disclaimer), st["note"]),
        Paragraph("Contents", st["h2"]),
        toc,
        PageBreak(),
        Paragraph("Executive Summary", st["h1"]),
        Paragraph(x(r.executive_summary), st["body"]),
    ]
    for s in r.sections:
        story += _section(s, images, numbers, st)
    story += _sources(r, st)
    target = io.BytesIO()
    _Doc(target, r).multiBuild(story)
    return target.getvalue()
