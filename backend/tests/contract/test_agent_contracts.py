"""Contract tests.

1. docs/schemas/*.schema.json (the published contracts) match the Pydantic models.
2. Real agent outputs (each agent run on test inputs; no network) validate against their
   published JSON Schema, including failed/partial outputs.
3. The Supervisor accepts every agent's output, alone and together, and reports coverage.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from pydantic import BaseModel

from app.agents.common.schemas import SecurityRef
from app.agents.fundamental.agent import FundamentalAgent
from app.agents.fundamental.schemas import FundamentalInput
from app.agents.news_sentiment.agent import NewsSentimentAgent
from app.agents.risk.agent import RiskAgent
from app.agents.supervisor.agent import SupervisorAgent
from app.agents.supervisor.schemas import SupervisorInput
from scripts.export_agent_schemas import SCHEMA_DIR, rendered
from tests.llm_helpers import FakeFinbert
from tests.unit.test_fundamental import fixture_company
from tests.unit.test_news_sentiment import art
from tests.unit.test_news_sentiment import make_input as news_input
from tests.unit.test_risk import risk_input
from tests.unit.test_technical_agent import run as run_technical
from tests.unit.test_technical_agent import walk


def validator(name: str) -> Draft202012Validator:
    schema = json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def assert_valid(name: str, output: BaseModel) -> dict[str, Any]:
    doc: dict[str, Any] = output.model_dump(mode="json")
    errors = sorted(validator(name).iter_errors(doc), key=lambda e: list(e.path))
    assert not errors, [f"{list(e.path)}: {e.message}" for e in errors[:5]]
    # Round trip: what was emitted parses back into the same model.
    assert type(output).model_validate(doc).model_dump(mode="json") == doc
    return doc


# ------------------------------------------------------------------ outputs from real runs


async def fundamental_out() -> Any:
    return await FundamentalAgent(None).run(
        FundamentalInput(**fixture_company(), analysis_period="1Y")
    )


async def technical_out() -> Any:
    return await run_technical(walk(400))


async def news_out() -> Any:
    return await NewsSentimentAgent(None, FakeFinbert()).run(
        news_input(
            [
                art("Infosys wins large contract", description="A five-year deal."),
                art("Infosys shares fall after results", days_ago=3),
            ]
        )
    )


async def risk_out() -> Any:
    return await RiskAgent(None).run(risk_input())


RUNS = {
    "fundamental": fundamental_out,
    "technical": technical_out,
    "news_sentiment": news_out,
    "risk": risk_out,
}


def test_published_schemas_match_the_models() -> None:
    current = rendered()
    for name, text in current.items():
        path = SCHEMA_DIR / name
        assert path.exists(), f"missing {path}; run: python -m scripts.export_agent_schemas"
        assert path.read_text(encoding="utf-8") == text, (
            f"{name} is out of date; run: python -m scripts.export_agent_schemas"
        )
    assert {p.name for p in SCHEMA_DIR.glob("*.schema.json")} == set(current)


@pytest.mark.parametrize("agent", list(RUNS))
async def test_agent_output_validates_against_its_schema(agent: str) -> None:
    output = await RUNS[agent]()
    doc = assert_valid(f"{agent}.output.schema.json", output)
    assert doc["agent_name"] == agent and doc["status"] in {"completed", "partial"}
    assert doc["metrics"] or agent == "news_sentiment"


async def test_failed_outputs_also_satisfy_the_contract() -> None:
    # Too little history: the agents must still emit a schema-valid output with reasons.
    tech = await run_technical(walk(5))
    assert_valid("technical.output.schema.json", tech)
    news = await NewsSentimentAgent(None, FakeFinbert(fail=True)).run(news_input([]))
    assert_valid("news_sentiment.output.schema.json", news)


@pytest.mark.parametrize("agent", list(RUNS))
async def test_supervisor_accepts_each_agent_output(agent: str) -> None:
    output = await RUNS[agent]()
    field = "news" if agent == "news_sentiment" else agent
    sec: SecurityRef = output.security
    inp = SupervisorInput(
        security=sec,
        company_name="Example Co",
        requested_agents=[agent],  # type: ignore[list-item]
        **{field: output},
    )
    # The input contract holds after a JSON round trip (as stored in research_tasks).
    SupervisorInput.model_validate_json(inp.model_dump_json())
    result = await SupervisorAgent(None).run(inp)
    doc = assert_valid("supervisor.output.schema.json", result)
    assert doc["coverage"]["succeeded"] == [agent] and doc["coverage"]["ratio"] == 1.0


async def test_supervisor_accepts_all_outputs_together() -> None:
    outputs = {name: await make() for name, make in RUNS.items()}
    inp = SupervisorInput(
        security=outputs["technical"].security,
        company_name="Example Co",
        fundamental=outputs["fundamental"],
        technical=outputs["technical"],
        news=outputs["news_sentiment"],
        risk=outputs["risk"],
    )
    result = await SupervisorAgent(None).run(inp)
    doc = assert_valid("supervisor.output.schema.json", result)
    assert sorted(doc["coverage"]["succeeded"]) == sorted(RUNS)
    themes = {g["theme"] for g in doc["themes"]}
    assert themes <= {"financial_health", "price_trend_momentum", "news_events", "risk"}


def test_schema_dir_is_docs_schemas() -> None:
    assert Path(__file__).resolve().parents[3] / "docs" / "schemas" == SCHEMA_DIR
