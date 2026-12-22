"""The report step of the research workflow: builds and stores the report of a finished run."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from app.agents.common.runtime import RunnerDeps
from app.core.config import get_settings
from app.supervisor.consolidate import ConsolidatedResearch

from .service import build_with_limits, failure_reason, store_failure, store_report


class ReportFailedError(Exception):
    """No report was stored. The message is safe to show to the user."""


def make_reporter(deps: RunnerDeps) -> Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]:
    async def report(final_data: dict[str, Any]) -> dict[str, Any]:
        doc = ConsolidatedResearch.model_validate(final_data)
        task_id, user_id = uuid.UUID(doc.task_id), uuid.UUID(final_data["user_id"])
        try:
            built = await build_with_limits(doc, deps.llm_factory(), get_settings())
            async with deps.session_factory() as db:
                row = await store_report(db, task_id, user_id, built)
                return {"status": row.status, "error": row.error, "report_id": str(row.report_id)}
        except Exception as exc:
            reason = failure_reason(exc)
            async with deps.session_factory() as db:
                await store_failure(db, task_id, user_id, reason)
            raise ReportFailedError(reason) from exc

    return report
