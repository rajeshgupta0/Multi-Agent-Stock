"""Agent contract: schema round-trips, BaseAgent failure capture, template fallback, registry.

`ExampleAgent` is a test-only agent; it is not registered in the app."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime
from typing import ClassVar

import pytest

from app.agents.common.base import BaseAgent
from app.agents.common.schemas import (
    DISCLAIMER,
    AgentInputBase,
    AgentOutputBase,
    DataGap,
    Finding,
    MetricValue,
    Provenance,
    SecurityRef,
)
from app.agents.registry import AGENT_REGISTRY, list_agents, register_agent, unregister_agent
from app.core.markets import Exchange
from app.llm.client import LLMClient
from app.llm.guardrails import narrate

SECURITY = SecurityRef(symbol="INFY", exchange=Exchange.NSE, currency="INR")


class ExampleInput(AgentInputBase):
    closes: list[float]


class ExampleOutput(AgentOutputBase):
    observations: int = 0


class ExampleAgent(BaseAgent[ExampleInput, ExampleOutput]):
    name = "example"
    version = "0.0.1"
    description = "Test-only agent: reports the last close it was given."
    input_model = ExampleInput
    output_model = ExampleOutput
    llm: ClassVar[LLMClient | None] = None

    async def _run(self, agent_input: ExampleInput) -> ExampleOutput:
        if not agent_input.closes:
            raise ValueError("no closes")
        last = agent_input.closes[-1]
        metric = MetricValue(
            name="last_close",
            value=last,
            unit="INR",
            formula="close[t]",
            inputs={"n": len(agent_input.closes)},
        )
        narration = await narrate(
            self.llm,
            system="s",
            user=f"last_close={last}",
            allowed_numbers=[last],
            template_text=f"The last close in the data is {last}.",
        )
        return ExampleOutput(
            agent_name=self.name,
            agent_version=self.version,
            security=agent_input.security,
            analysis_period=agent_input.analysis_period,
            metrics=[metric],
            summary_text=narration.text,
            llm_used=narration.llm_used,
            warnings=narration.warnings,
            observations=len(agent_input.closes),
        )


def full_output() -> AgentOutputBase:
    return AgentOutputBase(
        agent_name="x",
        agent_version="1",
        security=SECURITY,
        analysis_period="1Y",
        generated_at=datetime(2026, 12, 2, 10, 0, tzinfo=UTC),
        inputs_summary={"bars": 248},
        metrics=[
            MetricValue(
                name="ret",
                value=0.1,
                unit="%",
                period="1Y",
                formula="c1/c0-1",
                inputs={"c0": 1, "c1": 1.1},
            ),
            MetricValue(
                name="beta",
                value=None,
                unit="ratio",
                formula="cov/var",
                status="insufficient_data",
                reason="insufficient_history",
            ),
        ],
        findings=[
            Finding(
                id="f1",
                title="T",
                detail="D",
                direction="mixed",
                evidence=["ret"],
                confidence="low",
            )
        ],
        data_gaps=[DataGap(field="beta", reason="insufficient_history", impact="risk incomplete")],
        provenance=[
            Provenance(
                source="yfinance",
                source_url=None,
                retrieved_at=datetime(2026, 12, 2, tzinfo=UTC),
                as_of_date=date(2026, 12, 1),
            )
        ],
        status="partial",
    )


def test_output_round_trips_through_json() -> None:
    out = full_output()
    again = AgentOutputBase.model_validate_json(out.model_dump_json())
    assert again == out
    assert again.disclaimer == DISCLAIMER
    assert again.metric("beta") is not None and again.metric("beta").value is None  # type: ignore[union-attr]


def test_invalid_enum_values_are_rejected() -> None:
    with pytest.raises(ValueError):
        MetricValue(name="x", value=1, unit="u", formula="f", status="maybe")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        Finding(id="f", title="t", detail="d", direction="up", confidence="high")  # type: ignore[arg-type]


async def test_agent_runs_with_template_when_no_llm() -> None:
    out = await ExampleAgent().run(ExampleInput(security=SECURITY, closes=[100.0, 101.5]))
    assert out.status == "completed" and out.llm_used is False
    assert out.summary_text == "The last close in the data is 101.5."
    assert out.metric("last_close").value == 101.5  # type: ignore[union-attr]
    assert out.duration_ms is not None and out.observations == 2


async def test_agent_failure_is_captured_not_raised() -> None:
    out = await ExampleAgent().run(ExampleInput(security=SECURITY, closes=[]))
    assert out.status == "failed"
    assert out.error == "ValueError: no closes"
    assert out.warnings == ["Agent failed: ValueError: no closes"]
    assert out.metrics == [] and isinstance(out, ExampleOutput)


@pytest.fixture
def registered() -> Iterator[None]:
    register_agent(ExampleAgent)
    yield
    unregister_agent("example")


def test_registry_describe(registered: None) -> None:
    [info] = [a for a in list_agents() if a["name"] == "example"]
    assert info["version"] == "0.0.1"
    assert "closes" in info["input_schema"]["properties"]
    assert "observations" in info["output_schema"]["properties"]
    with pytest.raises(ValueError):

        class Clash(ExampleAgent):
            pass

        register_agent(Clash)


def test_registry_starts_empty() -> None:
    assert "example" not in AGENT_REGISTRY
