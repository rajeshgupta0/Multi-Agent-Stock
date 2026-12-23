"""Builds, stores and reads research reports (Module 8).

A report is built from the task's ConsolidatedResearch and nothing else, and its Markdown and
PDF are stored with it. Building (LLM text, charts, PDF) uses no database connection; storing
is one short transaction. Every read filters by user_id.
"""

from __future__ import annotations

import asyncio
import copy
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import ColumnElement, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, defer, selectinload

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.llm.client import LLMClient, get_llm_client
from app.models.user_data import ResearchReport, ResearchTask, SourceDocument
from app.schemas.user_data import ReportRef, ResearchTaskOut
from app.services.user_data_service import get_research
from app.supervisor.consolidate import ConsolidatedResearch, analysis_error

from . import charts
from .builder import assemble, build_sections
from .explain import explain_sections
from .legacy import consolidated_from_legacy, is_consolidated
from .models import GENERATOR_VERSION, ReportFormat, ResearchReportDoc
from .render_markdown import to_markdown
from .render_pdf import to_pdf
from .sources import SourceBook
from .summary import ReportSummary, write_summary

logger = structlog.get_logger(__name__)

CONTENT_TYPES: dict[ReportFormat, str] = {
    "pdf": "application/pdf",
    "md": "text/markdown; charset=utf-8",
    "json": "application/json",
}
READY = ("completed", "partial")
LLMFactory = Callable[[], LLMClient | None]


@dataclass
class BuiltReport:
    document: ResearchReportDoc
    summary: ReportSummary
    markdown: str
    pdf: bytes | None
    pdf_error: str | None
    llm_tokens: int

    @property
    def status(self) -> str:
        gap = any(s.status == "unavailable" for s in self.document.sections)
        return "partial" if gap or self.pdf is None else "generated"


# ------------------------------------------------------------------ build (no database)


async def build_report(
    doc: ConsolidatedResearch,
    llm: LLMClient | None,
    *,
    render: charts.Renderer | None = None,
    now: datetime | None = None,
) -> BuiltReport:
    before = llm.usage.total_tokens if llm else 0
    images, chart_refs = await asyncio.to_thread(charts.draw, doc.technical, doc.risk, render)
    book = SourceBook(doc)
    sections = build_sections(doc, book, chart_refs)
    summary, warnings = await asyncio.gather(
        write_summary(doc, llm), explain_sections(sections, doc, llm)
    )
    document = assemble(
        doc,
        sections,
        book,
        executive_summary=summary.executive_summary,
        method=summary.summary_method,
        warnings=[*summary.warnings, *warnings],
        now=now or datetime.now(UTC),
    )
    pdf, pdf_error = None, None
    try:
        pdf = await asyncio.to_thread(to_pdf, document, images)
    except Exception as exc:  # the JSON and Markdown report are still useful
        logger.exception("report_pdf_failed")
        pdf_error = f"the PDF could not be created ({type(exc).__name__})"
    return BuiltReport(
        document=document,
        summary=summary,
        markdown=to_markdown(document),
        pdf=pdf,
        pdf_error=pdf_error,
        llm_tokens=(llm.usage.total_tokens if llm else 0) - before,
    )


async def build_with_limits(
    doc: ConsolidatedResearch, llm: LLMClient | None, settings: Settings | None = None
) -> BuiltReport:
    s = settings or get_settings()
    render = charts.render_png if s.REPORT_CHARTS_ENABLED else None
    return await asyncio.wait_for(
        build_report(doc, llm, render=render), s.REPORT_BUILD_TIMEOUT_SECONDS
    )


# ------------------------------------------------------------------ store


async def _insert(db: AsyncSession, task_id: uuid.UUID, **values: Any) -> ResearchReport:
    """Add the next version. Two requests can race for a number: the loser takes the next one."""
    for attempt in range(3):
        latest = await db.scalar(
            select(func.max(ResearchReport.version)).where(ResearchReport.task_id == task_id)
        )
        row = ResearchReport(
            task_id=task_id,
            version=(latest or 0) + 1,
            generator_version=GENERATOR_VERSION,
            **values,
        )
        try:
            async with db.begin_nested():
                db.add(row)
            return row
        except IntegrityError:
            if attempt == 2:
                raise
    raise AssertionError("unreachable")


