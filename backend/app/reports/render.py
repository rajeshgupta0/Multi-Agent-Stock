"""Render a Report as HTML (Jinja2, print-friendly), PDF (WeasyPrint from the same HTML),
Markdown, or JSON."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from .model import Num, Report, Text

TEMPLATES = Path(__file__).parent / "templates"


class PdfUnavailableError(RuntimeError):
    """WeasyPrint (or its system libraries: Pango, HarfBuzz) is not installed."""


@lru_cache
def _env() -> Environment:
    env = Environment(
        loader=FileSystemLoader(TEMPLATES),
        autoescape=select_autoescape(["html", "j2"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.tests["num"] = lambda c: isinstance(c, Num)
    return env


def to_html(report: Report) -> str:
    return _env().get_template("report.html.j2").render(r=report)


def pdf_available() -> str | None:
    """None when PDF rendering works, else the reason."""
    try:
        import weasyprint  # noqa: F401
    except Exception as exc:  # ImportError, or OSError when Pango/GObject libraries are missing
        return f"WeasyPrint is not available on this server ({type(exc).__name__})"
    return None


def to_pdf(report: Report) -> bytes:
    reason = pdf_available()
    if reason:
        raise PdfUnavailableError(reason)
    from weasyprint import HTML

    pdf: bytes = HTML(string=to_html(report)).write_pdf()
    return pdf


def _md_cell(c: Num | Text) -> str:
    if isinstance(c, Num):
        return c.display
    text = c.text.replace("|", "\\|").replace("\n", " ")
    return f"[{text}]({c.href})" if c.href else text


def to_markdown(report: Report) -> str:
    c = report.cover
    out = [
        f"# {report.title}",
        "",
        f"- **Company:** {c.company} ({c.symbol}, {c.exchange})",
        f"- **Currency:** {c.currency}",
        f"- **Analysis period:** {c.analysis_period}",
        f"- **Status:** {c.status}",
        f"- **Generated (UTC):** {c.generated_at.isoformat()}",
        f"- **Prepared for:** {c.prepared_for}",
        f"- **Task:** {c.task_id}",
        "",
        f"> {report.disclaimer}",
        "",
    ]
    for s in report.sections:
        out += [f"## {s.title}", ""]
        for p in s.paragraphs:
            out += [p, ""]
        for img in s.images:
            out += [
                f"*{img.title}: chart available in the HTML/PDF report.*"
                if img.data_uri
                else f"*{img.title}: not available ({img.unavailable_reason}).*",
                "",
            ]
        for t in s.tables:
            if t.title:
                out += [f"### {t.title}", ""]
            out.append("| " + " | ".join(t.columns) + " |")
            out.append("|" + "---|" * len(t.columns))
            out += ["| " + " | ".join(_md_cell(cell) for cell in row) + " |" for row in t.rows]
            if t.caption:
                out += ["", f"_{t.caption}_"]
            out.append("")
        for b in s.bullets:
            out.append(f"- {_md_cell(b)}")
        if s.bullets:
            out.append("")
        for n in s.notes:
            out.append(f"> {n}")
        if s.notes:
            out.append("")
    out += [
        "## Sources & Methodology",
        "",
        "### Sources",
        "",
        "| Source | URL | Retrieved (UTC) | Data as of | Used by |",
        "|---|---|---|---|---|",
    ]
    for src in report.sources:
        out.append(
            f"| {src.name} | {src.url or 'n/a'} | {src.retrieved_at.isoformat() if src.retrieved_at else 'n/a'} | {src.as_of or 'n/a'} | {', '.join(src.used_by)} |"
        )
    out += ["", "### Methodology", "", "| Agent | Item | Formula | Period |", "|---|---|---|---|"]
    for m in report.methodology:
        out.append(f"| {m.agent} | {m.item} | {m.formula.replace('|', '/')} | {m.period or ''} |")
    out += ["", "### Data snapshot", "", "```json"]
    import json

    out += [
        json.dumps(report.data_snapshot, indent=2, default=str),
        "```",
        "",
        "## Disclaimer",
        "",
        report.disclaimer,
        "",
    ]
    return "\n".join(out)


def to_json(report: Report, raw: dict[str, object]) -> str:
    """The report model plus the raw structured outputs it was built from."""
    import json

    return json.dumps(
        {"report": report.model_dump(mode="json"), "outputs": raw}, indent=2, default=str
    )
