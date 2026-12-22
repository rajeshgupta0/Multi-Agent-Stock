"""Research reports: read, download and regenerate. Another user's task or report is a 404."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.deps import get_current_user, report_limited
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.user import User
from app.models.user_data import ResearchReport
from app.reports import service
from app.reports.models import ReportFormat, ResearchReportDoc
from app.reports.summary import ReportSummary
from app.schemas.securities import SecuritySummary

router = APIRouter(tags=["reports"])


class ReportOut(BaseModel):
    report_id: uuid.UUID
    task_id: uuid.UUID
    version: int
    status: Literal["generated", "partial", "failed"]
    error: str | None
    generated_at: datetime
    completeness: float | None
    citation_coverage: float | None
    analysis_period: str
    task_status: str
    security: SecuritySummary


class ReportList(BaseModel):
    items: list[ReportOut]


class ReportDetail(ReportOut):
    pdf_available: bool
    report: ResearchReportDoc | None  # null when this version failed


class ReportGenerated(BaseModel):
    report_id: uuid.UUID
    task_id: uuid.UUID
    version: int
    status: Literal["generated", "partial", "failed"]
    generated_at: datetime


def _fields(r: ResearchReport) -> dict[str, object]:
    return {
        "report_id": r.report_id,
        "task_id": r.task_id,
        "version": r.version,
        "status": r.status,
        "error": r.error,
        "generated_at": r.generated_at,
        "completeness": r.completeness,
        "citation_coverage": r.citation_coverage,
        "analysis_period": r.task.analysis_period,
        "task_status": r.task.status,
        "security": SecuritySummary.model_validate(r.task.security),
    }


@router.get(
    "/research/{task_id}/report",
    responses={
        200: {"content": {"application/pdf": {}, "text/markdown": {}, "application/json": {}}}
    },
)
async def get_report(
    task_id: uuid.UUID,
    format: ReportFormat = Query(default="json"),
    user: User = Depends(report_limited),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    """Download the newest stored report as PDF, Markdown or JSON. A finished task from before
    reports were stored gets its report on the first request."""
    row = await service.get_or_generate(db, user.user_id, task_id, settings)
    return Response(
        content=service.content(row, format),
        media_type=service.CONTENT_TYPES[format],
        headers={
            "Content-Disposition": f'attachment; filename="{service.filename(row, format)}"',
            "Cache-Control": "private, no-cache",
            "X-Report-Id": str(row.report_id),
            "X-Report-Generated-At": row.generated_at.isoformat(),
        },
    )


@router.post(
    "/research/{task_id}/report/regenerate",
    response_model=ReportGenerated,
    status_code=status.HTTP_201_CREATED,
)
async def regenerate_report(
    task_id: uuid.UUID,
    user: User = Depends(report_limited),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ReportGenerated:
    """Write a new version of the report from the stored analysis results. The agents do not
    run again and the results are not changed."""
    row = await service.generate(db, user.user_id, task_id, settings)
    return ReportGenerated.model_validate(row, from_attributes=True)


@router.get("/research/{task_id}/summary", response_model=ReportSummary)
async def get_summary(
    task_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ReportSummary:
    """Executive summary, themed findings, coverage and conflicts of a finished task."""
    return await service.get_summary(db, user.user_id, task_id)


@router.get("/reports", response_model=ReportList)
async def list_reports(
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> ReportList:
    """The newest report of each of your research tasks, newest first."""
    rows = await service.list_reports(db, user.user_id)
    return ReportList(items=[ReportOut.model_validate(_fields(r)) for r in rows])


@router.get("/reports/{report_id}", response_model=ReportDetail)
async def get_report_by_id(
    report_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ReportDetail:
    """One stored report as structured sections, for the in-app viewer."""
    row = await service.get_report_by_id(db, user.user_id, report_id)
    return ReportDetail.model_validate(
        {**_fields(row), "pdf_available": row.pdf is not None, "report": row.report_json}
    )