async def store_report(
    db: AsyncSession, task_id: uuid.UUID, user_id: uuid.UUID, built: BuiltReport
) -> ResearchReport:
    d = built.document
    row = await _insert(
        db,
        task_id,
        user_id=user_id,
        status=built.status,
        error=built.pdf_error,
        report_json=d.model_dump(mode="json"),
        markdown=built.markdown,
        pdf=built.pdf,
        generated_at=d.meta.generated_at,
        llm_tokens_used=built.llm_tokens,
        citation_coverage=round(d.citation_coverage, 4),
        completeness=round(d.completeness, 4),
    )
    for s in d.sources:
        values = {
            "source_id": uuid.UUID(s.source_id),
            "task_id": task_id,
            "source_type": s.source_type,
            "title": s.title,
            "source_name": s.source_name,
            "url": s.url,
            "published_at": s.published_at,
            "retrieved_at": s.retrieved_at,
            "used_in_sections": list(s.used_in_sections),
        }
        # Same source in a newer version: keep its link-check result.
        await db.execute(
            insert(SourceDocument)
            .values(**values)
            .on_conflict_do_update(
                index_elements=["source_id"], set_={"used_in_sections": values["used_in_sections"]}
            )
        )
    await db.execute(
        update(ResearchTask)
        .where(ResearchTask.task_id == task_id, ResearchTask.user_id == user_id)
        .values(report_summary=built.summary.model_dump(mode="json"))
        .execution_options(synchronize_session=False)
    )
    await db.commit()
    logger.info(
        "report_generated",
        task_id=str(task_id),
        version=row.version,
        status=row.status,
        completeness=row.completeness,
        citation_coverage=row.citation_coverage,
    )
    return row


async def store_failure(
    db: AsyncSession, task_id: uuid.UUID, user_id: uuid.UUID, reason: str
) -> ResearchReport:
    row = await _insert(db, task_id, user_id=user_id, status="failed", error=reason)
    await db.commit()
    return row


def failure_reason(exc: BaseException) -> str:
    if isinstance(exc, TimeoutError):
        return "report generation took too long"
    return f"internal error ({type(exc).__name__})"


# ------------------------------------------------------------------ read


def require_ready(task: ResearchTask) -> None:
    if task.status not in READY:
        raise AppError(
            409,
            "REPORT_NOT_READY",
            f"The research task is {task.status}; a report is available once it has completed.",
            {"status": task.status},
        )


def load_consolidated(task: ResearchTask) -> ConsolidatedResearch:
    if is_consolidated(task.supervisor_output):
        return ConsolidatedResearch.model_validate(task.supervisor_output)
    return consolidated_from_legacy(task)


async def latest_report(
    db: AsyncSession, user_id: uuid.UUID, task_id: uuid.UUID, *, usable: bool = False
) -> ResearchReport | None:
    q = select(ResearchReport).where(
        ResearchReport.task_id == task_id, ResearchReport.user_id == user_id
    )
    if usable:
        q = q.where(ResearchReport.status != "failed")
    return (await db.execute(q.order_by(ResearchReport.version.desc()).limit(1))).scalars().first()


def _is_newest() -> ColumnElement[bool]:
    other = aliased(ResearchReport)
    newest = select(func.max(other.version)).where(other.task_id == ResearchReport.task_id)
    return ResearchReport.version == newest.scalar_subquery()


async def latest_reports(
    db: AsyncSession, user_id: uuid.UUID, task_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, ResearchReport]:
    """The newest version per task, without its content."""
    if not task_ids:
        return {}
    rows = await db.execute(
        select(ResearchReport)
        .where(
            ResearchReport.user_id == user_id,
            ResearchReport.task_id.in_(task_ids),
            _is_newest(),
        )
        .options(*_LIGHT)
    )
    return {r.task_id: r for r in rows.scalars()}


_LIGHT = (
    defer(ResearchReport.report_json),
    defer(ResearchReport.markdown),
    defer(ResearchReport.pdf),
)


async def with_reports(
    db: AsyncSession, user_id: uuid.UUID, tasks: Sequence[ResearchTask]
) -> list[ResearchTaskOut]:
    reports = await latest_reports(db, user_id, [t.task_id for t in tasks])
    out = [ResearchTaskOut.model_validate(t) for t in tasks]
    for item in out:
        if (row := reports.get(item.task_id)) is not None:
            item.report = ReportRef.model_validate(row)
    return out


async def get_report_by_id(
    db: AsyncSession, user_id: uuid.UUID, report_id: uuid.UUID
) -> ResearchReport:
    row = (
        await db.execute(
            select(ResearchReport)
            .where(ResearchReport.report_id == report_id, ResearchReport.user_id == user_id)
            .options(selectinload(ResearchReport.task).selectinload(ResearchTask.security))
        )
    ).scalar_one_or_none()
    if row is None:
        raise AppError(404, "NOT_FOUND", "Report not found")
    return row


