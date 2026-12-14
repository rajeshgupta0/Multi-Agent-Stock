"""How research tasks are executed outside the request.

* No REDIS_URL (development): FastAPI BackgroundTasks run the task in the API process after
  the 202 response.
* REDIS_URL set and `arq` installed (`pip install -e ".[worker]"`): the task id is enqueued and
  a separate worker (`arq app.worker.WorkerSettings`) runs it.

Both call `run_task(task_id)`, which builds the production dependencies.
"""

from __future__ import annotations

import uuid
from functools import lru_cache
from typing import Any, Protocol

import structlog
from fastapi import BackgroundTasks

from app.agents.news_sentiment.finbert import get_finbert
from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.llm.client import get_llm_client
from app.providers.news.registry import get_news_sources
from app.providers.registry import get_provider_registry

from .orchestrator import ResearchDeps, run_research

logger = structlog.get_logger("app.research")


def production_deps() -> ResearchDeps:
    return ResearchDeps(
        session_factory=get_sessionmaker(),
        registry=get_provider_registry(),
        news_sources=get_news_sources(),
        scorer=get_finbert(),
        llm_factory=get_llm_client,
    )


async def run_task(task_id: uuid.UUID) -> str:
    structlog.contextvars.bind_contextvars(task_id=str(task_id))
    try:
        return await run_research(task_id, production_deps())
    finally:
        structlog.contextvars.unbind_contextvars("task_id")


class TaskQueue(Protocol):
    name: str

    async def submit(self, task_id: uuid.UUID, background: BackgroundTasks) -> None: ...

    async def depth(self) -> int | None: ...


class BackgroundTasksQueue:
    name = "background_tasks"

    async def submit(self, task_id: uuid.UUID, background: BackgroundTasks) -> None:
        background.add_task(run_task, task_id)

    async def depth(self) -> int | None:
        return None  # in-process; queued tasks are visible as status 'queued' in the database


class ArqQueue:
    name = "arq"

    def __init__(self, redis_url: str) -> None:
        self.redis_url = redis_url
        self._pool: Any = None

    async def _get_pool(self) -> Any:
        if self._pool is None:
            from arq import create_pool
            from arq.connections import RedisSettings

            self._pool = await create_pool(RedisSettings.from_dsn(self.redis_url))
        return self._pool

    async def submit(self, task_id: uuid.UUID, background: BackgroundTasks) -> None:
        pool = await self._get_pool()
        await pool.enqueue_job("run_research_job", str(task_id), _job_id=f"research:{task_id}")

    async def depth(self) -> int | None:
        pool = await self._get_pool()
        return int(await pool.zcard("arq:queue"))


def _arq_available() -> bool:
    try:
        import arq  # noqa: F401
    except ImportError:
        return False
    return True


@lru_cache
def get_task_queue() -> TaskQueue:
    """FastAPI dependency (overridden in tests)."""
    url = get_settings().REDIS_URL
    if url and _arq_available():
        return ArqQueue(url)
    if url:
        logger.warning("arq_not_installed_using_background_tasks")
    return BackgroundTasksQueue()
