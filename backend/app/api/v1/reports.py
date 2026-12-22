"""Research reports: generate/download per task and format; list the user's reports."""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.deps import get_current_user, report_limited
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.user import User
from app.reports import service
from app.reports.model import ReportFormat
from app.reports.summary import ReportSummary
from app.schemas.securities import SecuritySummary

router = APIRouter(tags=["reports"])


@router.get(
    "/research/{task_id}/report",
    responses={
        200: {
            "content": {
                "text/html": {},
                "application/pdf": {},
                "text/markdown": {},
                "application/json": {},
            }
        }
    },
)
async def get_report(
    task_id: uuid.UUID,
    format: ReportFormat = Query(default="html"),
    download: bool = Query(default=False),
    user: User = Depends(report_limited),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    row = await service.get_or_create(db, user, task_id, format, settings)
    inline = format == "html" and not download
    filename = f"stocksage-report-{task_id}.{format}"
    return Response(
        content=row.content or b"",
        media_type=row.content_type,
        headers={
            "Content-Disposition": f'{"inline" if inline else "attachment"}; filename="{filename}"',
            "Cache-Control": "private, max-age=300",
            "X-Report-Generated-At": row.created_at.isoformat() if row.created_at else "",
        },
    )


@router.get("/research/{task_id}/summary", response_model=ReportSummary)
async def get_summary(
    task_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ReportSummary:
    """Executive summary, themed findings, coverage and conflicts of a finished task."""
    return await service.get_or_create_summary(db, user, task_id)


class ReportOut(BaseModel):
    id: uuid.UUID
    task_id: uuid.UUID
    format: str
    size: int
    created_at: datetime
    analysis_period: str
    task_status: str
    security: SecuritySummary


class ReportList(BaseModel):
    items: list[ReportOut]


@router.get("/reports", response_model=ReportList)
async def list_reports(
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> ReportList:
    rows = await service.list_reports(db, user.user_id)
    return ReportList(
        items=[
            ReportOut(
                id=r.id,
                task_id=r.task_id,
                format=r.format,
                size=r.size,
                created_at=r.created_at,
                analysis_period=r.task.analysis_period,
                task_status=r.task.status,
                security=SecuritySummary.model_validate(r.task.security),
            )
            for r in rows
        ]
    )
