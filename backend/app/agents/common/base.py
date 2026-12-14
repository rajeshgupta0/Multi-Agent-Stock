"""BaseAgent: timing, structured logging, and failure capture for every agent.

`run()` never raises. Any exception inside `_run()` becomes an output with status "failed", the
error message, and no metrics, so a supervisor can carry on with the other agents.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from typing import Any, ClassVar, Generic, TypeVar

import structlog

from app.agents.common.schemas import AgentInputBase, AgentOutputBase

InputT = TypeVar("InputT", bound=AgentInputBase)
OutputT = TypeVar("OutputT", bound=AgentOutputBase)

logger = structlog.get_logger("app.agents")


class BaseAgent(ABC, Generic[InputT, OutputT]):
    name: ClassVar[str]
    version: ClassVar[str]
    description: ClassVar[str]
    input_model: ClassVar[type[AgentInputBase]]
    output_model: ClassVar[type[AgentOutputBase]]

    @abstractmethod
    async def _run(self, agent_input: InputT) -> OutputT:
        """Compute metrics (Python only), build findings and summary. May raise."""

    async def run(self, agent_input: InputT) -> OutputT:
        log = logger.bind(
            agent=self.name,
            agent_version=self.version,
            symbol=agent_input.security.symbol,
            exchange=agent_input.security.exchange.value,
        )
        log.info("agent_started")
        start = time.perf_counter()
        try:
            output = await self._run(agent_input)
        except Exception as exc:  # deliberately broad: an agent must never take others down
            output = self.failed_output(agent_input, exc)
            log.warning("agent_failed", exc_type=type(exc).__name__)
        output.duration_ms = int((time.perf_counter() - start) * 1000)
        log.info(
            "agent_finished",
            status=output.status,
            duration_ms=output.duration_ms,
            metrics=len(output.metrics),
            llm_used=output.llm_used,
        )
        return output

    def failed_output(self, agent_input: InputT, error: BaseException) -> OutputT:
        message = f"{type(error).__name__}: {error}" if str(error) else type(error).__name__
        data: dict[str, Any] = {
            "agent_name": self.name,
            "agent_version": self.version,
            "security": agent_input.security,
            "analysis_period": agent_input.analysis_period,
            "status": "failed",
            "error": message,
            "warnings": [f"Agent failed: {message}"],
            "summary_text": "This analysis could not be completed.",
        }
        return self.output_model.model_validate(data)  # type: ignore[return-value]

    @classmethod
    def describe(cls) -> dict[str, Any]:
        return {
            "name": cls.name,
            "version": cls.version,
            "description": cls.description,
            "input_schema": cls.input_model.model_json_schema(),
            "output_schema": cls.output_model.model_json_schema(),
        }
