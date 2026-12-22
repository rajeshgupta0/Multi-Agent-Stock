"""Orchestrated research tasks: start, poll, stream progress (SSE), re-run.

List and delete live in user_data.py (research history); every query filters by user_id.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request, status
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.deps import _bearer, get_current_user, research_limited
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.security import (
    InvalidTokenError,
    create_stream_token,
    decode_access_token,
    decode_stream_token,
)
from app.db.session import get_db
from app.models.user import User
from app.models.user_data import ResearchTask
from app.reports.service import latest_reports
from app.schemas.research import (
    AgentRunOut,
    EventsToken,
    ResearchAccepted,
    ResearchCreate,
    ResearchTaskDetail,
    TaskStatusOut,
)
from app.schemas.user_data import ReportRef
from app.services import research_service, search_service, user_data_service
from app.services.auth_service import get_user_by_id
from app.supervisor.progress import TERMINAL
from app.supervisor.queue import TaskQueue, get_task_queue

router = APIRouter(prefix="/research", tags=["research"])

POLL_SECONDS = 0.5
HEARTBEAT_SECONDS = 15.0
MAX_STREAM_SECONDS = 20 * 60


def _accepted(task: ResearchTask, created: bool) -> ResearchAccepted:
    base = f"/api/v1/research/{task.task_id}"
    return ResearchAccepted(
        task_id=task.task_id,
        status=task.status,
        existing=not created,
        status_url=f"{base}/status",
        events_url=f"{base}/events",
        task_url=base,
    )


@router.post("", response_model=ResearchAccepted, status_code=status.HTTP_202_ACCEPTED)
async def start_research(
    body: ResearchCreate,
    background: BackgroundTasks,
    user: User = Depends(research_limited),
    db: AsyncSession = Depends(get_db),
    queue: TaskQueue = Depends(get_task_queue),
) -> ResearchAccepted:
    security = await search_service.get_security(db, body.ticker, body.market)
    if security is None:
        raise AppError(
            404,
            "SECURITY_NOT_FOUND",
            f"No listed security {body.ticker} found on {body.market.value}",
        )
    period = (
        body.analysis_period
        or (await user_data_service.get_or_create_preferences(db, user.user_id)).analysis_period
    )
    task, created = await research_service.create_task(
        db, user.user_id, security, period, list(body.agents) if body.agents else None
    )
    if created:
        await queue.submit(task.task_id, background)
    return _accepted(task, created)


@router.get("/{task_id}/status", response_model=TaskStatusOut)
async def get_status(
    task_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TaskStatusOut:
    snapshot = await research_service.status_snapshot(db, user.user_id, task_id)
    if snapshot is None:
        raise AppError(404, "NOT_FOUND", "Research task not found")
    return TaskStatusOut.model_validate(snapshot[1])


@router.get("/{task_id}", response_model=ResearchTaskDetail)
async def get_task(
    task_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ResearchTaskDetail:
    task = await user_data_service.get_research(db, user.user_id, task_id)
    detail = ResearchTaskDetail.model_validate(task)
    report = (await latest_reports(db, user.user_id, [task_id])).get(task_id)
    detail.report = ReportRef.model_validate(report) if report else None
    detail.agent_runs = [
        AgentRunOut.model_validate(r)
        for r in await research_service.agent_runs(db, user.user_id, task_id)
    ]
    return detail


@router.post(
    "/{task_id}/rerun", response_model=ResearchAccepted, status_code=status.HTTP_202_ACCEPTED
)
async def rerun_task(
    task_id: uuid.UUID,
    background: BackgroundTasks,
    user: User = Depends(research_limited),
    db: AsyncSession = Depends(get_db),
    queue: TaskQueue = Depends(get_task_queue),
) -> ResearchAccepted:
    task, created = await research_service.rerun(db, user.user_id, task_id)
    if created:
        await queue.submit(task.task_id, background)
    return _accepted(task, created)


@router.post("/{task_id}/events-token", response_model=EventsToken)
async def events_token(
    task_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> EventsToken:
    """Short-lived token (bound to this user and task) for EventSource, which cannot send an
    Authorization header."""
    await user_data_service.get_research(db, user.user_id, task_id)  # ownership check
    token = create_stream_token(user.user_id, task_id, settings)
    return EventsToken(token=token.token, expires_in=token.expires_in)


async def _stream_user(
    task_id: uuid.UUID,
    token: str | None,
    credentials: HTTPAuthorizationCredentials | None,
    db: AsyncSession,
    settings: Settings,
) -> User:
    try:
        if token:
            user_id = decode_stream_token(token, task_id, settings)
        elif credentials is not None and credentials.scheme.lower() == "bearer":
            user_id = decode_access_token(credentials.credentials, settings)
        else:
            raise InvalidTokenError("Not authenticated")
    except InvalidTokenError as exc:
        raise AppError(
            401, "UNAUTHORIZED", str(exc), headers={"WWW-Authenticate": "Bearer"}
        ) from exc
    user = await get_user_by_id(db, user_id)
    if user is None or not user.is_active:
        raise AppError(401, "UNAUTHORIZED", "Not authenticated")
    return user


def _sse(event: str, data: object, event_id: int | None = None) -> str:
    head = f"id: {event_id}\n" if event_id is not None else ""
    return f"{head}event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


@router.get("/{task_id}/events")
async def task_events(
    task_id: uuid.UUID,
    request: Request,
    token: str | None = Query(default=None, max_length=2048),
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> StreamingResponse:
    """Server-Sent Events: `status` (the same object as /status) on every change, then `done`."""
    user = await _stream_user(task_id, token, credentials, db, settings)
    user_id = user.user_id
    first = await research_service.status_snapshot(db, user_id, task_id)
    if first is None:
        raise AppError(404, "NOT_FOUND", "Research task not found")

    async def stream() -> AsyncIterator[str]:
        last: tuple[int, str] | None = None
        idle = 0.0
        waited = 0.0
        snapshot: tuple[int, dict[str, object]] | None = first
        yield "retry: 2000\n\n"
        while True:
            if snapshot is None:  # deleted meanwhile
                yield _sse("done", {"overall_status": "deleted"})
                return
            seq, raw = snapshot
            view = TaskStatusOut.model_validate(raw)
            if (seq, view.overall_status) != last:
                last, idle = (seq, view.overall_status), 0.0
                yield _sse("status", view.model_dump(mode="json"), seq)
            if view.overall_status in TERMINAL:
                yield _sse("done", {"overall_status": view.overall_status}, seq)
                return
            if waited >= MAX_STREAM_SECONDS or await request.is_disconnected():
                return
            await asyncio.sleep(POLL_SECONDS)
            waited += POLL_SECONDS
            idle += POLL_SECONDS
            if idle >= HEARTBEAT_SECONDS:
                idle = 0.0
                yield ": keep-alive\n\n"
            await db.commit()  # end the read transaction; the next poll sees new commits
            snapshot = await research_service.status_snapshot(db, user_id, task_id)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ------------------------------------------------------------------ Module 7 document paths

# POST /api/research and GET /api/research/{task_id}/status: the same handlers, so the same
# authentication, ownership check and rate limit.
compat_router = APIRouter(prefix="/api/research", tags=["research (Module 7 aliases)"])
compat_router.add_api_route(
    "",
    start_research,
    methods=["POST"],
    response_model=ResearchAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
compat_router.add_api_route(
    "/{task_id}/status", get_status, methods=["GET"], response_model=TaskStatusOut
)
