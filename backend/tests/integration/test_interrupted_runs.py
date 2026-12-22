"""A run whose process died must not stay 'running' or block new runs of the same company."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user_data import ResearchTask
from app.services.research_service import INTERRUPTED, STALE_AFTER
from tests.research_fixtures import *  # noqa: F403 (fixtures)
from tests.research_fixtures import start

pytestmark = pytest.mark.usefixtures("listings")


async def make_running(db: AsyncSession, task_id: str, age: timedelta) -> None:
    await db.execute(
        update(ResearchTask)
        .where(ResearchTask.task_id == uuid.UUID(task_id))
        .values(status="running", started_at=datetime.now(UTC) - age, completed_at=None)
    )
    await db.commit()


async def test_a_lost_run_ends_and_a_new_one_can_start(
    client: AsyncClient, headers: dict[str, str], db_session: AsyncSession, deps: Any
) -> None:
    first = (await start(client, headers))["task_id"]
    await make_running(db_session, first, STALE_AFTER + timedelta(minutes=1))
    status = (await client.get(f"/api/v1/research/{first}/status", headers=headers)).json()
    assert status["overall_status"] == "failed" and status["error"] == INTERRUPTED
    assert "running" not in {a["status"] for a in status["agents"]}
    assert (await start(client, headers))["task_id"] != first


async def test_a_normal_running_task_is_left_alone(
    client: AsyncClient, headers: dict[str, str], db_session: AsyncSession, deps: Any
) -> None:
    first = (await start(client, headers))["task_id"]
    await make_running(db_session, first, STALE_AFTER - timedelta(minutes=5))
    again = await start(client, headers)
    assert again["task_id"] == first
