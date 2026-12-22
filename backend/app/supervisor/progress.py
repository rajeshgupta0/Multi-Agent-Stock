"""research_tasks.progress: the live view of a run, written by service.py and streamed by the
SSE endpoint. The stage names are part of the API contract, so News is `news_sentiment` here."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from .state import AgentName

STAGES: tuple[str, ...] = (
    "data",
    "fundamental",
    "technical",
    "news_sentiment",
    "risk",
    "synthesis",
)
TERMINAL = frozenset({"completed", "partial", "failed"})
# Supervisor / requested_agents name -> agent_name used in stored outputs and stages
AGENT_STAGE: dict[AgentName, str] = {
    "fundamental": "fundamental",
    "technical": "technical",
    "news": "news_sentiment",
    "risk": "risk",
}
FINAL_STAGE = frozenset({"completed", "partial", "failed", "unavailable", "skipped"})


def initial_progress(requested: list[str]) -> dict[str, Any]:
    wanted = {stage for agent, stage in AGENT_STAGE.items() if agent in requested}
    stages: dict[str, dict[str, Any]] = {}
    for s in STAGES:
        skipped = s in AGENT_STAGE.values() and s not in wanted
        stages[s] = {
            "status": "skipped" if skipped else "pending",
            "started_at": None,
            "finished_at": None,
            "duration_ms": None,
            "detail": "not requested" if skipped else None,
        }
    return {
        "seq": 0,
        "stage": "queued",
        "step": None,  # the workflow node currently running
        "stages": stages,
        "agent_status": {
            a: "pending" if a in requested else "skipped" for a in AGENT_STAGE
        },
        "retry_count": {},
        "errors": {},
        "updated_at": None,
    }  # fmt: skip


def set_stage(
    progress: dict[str, Any], stage: str, status: str, now: datetime, detail: str | None = None
) -> None:
    """Update one stage in place. The duration covers all attempts, including the waits."""
    st = progress["stages"][stage]
    if st["started_at"] is None and status == "running":
        st["started_at"] = now.astimezone(UTC).isoformat()
    st["status"], st["detail"] = status, detail
    if status == "unavailable" and st["finished_at"]:
        return  # the last attempt ended earlier; keep its time
    st["finished_at"] = st["duration_ms"] = None
    if status in FINAL_STAGE and st["started_at"]:
        st["finished_at"] = now.astimezone(UTC).isoformat()
        elapsed = now - datetime.fromisoformat(st["started_at"])
        st["duration_ms"] = max(0, int(elapsed.total_seconds() * 1000))
    if status == "running":
        progress["stage"] = stage


def skip_pending(progress: dict[str, Any], now: datetime, detail: str) -> None:
    for name, st in progress["stages"].items():
        if st["status"] not in FINAL_STAGE:
            set_stage(progress, name, "skipped", now, detail)
