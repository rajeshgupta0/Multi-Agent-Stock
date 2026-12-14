"""Generate reports on demand and cache them per (task, format). Ownership is enforced by
loading the task with the caller's user_id."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import Settings
from app.core.errors import AppError
from app.models.market_data import CompanyProfileRow
from app.models.user import User
from app.models.user_data import ReportRow, ResearchTask
from app.services.user_data_service import get_research

from .builder import ChartRenderer, build_report
from .charts import render_chart
from .model import Report, ReportFormat
from .render import PdfUnavailableError, to_html, to_json, to_markdown, to_pdf

logger = structlog.get_logger(__name__)

CONTENT_TYPES: dict[str, str] = {
    "html": "text/html; charset=utf-8",
    "pdf": "application/pdf",
    "md": "text/markdown; charset=utf-8",
    "json": "application/json",
}
READY = ("completed", "partial")


async def _profile(db: AsyncSession, security_id: uuid.UUID) -> dict[str, str | None]:
    row = await db.get(CompanyProfileRow, security_id)
    if row is None:
        return {}
    return {
        "sector": row.sector,
        "industry": row.industry,
        "country": row.country,
        "website": row.website,
        "description": row.description,
        "source": row.source,
        "retrieved_at": row.retrieved_at.isoformat() if row.retrieved_at else None,
    }


def report_from_task(
    task: ResearchTask,
    user: User,
    profile: dict[str, str | None],
    charts: ChartRenderer | None,
    now: datetime | None = None,
) -> Report:
    sec = task.security
    return build_report(
        task_id=str(task.task_id),
        company=sec.name,
        symbol=sec.symbol,
        exchange=sec.exchange,
        currency=sec.currency,
        analysis_period=task.analysis_period,
        status=task.status,
        created_at=task.created_at,
        completed_at=task.completed_at,
        prepared_for=user.full_name or user.email,
        profile=profile,
        agent_outputs=task.agent_outputs or {},
        supervisor_output=task.supervisor_output,
        data_snapshot=task.data_snapshot_ids or {},
        charts=charts,
        now=now or datetime.now(UTC),
    )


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
    if task.status not in READY:
        raise AppError(
            409,
            "REPORT_NOT_READY",
            f"The research task is {task.status}; a report is available once it has completed.",
            {"status": task.status},
        )
    profile = await _profile(db, task.security_id)
    raw = {"agent_outputs": task.agent_outputs, "supervisor_output": task.supervisor_output}
    renderer = charts if settings.REPORT_CHARTS_ENABLED and fmt in ("html", "pdf") else None

    def build() -> bytes:
        return _render(report_from_task(task, user, profile, renderer), fmt, raw)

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
        user_id=user.user_id,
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
