"""Research tasks: create (idempotent), re-run, read. Every query filters by user_id."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.markets import AGENT_NAMES
from app.models.security import Security
from app.models.user_data import AgentResult, ResearchTask
from app.services.user_data_service import get_research
from app.supervisor.progress import initial_progress, status_view
from app.supervisor.state import SupervisorSettings

ACTIVE = ("queued", "running")


async def active_task(
    db: AsyncSession, user_id: uuid.UUID, security_id: uuid.UUID, period: str
) -> ResearchTask | None:
    result = await db.execute(
        select(ResearchTask)
        .where(
            ResearchTask.user_id == user_id,
            ResearchTask.security_id == security_id,
            ResearchTask.analysis_period == period,
            ResearchTask.status.in_(ACTIVE),
        )
        .options(selectinload(ResearchTask.security))
    )
    return result.scalar_one_or_none()


async def create_task(
    db: AsyncSession,
    user_id: uuid.UUID,
    security: Security,
    period: str,
    agents: list[str] | None,
    rerun_of: uuid.UUID | None = None,
) -> tuple[ResearchTask, bool]:
    """Return (task, created). An active task for the same user + security + period is
    returned instead of creating a duplicate (also under a concurrent insert race)."""
    existing = await active_task(db, user_id, security.security_id, period)
    if existing is not None:
        return existing, False
    requested = list(agents or AGENT_NAMES)
    task = ResearchTask(
        user_id=user_id,
        security_id=security.security_id,
        status="queued",
        analysis_period=period,
        requested_agents=requested,
        progress=initial_progress(requested),
        rerun_of=rerun_of,
    )
    db.add(task)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raced = await active_task(db, user_id, security.security_id, period)
        if raced is None:
            raise
        return raced, False
    return await get_research(db, user_id, task.task_id), True


async def rerun(
    db: AsyncSession, user_id: uuid.UUID, task_id: uuid.UUID
) -> tuple[ResearchTask, bool]:
    original = await get_research(db, user_id, task_id)  # 404 for other users' tasks
    return await create_task(
        db,
        user_id,
        original.security,
        original.analysis_period,
        list(original.requested_agents),
        rerun_of=original.task_id,
    )


async def agent_runs(db: AsyncSession, user_id: uuid.UUID, task_id: uuid.UUID) -> list[AgentResult]:
    result = await db.execute(
        select(AgentResult)
        .join(ResearchTask, ResearchTask.task_id == AgentResult.task_id)
        .where(AgentResult.task_id == task_id, ResearchTask.user_id == user_id)
        .order_by(AgentResult.started_at)
    )
    return list(result.scalars().all())


async def status_snapshot(
    db: AsyncSession, user_id: uuid.UUID, task_id: uuid.UUID
) -> tuple[int, dict[str, object]] | None:
    """(change counter, public status object). Columns are read directly, so the identity map
    never hides a newer row from the event stream."""
    row = (
        await db.execute(
            select(
                ResearchTask.status,
                ResearchTask.progress,
                ResearchTask.requested_agents,
                ResearchTask.error,
            ).where(ResearchTask.task_id == task_id, ResearchTask.user_id == user_id)
        )
    ).one_or_none()
    if row is None:
        return None
    progress = dict(row.progress or {})
    retries = SupervisorSettings.from_settings().max_retries
    view = status_view(
        task_id, row.status, progress, list(row.requested_agents), row.error, retries
    )
    return int(progress.get("seq", 0)), view
