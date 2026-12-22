"""LIVE end-to-end check with REAL provider data (network). Skipped unless LIVE_TESTS=1:

    LIVE_TESTS=1 python -m pytest tests/integration/test_live_research.py -s

Runs one full research task for Infosys (NSE) and one for Apple (NASDAQ), as the Module 7
document requires, against the test database."""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.news_sentiment.finbert import get_finbert
from app.core.markets import Exchange
from app.llm.client import get_llm_client
from app.models.user import User
from app.providers.news.registry import get_news_sources
from app.providers.registry import get_provider_registry
from app.services import research_service, search_service
from app.supervisor.consolidate import ConsolidatedResearch
from app.supervisor.service import ResearchDeps, run_research
from app.supervisor.validation import validate_agent_output
from tests.research_fixtures import session_factory  # noqa: F401 (fixture)

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("LIVE_TESTS") != "1", reason="set LIVE_TESTS=1 to run"),
    pytest.mark.usefixtures("listings"),
]


@pytest.mark.parametrize(
    ("ticker", "market", "currency"), [("INFY", "NSE", "INR"), ("AAPL", "NASDAQ", "USD")]
)
async def test_live_research(
    db_session: AsyncSession,
    session_factory: Any,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
    ticker: str,
    market: str,
    currency: str,
) -> None:
    deps = ResearchDeps(
        session_factory=session_factory,
        registry=get_provider_registry(),
        news_sources=get_news_sources(),
        scorer=get_finbert(),
        llm_factory=get_llm_client,
        now=lambda: datetime.now(UTC),
    )
    user = User(email=f"{uuid.uuid4().hex}@example.com", password_hash="x", full_name="Live")
    db_session.add(user)
    await db_session.commit()
    security = await search_service.get_security(db_session, ticker, Exchange(market))
    assert security is not None
    task, _ = await research_service.create_task(db_session, user.user_id, security, "1Y", None)
    await run_research(task.task_id, deps)
    await db_session.refresh(task)
    snapshot = await research_service.status_snapshot(db_session, user.user_id, task.task_id)
    assert snapshot is not None and task.supervisor_output is not None
    doc = ConsolidatedResearch.model_validate(task.supervisor_output)
    outputs = doc.outputs()

    with capsys.disabled():
        print(f"\n\n{doc.company} ({ticker}, {market}, {currency}): {doc.overall_status}")
        print("| Agent | Status | Retries | Duration | Metrics | Findings | Data gaps |")
        print("| --- | --- | --- | --- | --- | --- | --- |")
        agents: Any = snapshot[1]["agents"]
        for a in agents:
            out = outputs.get(a["name"])
            counts = [len(out.metrics), len(out.findings), len(out.data_gaps)] if out else ["-"] * 3
            cells = [a["name"], a["status"], a["retry_count"], f"{a['duration_ms']} ms", *counts]
            print("| " + " | ".join(str(c) for c in cells) + " |")
        print(f"conflicts: {len(doc.conflicts)}; sources: {len(doc.provenance)}")
        for w in doc.warnings:
            print(f"warning: {w}")

    assert set(doc.agent_status) == {"fundamental", "technical", "news", "risk"}
    assert "skipped" not in doc.agent_status.values()
    assert doc.overall_status in ("completed", "partial")
    assert {"fundamental", "technical", "risk"} <= set(outputs)
    for agent, out in outputs.items():
        checked = validate_agent_output(agent, out)
        assert checked.valid, (agent, checked.issues)
        assert (out.security.symbol, out.security.currency) == (ticker, currency)
    assert doc.currency == currency
    assert doc.technical is not None
    close = next(m for m in doc.technical.metrics if m.name == "close")
    assert close.unit == currency and close.value is not None
    assert doc.provenance and all(p.retrieved_at for p in doc.provenance)
