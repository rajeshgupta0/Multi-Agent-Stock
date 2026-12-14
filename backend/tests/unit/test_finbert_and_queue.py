"""FinBERT wrapper (with a stand-in pipeline: no model download) and the task-queue selection."""

from __future__ import annotations

import sys
import types
import uuid
from typing import Any

import pytest
from fastapi import BackgroundTasks

from app.agents.news_sentiment import finbert as fb
from app.agents.supervisor import queue as q
from app.core.config import get_settings


def _row(pos: float, neg: float, neu: float) -> list[dict[str, Any]]:
    return [
        {"label": "positive", "score": pos},
        {"label": "negative", "score": neg},
        {"label": "neutral", "score": neu},
    ]


def test_to_scores_picks_the_highest_probability() -> None:
    s = fb._to_scores(_row(0.7, 0.1, 0.2))
    assert s is not None and s.label == "positive"
    assert s.probabilities == {"positive": 0.7, "negative": 0.1, "neutral": 0.2}
    assert fb._to_scores([{"label": "positive", "score": 1.0}]) is None  # incomplete
    assert fb._to_scores({"label": "LABEL_0", "score": 1.0}) is None


async def test_transformers_finbert_scores_through_the_pipeline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []

    def fake_pipeline(task: str, **kw: Any) -> Any:
        calls.append({"task": task, **kw})

        def run(texts: list[str], **opts: Any) -> list[Any]:
            assert opts["truncation"] is True and opts["max_length"] == fb.MAX_TOKENS
            return [_row(0.1, 0.8, 0.1) if "falls" in t else _row(0.2, 0.1, 0.7) for t in texts]

        return run

    monkeypatch.setitem(sys.modules, "transformers", types.SimpleNamespace(pipeline=fake_pipeline))
    model = fb.TransformersFinbert("ProsusAI/finbert")
    assert await model.score([]) == []
    out = await model.score(["Shares falls on results", "Company holds AGM"])
    assert [s.label if s else None for s in out] == ["negative", "neutral"]
    await model.score(["again"])
    assert len(calls) == 1 and calls[0]["device"] == -1  # loaded once, on CPU


def test_unavailable_reasons(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "FINBERT_ENABLED", False)
    assert "disabled" in (fb.finbert_unavailable_reason() or "")
    monkeypatch.setattr(settings, "FINBERT_ENABLED", True)
    monkeypatch.setitem(sys.modules, "torch", None)  # import fails
    assert "not installed" in (fb.finbert_unavailable_reason() or "")
    fb.get_finbert.cache_clear()
    assert fb.get_finbert() is None
    fb.get_finbert.cache_clear()


async def test_background_queue_schedules_run_task() -> None:
    bg = BackgroundTasks()
    queue = q.BackgroundTasksQueue()
    tid = uuid.uuid4()
    await queue.submit(tid, bg)
    assert len(bg.tasks) == 1 and bg.tasks[0].func is q.run_task and bg.tasks[0].args == (tid,)
    assert await queue.depth() is None


async def test_arq_queue_enqueues_with_a_stable_job_id(monkeypatch: pytest.MonkeyPatch) -> None:
    class Pool:
        def __init__(self) -> None:
            self.jobs: list[tuple[Any, ...]] = []

        async def enqueue_job(self, name: str, *args: Any, _job_id: str) -> None:
            self.jobs.append((name, *args, _job_id))

        async def zcard(self, key: str) -> int:
            assert key == "arq:queue"
            return len(self.jobs)

    pool = Pool()
    queue = q.ArqQueue("redis://localhost:6379/0")

    async def get_pool() -> Pool:
        return pool

    monkeypatch.setattr(queue, "_get_pool", get_pool)
    tid = uuid.uuid4()
    await queue.submit(tid, BackgroundTasks())
    assert pool.jobs == [("run_research_job", str(tid), f"research:{tid}")]
    assert await queue.depth() == 1


def test_queue_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    q.get_task_queue.cache_clear()
    try:
        monkeypatch.setattr(settings, "REDIS_URL", None)
        assert isinstance(q.get_task_queue(), q.BackgroundTasksQueue)
        q.get_task_queue.cache_clear()
        monkeypatch.setattr(settings, "REDIS_URL", "redis://localhost:6379/0")
        monkeypatch.setattr(q, "_arq_available", lambda: True)
        assert isinstance(q.get_task_queue(), q.ArqQueue)
        q.get_task_queue.cache_clear()
        monkeypatch.setattr(q, "_arq_available", lambda: False)
        assert isinstance(q.get_task_queue(), q.BackgroundTasksQueue)
    finally:
        q.get_task_queue.cache_clear()


async def test_run_task_binds_task_id_for_logging(monkeypatch: pytest.MonkeyPatch) -> None:
    import structlog

    seen: dict[str, Any] = {}

    async def fake_run(task_id: uuid.UUID, deps: Any) -> str:
        seen.update(structlog.contextvars.get_contextvars())
        return "completed"

    monkeypatch.setattr(q, "run_research", fake_run)
    monkeypatch.setattr(q, "production_deps", lambda: None)
    tid = uuid.uuid4()
    assert await q.run_task(tid) == "completed"
    assert seen["task_id"] == str(tid)
    assert "task_id" not in structlog.contextvars.get_contextvars()
