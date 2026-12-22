"""Research orchestration: POST /research, background execution, progress, SSE, idempotency,
re-run and user isolation. The market-data provider is the SYNTHETIC fixture provider, news
sources are mocked, FinBERT is faked and there is no LLM key. No network.

Tasks run through FastAPI BackgroundTasks, with sessions that share the test transaction so
everything is rolled back afterwards."""

from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user_data import AgentRun, ResearchTask
from app.supervisor.service import ResearchDeps
from app.supervisor.state import SupervisorSettings
from tests.fake_providers import FakeProvider
from tests.helpers import assert_error, auth_header, register_and_login
from tests.research_fixtures import *  # noqa: F403 (fixtures)
from tests.research_fixtures import (
    START,
    FakeAgent,
    InlineQueue,
    agent_set,
    detail,
    news_ok,
    raises,
    start,
)

pytestmark = pytest.mark.usefixtures("listings")


# ------------------------------------------------------------------ orchestration


async def test_full_run_completes_with_synthesis_and_audit(
    client: AsyncClient, headers: dict[str, str], db_session: AsyncSession
) -> None:
    accepted = await start(client, headers)
    assert accepted["existing"] is False
    assert accepted["events_url"].endswith("/events")
    task = await detail(client, headers, accepted["task_id"])

    assert task["status"] == "completed", task["error"]
    stages = task["progress"]["stages"]
    assert [
        stages[s]["status"]
        for s in ("data", "fundamental", "technical", "news_sentiment", "synthesis")
    ] == ["completed"] * 5
    assert stages["risk"]["status"] in ("completed", "partial")  # agent-level gaps are fine
    assert all(stages[s]["duration_ms"] is not None for s in stages)
    assert set(task["agent_outputs"]) == {"fundamental", "technical", "news_sentiment", "risk"}
    assert task["coverage"] == {
        "succeeded": ["fundamental", "technical", "news_sentiment", "risk"],
        "failed": [],
        "ratio": 1.0,
    }

    doc = task["supervisor_output"]
    assert doc["overall_status"] == "completed" and doc["currency"] == "INR"
    assert set(doc["agent_status"].values()) == {"completed"}
    assert doc["company_profile"]["sector"] == "Technology"
    assert "executive_summary" not in doc  # written by the report module
    assert task["progress"]["agent_status"]["news"] == "completed"
    assert task["progress"]["stage"] == "completed"
    assert task["data_snapshot_ids"]["prices"]["bars"] > 0

    runs = (
        (
            await db_session.execute(
                select(AgentRun).where(AgentRun.task_id == uuid.UUID(accepted["task_id"]))
            )
        )
        .scalars()
        .all()
    )
    assert sorted(r.agent_name for r in runs) == [
        "fundamental",
        "news_sentiment",
        "risk",
        "technical",
    ]
    assert {r["agent_name"] for r in task["agent_runs"]} == {r.agent_name for r in runs}


