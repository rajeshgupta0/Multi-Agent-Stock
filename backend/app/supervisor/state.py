"""Shared state of the LangGraph Supervisor workflow (Module 7).

Fundamental, Technical and News run IN PARALLEL and write to the same state keys in the same
step. LangGraph only allows that for keys with a reducer; without one it raises
InvalidUpdateError. So every key a parallel node may update is `Annotated[..., reducer]`:
dicts keyed by agent are merged (`merge_dicts`), warnings are concatenated (`operator.add`).
Nodes return only the keys they change, e.g. `{"agent_status": {"news": "completed"}}`.
"""

from __future__ import annotations

import operator
from dataclasses import dataclass
from typing import Annotated, Any, Literal, TypedDict

from app.core.config import get_settings

AgentName = Literal["fundamental", "technical", "news", "risk"]
AgentStatus = Literal[
    "pending", "running", "completed", "retrying", "failed", "unavailable", "skipped"
]

ALL_AGENTS: tuple[AgentName, ...] = ("fundamental", "technical", "news", "risk")
ANALYSIS_AGENTS: tuple[AgentName, ...] = ("fundamental", "technical", "news")  # run in parallel


def merge_dicts(left: dict[str, Any] | None, right: dict[str, Any] | None) -> dict[str, Any]:
    """Reducer for per-agent maps: keys from `right` win, other keys are kept."""
    return {**(left or {}), **(right or {})}


class ResearchState(TypedDict, total=False):
    """State passed between the Supervisor's nodes.

    Request
    - task_id: the research_tasks row this run belongs to; also the LangGraph thread_id, so a
      checkpointer can resume the same run.
    - user_id: owner of the task. Every database write made for the run is scoped to it.
    - company_name, ticker, market, analysis_period: the user's request as received
      (market is one of NSE, BSE, NYSE, NASDAQ; period e.g. "1Y").
    - security: the resolved listing from the Module 2 search service: symbol, exchange,
      currency and provider_symbol. Agents receive the resolved values, not raw user input.
    - requested_agents: which agents this run uses (default all four); the others are
      'skipped'.
    - company_profile, data_snapshot: collected by the data stage before the graph starts
      (sector, website, ... and references to the stored rows used). Passed through unchanged
      to final_data, because the report reads nothing else.

    Agent results (written by one node each, so no reducer is needed)
    - fundamental_result / technical_result / news_result / risk_result: the agent's validated
      output as `model.model_dump()`, or None when the agent is unavailable. Never a
      placeholder: an unavailable agent stays None and is reported as such.

    Tracking (written by parallel nodes, so each has a reducer)
    - agent_status: agent -> pending | running | completed | retrying | failed | unavailable |
      skipped. 'failed' is temporary; the router turns it into a retry or 'unavailable'.
    - errors: agent -> list of {kind, message, retryable, attempt, at}, one per failed attempt
      (classified by supervisor/errors.py, sanitised).
    - retry_count: agent -> retries used so far (0 on the first attempt).
    - validation: agent -> {valid, kind, issues[]} from supervisor/validation.py.
    - warnings: run-level warnings (partial outputs, unavailable agents, comparisons that
      were not possible); concatenated across nodes.

    Results of the Supervisor's own steps
    - conflicts: cross-agent conflicts found by comparing the structured outputs (not resolved).
    - final_data: the consolidated result handed to Module 8 (no report text here).
    - report_result: outcome of Module 8's report generation: {status, error, report_id}. The
      report itself is stored by Module 8, never in this state.
    - started_at / finished_at: ISO-8601 UTC timestamps of the run.
    """

    task_id: str
    user_id: str
    company_name: str
    ticker: str
    market: str
    analysis_period: str
    security: dict[str, Any]
    requested_agents: list[AgentName]
    company_profile: dict[str, Any] | None
    data_snapshot: dict[str, Any]
    fundamental_result: dict[str, Any] | None
    technical_result: dict[str, Any] | None
    news_result: dict[str, Any] | None
    risk_result: dict[str, Any] | None
    agent_status: Annotated[dict[str, AgentStatus], merge_dicts]
    errors: Annotated[dict[str, list[dict[str, Any]]], merge_dicts]
    retry_count: Annotated[dict[str, int], merge_dicts]
    validation: Annotated[dict[str, dict[str, Any]], merge_dicts]
    warnings: Annotated[list[str], operator.add]
    conflicts: list[dict[str, Any]]
    final_data: dict[str, Any]
    report_result: dict[str, Any]
    started_at: str
    finished_at: str | None


@dataclass(frozen=True)
class SupervisorSettings:
    """Retry policy, from settings (SUPERVISOR_MAX_RETRIES, AGENT_TIMEOUT_SECONDS,
    SUPERVISOR_BACKOFF_SECONDS)."""

    max_retries: int = 2  # retries after the first attempt, so at most 3 attempts
    agent_timeout_seconds: float = 120.0
    backoff_seconds: tuple[float, ...] = (1.0, 3.0)

    def backoff(self, retry_number: int) -> float:
        """Wait before retry `retry_number` (1-based); the last value repeats."""
        if not self.backoff_seconds:
            return 0.0
        i = min(max(retry_number, 1), len(self.backoff_seconds)) - 1
        return self.backoff_seconds[i]

    @classmethod
    def from_settings(cls) -> SupervisorSettings:
        s = get_settings()
        backoff = tuple(float(x) for x in s.SUPERVISOR_BACKOFF_SECONDS.split(",") if x.strip())
        return cls(
            max_retries=s.SUPERVISOR_MAX_RETRIES,
            agent_timeout_seconds=s.AGENT_TIMEOUT_SECONDS,
            backoff_seconds=backoff,
        )


def _defaults() -> SupervisorSettings:
    try:
        return SupervisorSettings.from_settings()
    except Exception:  # settings need env (e.g. JWT_SECRET); tools without it use the defaults
        return SupervisorSettings()


_SETTINGS = _defaults()
MAX_RETRIES = _SETTINGS.max_retries
AGENT_TIMEOUT_SECONDS = _SETTINGS.agent_timeout_seconds
BACKOFF_SECONDS = _SETTINGS.backoff_seconds
