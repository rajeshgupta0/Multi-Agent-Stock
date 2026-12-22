"""arq worker for research tasks (used when REDIS_URL is set).

Run: arq app.worker.WorkerSettings
"""

from __future__ import annotations

import uuid
from typing import Any, ClassVar

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.supervisor.queue import run_task


async def run_research_job(ctx: dict[str, Any], task_id: str) -> str:
    return await run_task(uuid.UUID(task_id))


async def startup(ctx: dict[str, Any]) -> None:
    s = get_settings()
    configure_logging(s.LOG_LEVEL, s.LOG_JSON)


def _redis_settings() -> Any:
    from arq.connections import RedisSettings

    return RedisSettings.from_dsn(get_settings().REDIS_URL or "redis://localhost:6379/0")


class WorkerSettings:
    functions: ClassVar[list[Any]] = [run_research_job]
    on_startup = startup
    redis_settings = _redis_settings()
    max_jobs = 4
    job_timeout = 1200  # seconds; covers 3 attempts of 120 s before Risk and 3 for Risk
