"""Generate reports on demand and cache them per (task, format). The content comes from the
task's ConsolidatedResearch and nothing else. Ownership is enforced by
loading the task with the caller's user_id."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import cast, func, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import Settings
from app.core.errors import AppError
from app.llm.client import LLMClient, get_llm_client
from app.models.user import User
from app.models.user_data import ReportRow, ResearchTask
from app.services.user_data_service import get_research
from app.supervisor.consolidate import ConsolidatedResearch

from .builder import ChartRenderer, build_report
from .charts import render_chart
from .legacy import consolidated_from_legacy, is_consolidated
from .model import Report, ReportFormat
from .render import PdfUnavailableError, to_html, to_json, to_markdown, to_pdf
from .summary import ReportSummary, write_summary

logger = structlog.get_logger(__name__)

CONTENT_TYPES: dict[str, str] = {
    "html": "text/html; charset=utf-8",
    "pdf": "application/pdf",
    "md": "text/markdown; charset=utf-8",
    "json": "application/json",
}
READY = ("completed", "partial")
LLMFactory = Callable[[], LLMClient | None]


def _require_ready(task: ResearchTask) -> None:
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


async def get_or_create_summary(
    db: AsyncSession, user: User, task_id: uuid.UUID, llm_factory: LLMFactory = get_llm_client
) -> ReportSummary:
    """The task's executive summary. Written once and stored, so the results page and every
    report format show the same text and the LLM is paid for once."""
    task = await get_research(db, user.user_id, task_id)  # 404 for other users' tasks
    _require_ready(task)
    return await _summary(db, task, load_consolidated(task), llm_factory)


async def _summary(
    db: AsyncSession, task: ResearchTask, doc: ConsolidatedResearch, llm_factory: LLMFactory
) -> ReportSummary:
    if task.report_summary:
        return ReportSummary.model_validate(task.report_summary)
    task_id, user_id = task.task_id, task.user_id
    await db.commit()  # do not hold a transaction open during the LLM call
    llm = llm_factory()
    summary = await write_summary(doc, llm)
    tokens = llm.usage.total_tokens if llm else 0
    mine = (ResearchTask.task_id == task_id, ResearchTask.user_id == user_id)
    await db.execute(
        update(ResearchTask)
        .where(*mine)
        .values(
            # a concurrent request may have stored one first: keep that one
            report_summary=func.coalesce(
                ResearchTask.report_summary,
                cast(summary.model_dump(mode="json"), JSONB),
            ),
            llm_tokens_used=ResearchTask.llm_tokens_used + tokens,
        )
        .execution_options(synchronize_session=False)
    )
    await db.commit()
    stored = (
        await db.execute(select(ResearchTask.report_summary).where(*mine))
    ).scalar_one_or_none()
    return ReportSummary.model_validate(stored) if stored else summary


def _render(report: Report, fmt: ReportFormat, raw: dict[str, Any]) -> bytes:
    if fmt == "html":
        return to_html(report).encode("utf-8")
    if fmt == "md":
        return to_markdown(report).encode("utf-8")
    if fmt == "json":
        return to_json(report, raw).encode("utf-8")
    return to_pdf(report)


async def get_or_create(
    db: AsyncSession,
    user: User,
    task_id: uuid.UUID,
    fmt: ReportFormat,
    settings: Settings,
    charts: ChartRenderer | None = render_chart,
    llm_factory: LLMFactory = get_llm_client,
) -> ReportRow:
    task = await get_research(db, user.user_id, task_id)  # 404 for other users' tasks
    cached = (
        await db.execute(
            select(ReportRow).where(
                ReportRow.task_id == task_id,
                ReportRow.user_id == user.user_id,
                ReportRow.format == fmt,
            )
        )
    ).scalar_one_or_none()
    if cached is not None:
        return cached
    _require_ready(task)
    created_at, completed_at = task.created_at, task.completed_at
    prepared_for = user.full_name or user.email
    user_id = user.user_id
    doc = load_consolidated(task)
    summary = await _summary(db, task, doc, llm_factory)
    raw = {
        "consolidated_research": doc.model_dump(mode="json"),
        "summary": summary.model_dump(mode="json"),
    }
    renderer = charts if settings.REPORT_CHARTS_ENABLED and fmt in ("html", "pdf") else None

    def build() -> bytes:
        report = build_report(
            research=doc,
            summary=summary,
            created_at=created_at,
            completed_at=completed_at,
            prepared_for=prepared_for,
            charts=renderer,
            now=datetime.now(UTC),
        )
        return _render(report, fmt, raw)

    try:
        body = await asyncio.wait_for(
            asyncio.to_thread(build), settings.REPORT_BUILD_TIMEOUT_SECONDS
        )
    except PdfUnavailableError as exc:
        raise AppError(
            503, "PDF_UNAVAILABLE", str(exc) + "; use format=html and print instead."
        ) from exc
    except TimeoutError as exc:
        raise AppError(504, "REPORT_TIMEOUT", "Report generation took too long.") from exc
    row = ReportRow(
        task_id=task_id,
        user_id=user_id,
        format=fmt,
        content_type=CONTENT_TYPES[fmt],
        content=body,
        size=len(body),
    )
    db.add(row)
    try:
        await db.commit()
    except IntegrityError:  # generated concurrently: use the stored one
        await db.rollback()
        return (
            await db.execute(
                select(ReportRow).where(ReportRow.task_id == task_id, ReportRow.format == fmt)
            )
        ).scalar_one()
    logger.info("report_generated", task_id=str(task_id), format=fmt, size=len(body))
    return row


async def list_reports(db: AsyncSession, user_id: uuid.UUID) -> list[ReportRow]:
    result = await db.execute(
        select(ReportRow)
        .where(ReportRow.user_id == user_id)
        .options(selectinload(ReportRow.task).selectinload(ResearchTask.security))
        .order_by(ReportRow.created_at.desc())
        .limit(500)
    )
    return list(result.scalars().all())
