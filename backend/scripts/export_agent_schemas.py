"""Write the JSON Schema of every agent's input and output model to docs/schemas/.

These files are the agents' published contracts. The contract tests fail when a model
changes without the schema files being regenerated:

    python -m scripts.export_agent_schemas
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel

from app.agents.fundamental.schemas import FundamentalInput, FundamentalOutput
from app.agents.news_sentiment.schemas import NewsSentimentInput, NewsSentimentOutput
from app.agents.risk.schemas import RiskInput, RiskOutput
from app.agents.technical.schemas import TechnicalInput, TechnicalOutput
from app.reports.summary import ReportSummary
from app.supervisor.consolidate import ConsolidatedResearch

SCHEMA_DIR = Path(__file__).resolve().parents[2] / "docs" / "schemas"
DRAFT = "https://json-schema.org/draft/2020-12/schema"

CONTRACTS: dict[str, tuple[type[BaseModel], type[BaseModel]]] = {
    "fundamental": (FundamentalInput, FundamentalOutput),
    "technical": (TechnicalInput, TechnicalOutput),
    "news_sentiment": (NewsSentimentInput, NewsSentimentOutput),
    "risk": (RiskInput, RiskOutput),
}
# Not agents: the Supervisor's hand-off to the report module, and the summary written from it.
DOCUMENTS: dict[str, type[BaseModel]] = {
    "consolidated_research": ConsolidatedResearch,
    "report_summary": ReportSummary,
}


def schema_for(model: type[BaseModel]) -> dict[str, object]:
    # mode="serialization": the shape of the JSON an agent emits (model_dump(mode="json")).
    return {"$schema": DRAFT, **model.model_json_schema(mode="serialization")}


def _render(model: type[BaseModel]) -> str:
    return json.dumps(schema_for(model), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def rendered() -> dict[str, str]:
    out: dict[str, str] = {}
    for agent, (inp, outp) in CONTRACTS.items():
        out[f"{agent}.input.schema.json"] = _render(inp)
        out[f"{agent}.output.schema.json"] = _render(outp)
    for name, model in DOCUMENTS.items():
        out[f"{name}.schema.json"] = _render(model)
    return out


def main() -> None:
    SCHEMA_DIR.mkdir(parents=True, exist_ok=True)
    for name, text in rendered().items():
        (SCHEMA_DIR / name).write_text(text, encoding="utf-8")
        print(f"wrote docs/schemas/{name}")


if __name__ == "__main__":
    main()
