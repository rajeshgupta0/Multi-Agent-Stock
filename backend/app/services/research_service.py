"""Research tasks: create (idempotent), re-run, read. Every query filters by user_id."""

from __future__ import annotations

import copy
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.markets import AGENT_NAMES
from app.models.security import Security
from app.models.user_data import AgentResult, ResearchTask
from app.services.user_data_service import get_research
from app.supervisor.progress import initial_progress, skip_pending, status_view
from app.supervisor.state import SupervisorSettings

ACTIVE = ("queued", "running")
# Longer than the worker's job limit (20 min): such a run lost its process, e.g. in a restart.
STALE_AFTER = timedelta(minutes=25)
INTERRUPTED = "The run was interrupted (the server restarted). Start it again."


async def expire_stale(db: AsyncSession, user_id: uuid.UUID) -> int:
    """End the user's runs whose process is gone. Without this they stay 'running' forever and
    block every new run of the same company."""
    now = datetime.now(UTC)
    rows = (
        await db.scalars(
            select(ResearchTask)
            .where(
                ResearchTask.user_id == user_id,
                ResearchTask.status.in_(ACTIVE),
                func.coalesce(ResearchTask.started_at, ResearchTask.created_at) < now - STALE_AFTER,
            )
            .with_for_update(skip_locked=True)
        )
    ).all()
    for task in rows:
        progress = copy.deepcopy(task.progress or {})
        if progress.get("stages"):
            skip_pending(progress, now, "the run was interrupted")
        progress |= {"stage": "failed", "step": None, "updated_at": now.isoformat()}
        progress["seq"] = int(progress.get("seq", 0)) + 1
        task.progress = progress
        task.status, task.error, task.completed_at = "failed", INTERRUPTED, now
    if rows:
        await db.commit()
    return len(rows)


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
    security_id = security.security_id
    await expire_stale(db, user_id)
    existing = await active_task(db, user_id, security_id, period)
    if existing is not None:
        return existing, False
    requested = list(agents or AGENT_NAMES)
    task = ResearchTask(
        user_id=user_id,
        security_id=security_id,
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
        raced = await active_task(db, user_id, security_id, period)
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
    await expire_stale(db, user_id)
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