@pytest.mark.parametrize(
    "agents_factory",
    [agent_set(technical=FakeAgent("technical", raises))],
)
async def test_one_failing_agent_makes_the_task_partial(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    task = await detail(client, headers, (await start(client, headers))["task_id"])
    assert task["status"] == "partial"
    assert "Technical" in task["error"] and "provider exploded" in task["error"]
    assert task["progress"]["stages"]["technical"]["status"] == "unavailable"
    assert task["progress"]["stages"]["risk"]["status"] in ("completed", "partial")
    assert task["coverage"]["failed"] == ["technical"]
    doc = task["supervisor_output"]
    assert doc["overall_status"] == "partial" and doc["technical"] is None
    assert doc["unavailable_sections"][0]["agent"] == "technical"
    # the Risk agent was told the technical agent failed
    assert "technical" in task["agent_outputs"]["risk"]["agent_statuses"]
    assert task["agent_outputs"]["risk"]["agent_statuses"]["technical"] == "failed"


@pytest.mark.parametrize(
    "agents_factory",
    [
        agent_set(
            news=FakeAgent("news_sentiment", news_ok, sleep=10),
            risk=FakeAgent("risk", raises),
        )
    ],
)
async def test_agent_timeout_is_recorded_and_does_not_fail_the_task(
    client: AsyncClient, headers: dict[str, str], deps: ResearchDeps
) -> None:
    deps.settings = SupervisorSettings(agent_timeout_seconds=0.05, backoff_seconds=())
    task = await detail(client, headers, (await start(client, headers))["task_id"])
    assert task["status"] == "partial"
    assert task["progress"]["stages"]["news_sentiment"]["status"] == "unavailable"
    assert "timed out" in task["error"]
    # three attempts, each recorded
    news = [r for r in task["agent_runs"] if r["agent_name"] == "news_sentiment"]
    assert [r["status"] for r in news] == ["timeout"] * 3
    assert task["progress"]["retry_count"]["news"] == 2


@pytest.mark.parametrize(
    "agents_factory",
    [
        agent_set(
            fundamental=FakeAgent("fundamental", raises),
            technical=FakeAgent("technical", raises),
            news=FakeAgent("news_sentiment", raises),
            risk=FakeAgent("risk", raises),
        )
    ],
)
async def test_all_agents_failing_fails_the_task(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    task = await detail(client, headers, (await start(client, headers))["task_id"])
    assert task["status"] == "failed"
    assert task["error"].startswith("No agent produced results")


async def test_summary_is_written_by_the_report_module_and_stored(
    client: AsyncClient, headers: dict[str, str], db_session: AsyncSession
) -> None:
    task_id = (await start(client, headers))["task_id"]
    resp = await client.get(f"/api/v1/research/{task_id}/summary", headers=headers)
    assert resp.status_code == 200, resp.text
    summary = resp.json()
    themes = {t["theme"]: t for t in summary["themes"]}
    assert list(themes) == ["financial_health", "price_trend_momentum", "news_events", "risk"]
    roe = themes["financial_health"]["findings"][0]
    # every evidence link is kept, with the stored metric value attached
    assert {(e["kind"], e["ref"], e["value"]) for e in roe["evidence"]} == {
        ("metric", "roe", 21.5),
        ("url", "https://fixture.test/INFY", None),
    }
    assert summary["summary_method"] == "template"
    assert "not predictions" in summary["executive_summary"]
    again = await client.get(f"/api/v1/research/{task_id}/summary", headers=headers)
    assert again.json() == summary  # stored, not rewritten


async def test_summary_needs_a_finished_task_and_its_owner(
    client: AsyncClient, headers: dict[str, str], queue: InlineQueue
) -> None:
    done = (await start(client, headers))["task_id"]
    queue.deps = None
    queued = (await start(client, headers, period="3Y"))["task_id"]
    url = "/api/v1/research/{}/summary"
    assert_error(await client.get(url.format(queued), headers=headers), 409, "REPORT_NOT_READY")
    b = auth_header(await register_and_login(client, "bob@example.com"))
    assert_error(await client.get(url.format(done), headers=b), 404, "NOT_FOUND")
    assert_error(await client.get(url.format(done)), 401, "UNAUTHORIZED")


async def test_no_prices_and_no_statements_fails_at_the_data_stage(
    client: AsyncClient, headers: dict[str, str], fake_provider: FakeProvider
) -> None:
    fake_provider.prices = None
    task = await detail(client, headers, (await start(client, headers))["task_id"])
    assert task["status"] == "failed"
    assert task["error"] == "No usable price data and no financial statements for this security."
    stages = task["progress"]["stages"]
    assert stages["data"]["status"] == "failed"
    assert all(
        stages[s]["status"] == "skipped" for s in ("fundamental", "technical", "risk", "synthesis")
    )


async def test_requested_agent_subset(client: AsyncClient, headers: dict[str, str]) -> None:
    task = await detail(
        client,
        headers,
        (await start(client, headers, agents=["technical", "technical"]))["task_id"],
    )
    assert task["requested_agents"] == ["technical"]
    assert task["status"] == "completed"
    stages = task["progress"]["stages"]
    assert stages["fundamental"]["status"] == "skipped"
    assert stages["risk"]["status"] == "skipped"
    assert set(task["agent_outputs"]) == {"technical"}


async def test_validation_errors(client: AsyncClient, headers: dict[str, str]) -> None:
    bad = await client.post(
        "/api/v1/research", json={**START, "symbol": "INFY;DROP"}, headers=headers
    )
    assert_error(bad, 422, "VALIDATION_ERROR")
    bad = await client.post("/api/v1/research", json={**START, "agents": []}, headers=headers)
    assert_error(bad, 422, "VALIDATION_ERROR")
    missing = await client.post(
        "/api/v1/research", json={**START, "symbol": "NOPE"}, headers=headers
    )
    assert_error(missing, 404, "SECURITY_NOT_FOUND")


# ------------------------------------------------------------------ idempotency and re-run


async def test_same_request_while_running_returns_the_running_task(
    client: AsyncClient, headers: dict[str, str], queue: InlineQueue
) -> None:
    queue.deps = None  # leave tasks queued
    first = await start(client, headers)
    again = await start(client, headers)
    assert again["task_id"] == first["task_id"] and again["existing"] is True
    other_period = await start(client, headers, period="3Y")
    assert other_period["task_id"] != first["task_id"]
    assert len(queue.submitted) == 2  # the duplicate was not queued twice


async def test_finished_task_does_not_block_a_new_one(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    first = await start(client, headers)
    assert (await detail(client, headers, first["task_id"]))["status"] == "completed"
    second = await start(client, headers)
    assert second["task_id"] != first["task_id"] and second["existing"] is False


async def test_rerun_creates_a_new_task_and_history_keeps_both(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    first = await start(client, headers, agents=["technical"])
    resp = await client.post(f"/api/v1/research/{first['task_id']}/rerun", headers=headers)
    assert resp.status_code == 202, resp.text
    rerun = resp.json()
    assert rerun["task_id"] != first["task_id"]
    task = await detail(client, headers, rerun["task_id"])
    assert task["rerun_of"] == first["task_id"]
    assert task["requested_agents"] == ["technical"] and task["status"] == "completed"
    history = (await client.get("/api/v1/research", headers=headers)).json()
    assert {i["task_id"] for i in history["items"]} == {first["task_id"], rerun["task_id"]}
    assert all(i["coverage"]["ratio"] == 1.0 for i in history["items"])


# ------------------------------------------------------------------ SSE


def parse_sse(text: str) -> list[tuple[str, str]]:
    events = []
    for block in text.split("\n\n"):
        fields = dict(
            line.split(": ", 1)
            for line in block.splitlines()
            if ": " in line and not line.startswith(":")
        )
        if "event" in fields:
            events.append((fields["event"], fields["data"]))
    return events


async def test_event_stream_with_stream_token(client: AsyncClient, headers: dict[str, str]) -> None:
    task_id = (await start(client, headers))["task_id"]
    token = (await client.post(f"/api/v1/research/{task_id}/events-token", headers=headers)).json()
    assert token["expires_in"] == 120
    resp = await client.get(f"/api/v1/research/{task_id}/events", params={"token": token["token"]})
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(resp.text)
    assert [e for e, _ in events] == ["progress", "done"]
    assert '"status": "completed"' in events[-1][1]

    with_header = await client.get(f"/api/v1/research/{task_id}/events", headers=headers)
    assert [e for e, _ in parse_sse(with_header.text)] == ["progress", "done"]


async def test_event_stream_requires_auth(client: AsyncClient, headers: dict[str, str]) -> None:
    task_id = (await start(client, headers))["task_id"]
    assert_error(await client.get(f"/api/v1/research/{task_id}/events"), 401, "UNAUTHORIZED")
    assert_error(
        await client.get(f"/api/v1/research/{task_id}/events", params={"token": "garbage"}),
        401,
        "UNAUTHORIZED",
    )


# ------------------------------------------------------------------ isolation


async def test_user_b_cannot_read_or_stream_user_a_task(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    task_id = (await start(client, headers))["task_id"]
    token_a = (
        await client.post(f"/api/v1/research/{task_id}/events-token", headers=headers)
    ).json()["token"]

    b = auth_header(await register_and_login(client, "bob@example.com"))
    assert_error(await client.get(f"/api/v1/research/{task_id}", headers=b), 404, "NOT_FOUND")
    assert_error(
        await client.get(f"/api/v1/research/{task_id}/events", headers=b), 404, "NOT_FOUND"
    )
    assert_error(
        await client.post(f"/api/v1/research/{task_id}/events-token", headers=b), 404, "NOT_FOUND"
    )
    assert_error(
        await client.post(f"/api/v1/research/{task_id}/rerun", headers=b), 404, "NOT_FOUND"
    )
    assert (await client.get("/api/v1/research", headers=b)).json()["total"] == 0

    # A stream token is bound to its task: it does not open another task's stream.
    task_b = (await start(client, b))["task_id"]
    assert_error(
        await client.get(f"/api/v1/research/{task_b}/events", params={"token": token_a}),
        401,
        "UNAUTHORIZED",
    )
    # ... and B's own token works for B's task only.
    token_b = (await client.post(f"/api/v1/research/{task_b}/events-token", headers=b)).json()[
        "token"
    ]
    assert_error(
        await client.get(f"/api/v1/research/{task_id}/events", params={"token": token_b}),
        401,
        "UNAUTHORIZED",
    )


async def test_idempotency_is_per_user(
    client: AsyncClient, headers: dict[str, str], queue: InlineQueue
) -> None:
    queue.deps = None
    a = await start(client, headers)
    b = auth_header(await register_and_login(client, "bob@example.com"))
    other = await start(client, b)
    assert other["task_id"] != a["task_id"] and other["existing"] is False


async def test_task_row_is_owned_by_the_requesting_user(
    client: AsyncClient, headers: dict[str, str], db_session: AsyncSession
) -> None:
    task_id = uuid.UUID((await start(client, headers))["task_id"])
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()
    row = (
        await db_session.execute(select(ResearchTask).where(ResearchTask.task_id == task_id))
    ).scalar_one()
    assert str(row.user_id) == me["user"]["user_id"]