async def list_reports(
    db: AsyncSession, user_id: uuid.UUID, limit: int = 200
) -> list[ResearchReport]:
    """The latest version of each task's report, newest first."""
    result = await db.execute(
        select(ResearchReport)
        .where(ResearchReport.user_id == user_id, _is_newest())
        .options(*_LIGHT, selectinload(ResearchReport.task).selectinload(ResearchTask.security))
        .order_by(ResearchReport.generated_at.desc())
        .limit(limit)
    )
    return list(result.scalars().all())


async def source_documents(
    db: AsyncSession, user_id: uuid.UUID, task_id: uuid.UUID
) -> list[SourceDocument]:
    rows = await db.execute(
        select(SourceDocument)
        .join(ResearchTask, ResearchTask.task_id == SourceDocument.task_id)
        .where(SourceDocument.task_id == task_id, ResearchTask.user_id == user_id)
        .order_by(SourceDocument.source_type, SourceDocument.retrieved_at)
    )
    return list(rows.scalars())


# ------------------------------------------------------------------ on request


async def generate(
    db: AsyncSession,
    user_id: uuid.UUID,
    task_id: uuid.UUID,
    settings: Settings,
    llm_factory: LLMFactory = get_llm_client,
) -> ResearchReport:
    """Build a new version (the "Regenerate report" button, and tasks from before Module 8).
    The analysis results are read, never changed."""
    task = await get_research(db, user_id, task_id)  # 404 for other users' tasks
    require_ready(task)
    doc = load_consolidated(task)
    await db.commit()  # no open transaction during LLM and PDF work
    llm = llm_factory()
    try:
        built = await build_with_limits(doc, llm, settings)
    except Exception as exc:
        logger.exception("report_generation_failed", task_id=str(task_id))
        reason = failure_reason(exc)
        await store_failure(db, task_id, user_id, reason)
        raise AppError(
            500,
            "REPORT_FAILED",
            f"The report could not be generated: {reason}. The analysis results are kept.",
        ) from exc
    row = await store_report(db, task_id, user_id, built)
    # A run whose report had failed is complete now.
    progress = copy.deepcopy(task.progress or {})
    if stage := (progress.get("stages") or {}).get("report"):
        stage |= {"status": "partial" if row.error else "completed", "detail": row.error}
    if llm:
        used = progress.setdefault("llm_usage", {"input_tokens": 0, "output_tokens": 0})
        used["input_tokens"] += llm.usage.input_tokens
        used["output_tokens"] += llm.usage.output_tokens
    task.status, task.error, task.progress = doc.overall_status, analysis_error(doc), progress
    task.llm_tokens_used += built.llm_tokens
    await db.commit()
    return row


async def get_or_generate(
    db: AsyncSession,
    user_id: uuid.UUID,
    task_id: uuid.UUID,
    settings: Settings,
    llm_factory: LLMFactory = get_llm_client,
) -> ResearchReport:
    task = await get_research(db, user_id, task_id)
    row = await latest_report(db, user_id, task_id, usable=True)
    if row is not None:
        return row
    require_ready(task)
    return await generate(db, user_id, task_id, settings, llm_factory)


async def get_summary(db: AsyncSession, user_id: uuid.UUID, task_id: uuid.UUID) -> ReportSummary:
    """The stored executive summary. When the report failed there is none yet: it is then
    written without the LLM, so opening the page never fails or costs anything."""
    task = await get_research(db, user_id, task_id)
    require_ready(task)
    if task.report_summary:
        return ReportSummary.model_validate(task.report_summary)
    return await write_summary(load_consolidated(task), None)


def content(row: ResearchReport, fmt: ReportFormat) -> bytes:
    import json

    if fmt == "json":
        return json.dumps(row.report_json, indent=2, ensure_ascii=False).encode("utf-8")
    if fmt == "md":
        return (row.markdown or "").encode("utf-8")
    if row.pdf is None:
        raise AppError(
            503,
            "PDF_UNAVAILABLE",
            f"{(row.error or 'the PDF is not available').capitalize()}. Use Markdown, or "
            "regenerate the report.",
        )
    return row.pdf


def filename(row: ResearchReport, fmt: ReportFormat) -> str:
    """INFY_NSE_2026-12-17_report.pdf"""
    meta = (row.report_json or {}).get("meta", {})
    raw = f"{meta.get('ticker', 'stock')}_{meta.get('exchange', '')}_{row.generated_at:%Y-%m-%d}"
    safe = "".join(c if c.isalnum() or c in "-_." else "-" for c in raw)
    return f"{safe}_report.{fmt}"
