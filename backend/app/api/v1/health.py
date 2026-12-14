from typing import Any, Literal

import structlog
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app import __version__
from app.agents.supervisor.queue import TaskQueue, get_task_queue
from app.api.v1.deps import get_current_user
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.rate_limit import get_rate_limiter
from app.db.session import get_db, get_engine
from app.models.user import User
from app.models.user_data import ResearchTask
from app.providers.circuit import all_breakers
from app.providers.registry import ProviderRegistry, get_provider_registry

router = APIRouter(tags=["health"])
logger = structlog.get_logger(__name__)


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    db: Literal["ok", "down"]
    version: str


@router.get("/health", response_model=HealthResponse)
async def health(db: AsyncSession = Depends(get_db)) -> HealthResponse:
    try:
        await db.execute(text("SELECT 1"))
        db_status: Literal["ok", "down"] = "ok"
    except Exception as exc:  # any DB failure means "down"; never crash the probe
        logger.warning("health_db_down", exc_type=type(exc).__name__)
        db_status = "down"
    return HealthResponse(
        status="ok" if db_status == "ok" else "degraded", db=db_status, version=__version__
    )


# ------------------------------------------------------------------ admin details


class ProviderStatus(BaseModel):
    provider: str
    enabled: bool
    state: Literal["closed", "open", "half_open", "unused"]
    consecutive_failures: int = 0
    retry_after_seconds: float = 0.0
    last_failure: str | None = None
    last_failure_at: str | None = None
    last_success_at: str | None = None


class QueueStatus(BaseModel):
    backend: str
    depth: int | None
    depth_note: str | None = None
    tasks_queued: int
    tasks_running: int


class PoolStatus(BaseModel):
    size: int | None
    checked_out: int | None
    overflow: int | None


class HealthDetails(BaseModel):
    status: Literal["ok", "degraded"]
    db: Literal["ok", "down"]
    version: str
    environment: str
    llm_configured: bool
    rate_limiter: str
    db_pool: PoolStatus
    providers: list[ProviderStatus]
    queue: QueueStatus


async def require_admin(
    user: User = Depends(get_current_user), settings: Settings = Depends(get_settings)
) -> User:
    if user.email.lower() not in settings.admin_emails:
        # 404, not 403: do not reveal that the endpoint exists to non-admins.
        raise AppError(404, "NOT_FOUND", "Not found")
    return user


def _pool_status() -> PoolStatus:
    pool: Any = get_engine().pool
    try:
        return PoolStatus(size=pool.size(), checked_out=pool.checkedout(), overflow=pool.overflow())
    except AttributeError:  # NullPool / StaticPool in tests
        return PoolStatus(size=None, checked_out=None, overflow=None)


@router.get("/health/details", response_model=HealthDetails)
async def health_details(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    registry: ProviderRegistry = Depends(get_provider_registry),
    queue: TaskQueue = Depends(get_task_queue),
) -> HealthDetails:
    base = await health(db)
    snapshots = {b.name: b.snapshot() for b in all_breakers()}
    names = list(registry.provider_names) + [
        n for n in snapshots if n not in registry.provider_names
    ]
    providers: list[ProviderStatus] = []
    for name in names:
        snap = snapshots.get(name)
        if snap is None:
            providers.append(ProviderStatus(provider=name, enabled=True, state="unused"))
        else:
            providers.append(ProviderStatus.model_validate({**snap, "enabled": True}))
    counts: dict[str, int] = {"queued": 0, "running": 0}
    if base.db == "ok":
        rows = await db.execute(
            select(ResearchTask.status, func.count())
            .where(ResearchTask.status.in_(("queued", "running")))
            .group_by(ResearchTask.status)
        )
        for status, n in rows.all():
            counts[str(status)] = int(n)
    depth: int | None
    note: str | None = None
    try:
        depth = await queue.depth()
    except Exception as exc:  # Redis down: report it, do not fail the probe
        depth, note = None, f"queue unreachable ({type(exc).__name__})"
    if depth is None and note is None:
        note = "in-process queue: see tasks_queued"
    limiter = get_rate_limiter()
    return HealthDetails(
        status=base.status,
        db=base.db,
        version=base.version,
        environment=settings.ENVIRONMENT,
        llm_configured=settings.LLM_API_KEY is not None,
        rate_limiter=type(limiter).__name__,
        db_pool=_pool_status(),
        providers=providers,
        queue=QueueStatus(
            backend=queue.name,
            depth=depth,
            depth_note=note,
            tasks_queued=counts["queued"],
            tasks_running=counts["running"],
        ),
    )
