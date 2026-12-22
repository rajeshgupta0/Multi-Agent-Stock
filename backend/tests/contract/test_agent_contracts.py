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

from app.agents.fundamental.agent import FundamentalAgent
from app.agents.fundamental.schemas import FundamentalInput
from app.agents.news_sentiment.agent import NewsSentimentAgent
from app.agents.risk.agent import RiskAgent
from app.reports.summary import write_summary
from app.supervisor.consolidate import ConsolidatedResearch, consolidate
from app.supervisor.progress import AGENT_STAGE
from app.supervisor.validation import validate_agent_output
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


def hand_off(outputs: dict[str, Any]) -> ConsolidatedResearch:
    """Validate each output as the Supervisor does, then consolidate."""
    results: dict[str, Any] = {}
    for agent, name in AGENT_STAGE.items():
        if name in outputs:
            checked = validate_agent_output(agent, outputs[name])
            assert checked.valid, (agent, checked.issues)
            assert checked.model is not None
            results[f"{agent}_result"] = checked.model.model_dump(mode="json")
    state: Any = {
        "task_id": "t-1",
        "company_name": "Example Co",
        "ticker": "INFY",
        "market": "NSE",
        "analysis_period": "1Y",
        "agent_status": {
            a: "completed" if n in outputs else "skipped" for a, n in AGENT_STAGE.items()
        },
        **results,
    }
    return consolidate(state)


@pytest.mark.parametrize("agent", list(RUNS))
async def test_supervisor_accepts_each_agent_output(agent: str) -> None:
    doc = hand_off({agent: await RUNS[agent]()})
    assert_valid("consolidated_research.schema.json", doc)
    summary = assert_valid("report_summary.schema.json", await write_summary(doc, None))
    assert summary["coverage"]["succeeded"] == [agent] and summary["coverage"]["ratio"] == 1.0


async def test_supervisor_accepts_all_outputs_together() -> None:
    doc = hand_off({name: await make() for name, make in RUNS.items()})
    assert_valid("consolidated_research.schema.json", doc)
    assert doc.overall_status == "completed"
    summary = assert_valid("report_summary.schema.json", await write_summary(doc, None))
    assert sorted(summary["coverage"]["succeeded"]) == sorted(RUNS)


def test_schema_dir_is_docs_schemas() -> None:
    assert Path(__file__).resolve().parents[3] / "docs" / "schemas" == SCHEMA_DIR
