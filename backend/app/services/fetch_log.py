"""data_fetch_log helpers: every provider fetch (success, no data, or error) is recorded."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.market_data import DataFetchLog


async def log_fetch(
    db: AsyncSession,
    *,
    security_id: uuid.UUID | None,
    dataset: str,
    source: str,
    source_url: str | None,
    request_params: dict[str, Any],
    status: str,
    row_count: int = 0,
    error: str | None = None,
    duration_ms: int = 0,
    retrieved_at: datetime | None = None,
    validation: dict[str, Any] | None = None,
) -> DataFetchLog:
    entry = DataFetchLog(
        security_id=security_id,
        dataset=dataset,
        source=source,
        source_url=source_url,
        request_params=request_params,
        retrieved_at=retrieved_at or datetime.now(UTC),
        row_count=row_count,
        status=status,
        error=error,
        duration_ms=duration_ms,
        validation=validation,
    )
    db.add(entry)
    return entry


async def latest_fetch(
    db: AsyncSession,
    security_id: uuid.UUID,
    dataset: str,
    *,
    statuses: tuple[str, ...] = ("success", "no_data"),
    params: dict[str, Any] | None = None,
) -> DataFetchLog | None:
    """Most recent fetch for this security/dataset whose request_params contain `params`."""
    stmt = select(DataFetchLog).where(
        DataFetchLog.security_id == security_id,
        DataFetchLog.dataset == dataset,
        DataFetchLog.status.in_(statuses),
    )
    if params:
        stmt = stmt.where(DataFetchLog.request_params.contains(params))
    stmt = stmt.order_by(DataFetchLog.retrieved_at.desc()).limit(1)
    return (await db.execute(stmt)).scalar_one_or_none()
