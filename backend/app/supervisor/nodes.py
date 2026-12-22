"""The Supervisor workflow's nodes and routers (Module 7).

Every node returns ONLY the state keys it changes and never raises: an agent failure becomes a
classified entry in `errors` and the status 'failed', and the routers decide what happens next.

`agent_status` only reaches the caller when a node finishes, so nodes also emit custom stream
events ('running', 'retrying', one per attempt) for live progress. They carry no extra logic.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any, Literal, get_args

import structlog
from langgraph.config import get_stream_writer

from app.agents.common.schemas import AgentRequest, Market, UpstreamOutputs

from .conflicts import detect_conflicts
from .consolidate import consolidate, last_reason
from .errors import RETRY_ONCE, AgentError, ErrorKind, classify_exception, sanitize
from .registry import AgentRegistry, UnresolvedCompanyError
from .state import ALL_AGENTS, ANALYSIS_AGENTS, AgentName, ResearchState, SupervisorSettings
from .validation import OUTPUT_MODELS, validate_agent_output

logger = structlog.get_logger("app.supervisor")

LABEL: dict[str, str] = {
    "fundamental": "Fundamental",
    "technical": "Technical",
    "news": "News",
    "risk": "Risk",
}
Update = dict[str, Any]


def _now() -> str:
    return datetime.now(UTC).isoformat()


def emit(event: str, **data: Any) -> None:
    """Custom stream event; a no-op when a node is called outside a running graph."""
    try:
        writer = get_stream_writer()
    except RuntimeError:
        return
    writer({"event": event, **data})


# ------------------------------------------------------------------ retry policy (pure)


def can_retry(state: ResearchState, agent: AgentName, settings: SupervisorSettings) -> bool:
    """True when the agent's last error is retryable and its limits are not used up.
    invalid_output / empty_output get one retry in total, however they are mixed."""
    if (state.get("agent_status") or {}).get(agent) != "failed":
        return False
    errors = (state.get("errors") or {}).get(agent) or []
    if not errors or not errors[-1]["retryable"]:
        return False
    if (state.get("retry_count") or {}).get(agent, 0) >= settings.max_retries:
        return False
    if errors[-1]["kind"] in RETRY_ONCE:
        return sum(e["kind"] in RETRY_ONCE for e in errors) <= 1
    return True


def _failed(state: ResearchState, agents: tuple[AgentName, ...]) -> list[AgentName]:
    status = state.get("agent_status") or {}
    return [a for a in agents if status.get(a) == "failed"]


def _unavailable_warning(agent: AgentName, errors: list[dict[str, Any]]) -> str:
    n = len(errors)
    return (
        f"{LABEL[agent]} analysis unavailable after {n} attempt{'' if n == 1 else 's'}: "
        f"{last_reason(errors)}"
    )


class SupervisorNodes:
    def __init__(self, registry: AgentRegistry) -> None:
        self.registry = registry
        self.settings = registry.settings

    # -------------------------------------------------------------- request

    async def understand_request(self, state: ResearchState) -> Update:
        emit("step", step="understand_request")
        requested = [a for a in ALL_AGENTS if a in (state.get("requested_agents") or ALL_AGENTS)]
        base: Update = {
            "requested_agents": requested,
            "agent_status": {a: "pending" if a in requested else "skipped" for a in ALL_AGENTS},
            "retry_count": dict.fromkeys(ALL_AGENTS, 0),
            "started_at": state.get("started_at") or _now(),
        }
        market = (state.get("market") or "").upper()
        try:
            if market not in get_args(Market):
                raise UnresolvedCompanyError(f"Unknown market {market!r}")
            security = await self.registry.resolve(
                state.get("ticker") or "", state.get("company_name") or "", market
            )
        except UnresolvedCompanyError as exc:
            reason = str(exc)
        except Exception as exc:
            reason = classify_exception(exc, "supervisor").message
        else:
            return {**base, "market": market, "security": security}
        reason = f"The company could not be identified: {sanitize(reason)}"
        # No agent ran, so none may look pending or completed.
        status = {a: "unavailable" if a in requested else "skipped" for a in ALL_AGENTS}
        failed: ResearchState = {**state, "agent_status": status}  # type: ignore[typeddict-item]
        doc = consolidate(failed, reason=reason)
        for section in doc.unavailable_sections:
            if section.agent in requested:
                section.reason = reason
        return {
            **base,
            "agent_status": status,
            "final_data": doc.model_dump(mode="json"),
            "finished_at": _now(),
        }

    # -------------------------------------------------------------- one agent attempt

    def _request(self, state: ResearchState) -> AgentRequest:
        sec = state["security"]
        return AgentRequest(
            company_name=sec["name"],
            ticker=sec["symbol"],
            market=sec["exchange"],
            analysis_period=state["analysis_period"],  # type: ignore[arg-type]
            user_id=state["user_id"],
            task_id=state.get("task_id"),
        )

    async def _attempt(
        self, agent: AgentName, state: ResearchState, call: Callable[[], Awaitable[Any]]
    ) -> Update:
        """Run one attempt: call with timeout, validate, record. Never raises."""
        previous = (state.get("errors") or {}).get(agent) or []
        attempt = len(previous) + 1
        started = datetime.now(UTC)
        emit("agent_running", agent=agent, attempt=attempt)
        error: AgentError
        timed_out = False
        warnings: list[str] = []
        try:
            raw = await asyncio.wait_for(call(), timeout=self.settings.agent_timeout_seconds)
            result = validate_agent_output(agent, raw)
            if result.valid and result.model is not None:
                output = result.model.model_dump(mode="json")
                self._emit_attempt(agent, attempt, started, result.model.status, None, output)
                return {
                    f"{agent}_result": output,
                    "agent_status": {agent: "completed"},
                    "validation": {agent: result.summary()},
                }
            kind: ErrorKind = "empty_output" if result.kind == "empty_output" else "invalid_output"
            error = AgentError(agent, kind, "; ".join(result.issues))
            validation = result.summary()
        except TimeoutError as exc:
            # wait_for's own timeout, or a provider timeout raised inside the agent
            timed_out = True
            error = classify_exception(exc, agent)
            validation = {"valid": False, "kind": error.kind, "issues": [], "warnings": warnings}
        except Exception as exc:
            error = classify_exception(exc, agent)
            validation = {"valid": False, "kind": error.kind, "issues": [], "warnings": warnings}
            if error.kind == "internal":
                logger.warning("supervisor_agent_internal_error", agent=agent, exc_info=True)
        self._emit_attempt(
            agent, attempt, started, "timeout" if timed_out else "failed", error.message, None
        )
        logger.info(
            "supervisor_agent_failed", agent=agent, attempt=attempt, kind=error.kind,
            error=error.message,
        )  # fmt: skip
        return {
            f"{agent}_result": None,
            "agent_status": {agent: "failed"},
            "errors": {agent: [*previous, error.to_dict(attempt, _now())]},
            "validation": {agent: validation},
        }

    @staticmethod
    def _emit_attempt(
        agent: AgentName,
        attempt: int,
        started: datetime,
        status: str,
        error: str | None,
        output: dict[str, Any] | None,
    ) -> None:
        emit(
            "attempt_finished",
            agent=agent,
            attempt=attempt,
            status=status,
            error=error,
            output=output,
            started_at=started,
            finished_at=datetime.now(UTC),
        )

    async def _analysis(self, agent: AgentName, state: ResearchState) -> Update:
        if (state.get("agent_status") or {}).get(agent) == "skipped":
            return {}
        run = getattr(self.registry, agent)
        return await self._attempt(agent, state, lambda: run(self._request(state)))

    async def fundamental_analysis(self, state: ResearchState) -> Update:
        return await self._analysis("fundamental", state)

    async def technical_analysis(self, state: ResearchState) -> Update:
        return await self._analysis("technical", state)

    async def news_analysis(self, state: ResearchState) -> Update:
        return await self._analysis("news", state)

    # -------------------------------------------------------------- join, retry, give up

    async def validate_results(self, state: ResearchState) -> Update:
        """Join point. Runs again after each retry round, so only new warnings are added."""
        emit("step", step="validate_results")
        status = state.get("agent_status") or {}
        validation: dict[str, Any] = {}
        warnings: list[str] = []
        for agent in ANALYSIS_AGENTS:
            if status.get(agent) != "completed":
                continue
            result = validate_agent_output(agent, state.get(f"{agent}_result"))
            validation[agent] = result.summary()
            warnings += result.warnings
        known = set(state.get("warnings") or [])
        return {"validation": validation, "warnings": [w for w in warnings if w not in known]}

    async def _backoff(self, agent: AgentName, retry: int, errors: list[dict[str, Any]]) -> None:
        emit("agent_retrying", agent=agent, retry=retry, reason=last_reason(errors))
        await self.registry.sleep(self.settings.backoff(retry))

    async def retry_failed_agents(self, state: ResearchState) -> Update:
        emit("step", step="retry_failed_agents")
        agents = [a for a in ANALYSIS_AGENTS if can_retry(state, a, self.settings)]
        counts = state.get("retry_count") or {}

        async def again(agent: AgentName) -> Update:
            await self._backoff(
                agent, counts.get(agent, 0) + 1, (state.get("errors") or {}).get(agent) or []
            )
            return await self._analysis(agent, state)

        merged: Update = {"retry_count": {a: counts.get(a, 0) + 1 for a in agents}}
        for update in await asyncio.gather(*(again(a) for a in agents)):
            for key, value in update.items():
                merged[key] = (
                    {**merged[key], **value}
                    if isinstance(merged.get(key), dict) and not key.endswith("_result")
                    else value
                )
        return merged

    async def mark_unavailable(self, state: ResearchState) -> Update:
        emit("step", step="mark_unavailable")
        failed = _failed(state, ANALYSIS_AGENTS)
        errors = state.get("errors") or {}
        return {
            "agent_status": dict.fromkeys(failed, "unavailable"),
            **{f"{a}_result": None for a in failed},
            "warnings": [_unavailable_warning(a, errors.get(a) or []) for a in failed],
        }

    # -------------------------------------------------------------- risk

    def _model(self, agent: AgentName, state: ResearchState) -> Any:
        data = state.get(f"{agent}_result")
        return OUTPUT_MODELS[agent].model_validate(data) if data else None

    async def risk_analysis(self, state: ResearchState) -> Update:
        """Runs after the other three are settled. Entered again by route_after_risk to retry."""
        emit("step", step="risk_analysis")
        status = (state.get("agent_status") or {}).get("risk")
        if status == "skipped":
            return {}
        update: Update = {}
        if status == "failed":  # a retry
            retry = (state.get("retry_count") or {}).get("risk", 0) + 1
            update["retry_count"] = {"risk": retry}
            await self._backoff("risk", retry, (state.get("errors") or {}).get("risk") or [])

        async def call() -> Any:
            upstream = UpstreamOutputs(**{a: self._model(a, state) for a in ANALYSIS_AGENTS})
            return await self.registry.risk(self._request(state), upstream)

        update |= await self._attempt("risk", state, call)
        if update["agent_status"]["risk"] == "completed":
            update["warnings"] = update["validation"]["risk"]["warnings"]
            return update
        after: ResearchState = {
            "agent_status": update["agent_status"],
            "errors": update["errors"],
            "retry_count": update.get("retry_count") or state.get("retry_count") or {},
        }
        if not can_retry(after, "risk", self.settings):
            update["agent_status"] = {"risk": "unavailable"}
            update["warnings"] = [_unavailable_warning("risk", update["errors"]["risk"])]
        return update

    # -------------------------------------------------------------- conflicts, hand-off

    async def identify_conflicts(self, state: ResearchState) -> Update:
        emit("step", step="identify_conflicts")
        status = state.get("agent_status") or {}
        warnings = [
            f"comparison not possible: {a} unavailable"
            for a in ANALYSIS_AGENTS
            if status.get(a) == "unavailable"
        ]
        try:
            found = detect_conflicts(*(self._model(a, state) for a in ALL_AGENTS))
        except Exception as exc:  # never lose the agents' results over a comparison
            logger.exception("supervisor_conflict_detection_failed")
            warnings.append(f"comparison not possible: internal error ({type(exc).__name__})")
            found = []
        return {"conflicts": [c.model_dump(mode="json") for c in found], "warnings": warnings}

    async def prepare_consolidated_output(self, state: ResearchState) -> Update:
        emit("step", step="prepare_consolidated_output")
        return {
            "final_data": consolidate(state).model_dump(mode="json"),
            "finished_at": _now(),
        }

    async def generate_report(self, state: ResearchState) -> Update:
        """Module 8 writes the report. A failure is recorded and never touches the results."""
        emit("step", step="generate_report")
        try:
            data = {**state["final_data"], "user_id": state["user_id"]}
            result = await self.registry.report(data)
        except Exception as exc:
            logger.exception("report_step_failed")
            shown = str(exc) if type(exc).__name__ == "ReportFailedError" else type(exc).__name__
            return {
                "report_result": {"status": "failed", "error": sanitize(shown), "report_id": None}
            }
        return {"report_result": result}

    # -------------------------------------------------------------- routers

    def route_after_consolidation(self, state: ResearchState) -> str:
        ok = state["final_data"]["overall_status"] in ("completed", "partial")
        return "generate_report" if ok else "__end__"

    def route_after_request(self, state: ResearchState) -> list[str]:
        """Fan out, or stop when the company was not resolved.

        All three branches are always started: validate_results is a join on the full list, and
        LangGraph would wait forever for a branch that never ran. The node of an agent that was
        not requested returns at once without calling the agent."""
        if state.get("final_data"):
            return ["__end__"]
        return [f"{a}_analysis" for a in ANALYSIS_AGENTS]

    def route_after_validation(
        self, state: ResearchState
    ) -> Literal["retry_failed_agents", "mark_unavailable", "risk_analysis"]:
        failed = _failed(state, ANALYSIS_AGENTS)
        if any(can_retry(state, a, self.settings) for a in failed):
            return "retry_failed_agents"
        return "mark_unavailable" if failed else "risk_analysis"

    def route_after_risk(
        self, state: ResearchState
    ) -> Literal["risk_analysis", "identify_conflicts"]:
        retry = can_retry(state, "risk", self.settings)
        return "risk_analysis" if retry else "identify_conflicts"
