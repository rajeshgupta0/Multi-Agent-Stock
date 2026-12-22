"""Evaluation metrics that can be read from the database (Module 10): used by GET
/api/v1/admin/metrics and by scripts/evaluate.py. Counts across all users, no user data."""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import numpy as np
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.user_data import AgentResult, ResearchReport, ResearchTask, SourceDocument

FINISHED = ("completed", "partial", "failed")
SUCCEEDED = ("completed", "partial")  # a partial output is valid, with stated gaps
MAX_TASKS = 500


class Ratio(BaseModel):
    """A share with its counts, so a small sample is visible."""

    part: int
    total: int
    value: float | None  # None when there is nothing to measure


class Timing(BaseModel):
    count: int
    median_seconds: float | None
    p90_seconds: float | None


class AgentMetrics(BaseModel):
    agent: str
    completion: Ratio
    timing: Timing


class CostMetrics(BaseModel):
    tasks: int
    input_tokens: int
    output_tokens: int
    tokens_per_task: float | None
    cost_usd_per_task: float | None
    note: str


class EvaluationMetrics(BaseModel):
    generated_at: datetime
    tasks_by_status: dict[str, int]
    agent_completion: Ratio
    agents: list[AgentMetrics]
    task_timing: Timing
    citation_coverage: float | None  # mean over the newest report of each task
    report_completeness: float | None
    reports: int
    links_open: Ratio
    links_blocked: int  # the site refuses automated checks: neither open nor broken
    links_unchecked: int
    cost: CostMetrics
    max_tasks: int = MAX_TASKS


def ratio(part: int, total: int) -> Ratio:
    return Ratio(part=part, total=total, value=part / total if total else None)


def timing(seconds: Sequence[float]) -> Timing:
    if not seconds:
        return Timing(count=0, median_seconds=None, p90_seconds=None)
    return Timing(
        count=len(seconds),
        median_seconds=round(float(np.median(seconds)), 3),
        p90_seconds=round(float(np.percentile(seconds, 90)), 3),
    )


def _mean(values: Sequence[float | None]) -> float | None:
    known = [float(v) for v in values if v is not None]
    return round(sum(known) / len(known), 4) if known else None


def cost_metrics(usages: Sequence[dict[str, Any]], settings: Settings) -> CostMetrics:
    n = len(usages)
    tokens_in = sum(int(u.get("input_tokens", 0)) for u in usages)
    tokens_out = sum(int(u.get("output_tokens", 0)) for u in usages)
    price_in, price_out = settings.LLM_INPUT_PRICE_PER_MTOK, settings.LLM_OUTPUT_PRICE_PER_MTOK
    cost = None
    if tokens_in + tokens_out == 0:
        note = "No LLM tokens were used: text came from fixed templates, so the LLM cost is zero."
        cost = 0.0 if n else None
    elif price_in is None or price_out is None:
        note = "LLM_INPUT_PRICE_PER_MTOK and LLM_OUTPUT_PRICE_PER_MTOK are not set."
    else:
        cost = round((tokens_in * price_in + tokens_out * price_out) / 1e6 / n, 6)
        note = "Prices are the configured values, not looked up."
    return CostMetrics(
        tasks=n,
        input_tokens=tokens_in,
        output_tokens=tokens_out,
        tokens_per_task=round((tokens_in + tokens_out) / n, 1) if n else None,
        cost_usd_per_task=cost,
        note=note,
    )


async def compute(
    db: AsyncSession, settings: Settings, task_ids: Sequence[uuid.UUID] | None = None
) -> EvaluationMetrics:
    """Metrics of the given tasks, or of the newest finished ones."""
    query = select(
        ResearchTask.task_id,
        ResearchTask.status,
        ResearchTask.started_at,
        ResearchTask.completed_at,
        ResearchTask.progress,
    ).where(ResearchTask.status.in_(FINISHED))
    if task_ids is not None:
        query = query.where(ResearchTask.task_id.in_(task_ids))
    tasks = (
        await db.execute(query.order_by(ResearchTask.created_at.desc()).limit(MAX_TASKS))
    ).all()
    ids = [t.task_id for t in tasks]
    by_status: dict[str, int] = defaultdict(int)
    for t in tasks:
        by_status[t.status] += 1

    # agent_results has one row per attempt: the last one decides whether the agent completed.
    attempts = (
        await db.execute(
            select(
                AgentResult.task_id,
                AgentResult.agent_name,
                AgentResult.status,
                AgentResult.duration_ms,
            )
            .where(AgentResult.task_id.in_(ids), AgentResult.status != "skipped")
            .order_by(AgentResult.started_at)
        )
    ).all()
    last: dict[tuple[uuid.UUID, str], str] = {}
    durations: dict[str, list[float]] = defaultdict(list)
    for a in attempts:
        last[(a.task_id, a.agent_name)] = a.status
        if a.duration_ms is not None:
            durations[a.agent_name].append(a.duration_ms / 1000)
    names = sorted({name for _, name in last})
    agents = []
    for name in names:
        results = [s for (_, n), s in last.items() if n == name]
        ok = sum(s in SUCCEEDED for s in results)
        agents.append(
            AgentMetrics(
                agent=name, completion=ratio(ok, len(results)), timing=timing(durations[name])
            )
        )

    reports = (
        await db.execute(
            select(ResearchReport.citation_coverage, ResearchReport.completeness)
            .ext(distinct_on(ResearchReport.task_id))
            .where(ResearchReport.task_id.in_(ids), ResearchReport.status != "failed")
            .order_by(ResearchReport.task_id, ResearchReport.version.desc())
        )
    ).all()
    links = (
        await db.execute(
            select(SourceDocument.url, SourceDocument.url_check_status)
            .distinct()
            .where(SourceDocument.task_id.in_(ids), SourceDocument.url.is_not(None))
        )
    ).all()
    opened = sum(link.url_check_status == "ok" for link in links)
    blocked = sum(link.url_check_status == "blocked" for link in links)
    unchecked = sum(link.url_check_status is None for link in links)
    return EvaluationMetrics(
        generated_at=datetime.now(UTC),
        tasks_by_status=dict(by_status),
        agent_completion=ratio(sum(s in SUCCEEDED for s in last.values()), len(last)),
        agents=agents,
        task_timing=timing(
            [
                (t.completed_at - t.started_at).total_seconds()
                for t in tasks
                if t.started_at and t.completed_at
            ]
        ),
        citation_coverage=_mean([r.citation_coverage for r in reports]),
        report_completeness=_mean([r.completeness for r in reports]),
        reports=len(reports),
        links_open=ratio(opened, len(links) - unchecked - blocked),
        links_blocked=blocked,
        links_unchecked=unchecked,
        cost=cost_metrics([(t.progress or {}).get("llm_usage") or {} for t in tasks], settings),
    )
