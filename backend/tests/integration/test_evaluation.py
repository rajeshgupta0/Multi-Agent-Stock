"""Link check, support check, evaluation metrics and the admin page's endpoint."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.models.user_data import ResearchReport, SourceDocument
from app.reports.models import ResearchReportDoc
from app.reports.support_check import LABEL, check_support, sample_facts
from app.services.evaluation import compute, cost_metrics, timing
from app.services.link_check import check_task_links, check_urls
from tests.helpers import assert_error
from tests.integration.test_hardening import override_settings  # noqa: F401 (fixture)
from tests.llm_helpers import fake_llm, untrusted_payload
from tests.research_fixtures import *  # noqa: F403 (fixtures)
from tests.research_fixtures import FakeAgent, agent_set, raises, start
from tests.unit.test_report_traceability import build, outputs, research

pytestmark = pytest.mark.usefixtures("listings")


def web(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True)


async def test_link_statuses() -> None:
    def site(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/no-head":
            return httpx.Response(405 if request.method == "HEAD" else 200)
        if path == "/slow":
            raise httpx.ReadTimeout("slow")
        if path == "/dead":
            raise httpx.ConnectError("refused")
        if path == "/moved":
            return httpx.Response(301, headers={"Location": "https://a.test/ok"})
        return httpx.Response({"/gone": 404, "/robots": 403}.get(path, 200))

    paths = ("ok", "no-head", "slow", "dead", "moved", "gone", "robots")
    urls = [f"https://a.test/{p}" for p in paths] + ["ftp://a.test/x"]
    got = await check_urls(urls, client=web(site), delay=0)
    assert [got[u] for u in urls] == [
        "ok",
        "ok",
        "broken:timeout",
        "broken:ConnectError",
        "ok",
        "broken:HTTP 404",
        "blocked",
        "broken:unsupported address",
    ]


async def test_link_results_are_stored_and_reach_the_metrics(
    client: AsyncClient, headers: dict[str, str], db_session: AsyncSession
) -> None:
    task_id = uuid.UUID((await start(client, headers))["task_id"])
    before = await compute(db_session, get_settings(), [task_id])
    assert before.links_unchecked > 0 and before.links_open.value is None
    results = await check_task_links(
        db_session, task_id, client=web(lambda _r: httpx.Response(200)), delay=0
    )
    rows = (
        await db_session.scalars(
            select(SourceDocument)
            .where(SourceDocument.task_id == task_id, SourceDocument.url.is_not(None))
            .execution_options(populate_existing=True)
        )
    ).all()
    assert rows and all(r.url_check_status == "ok" and r.url_checked_at for r in rows)
    after = await compute(db_session, get_settings(), [task_id])
    assert after.links_open.value == 1.0 and after.links_open.total == len(results)
    assert after.links_unchecked == 0


async def test_metrics_count_failed_agents_and_real_coverage(
    client: AsyncClient, headers: dict[str, str], db_session: AsyncSession, deps: Any
) -> None:
    deps.agents_factory = agent_set(technical=FakeAgent("technical", raises))
    task_id = uuid.UUID((await start(client, headers))["task_id"])
    m = await compute(db_session, get_settings(), [task_id])
    assert m.tasks_by_status == {"partial": 1}
    assert (m.agent_completion.part, m.agent_completion.total) == (3, 4)
    technical = next(a for a in m.agents if a.agent == "technical")
    assert technical.completion.value == 0.0
    report = (
        await db_session.scalars(select(ResearchReport).where(ResearchReport.task_id == task_id))
    ).one()
    assert m.report_completeness == report.completeness and m.reports == 1


async def test_admin_metrics_is_admin_only(
    client: AsyncClient,
    headers: dict[str, str],
    override_settings: Callable[..., Settings],  # noqa: F811
) -> None:
    url = "/api/v1/admin/metrics"
    assert_error(await client.get(url), 401, "UNAUTHORIZED")
    assert_error(await client.get(url, headers=headers), 404, "NOT_FOUND")
    override_settings(ADMIN_EMAILS="alice@example.com")
    r = await client.get(url, headers=headers)
    assert r.status_code == 200 and r.json()["agent_completion"]["value"] is None  # no tasks yet
    assert "@" not in r.text  # no user data


def test_cost_uses_only_configured_prices() -> None:
    base = get_settings()
    usage = [{"input_tokens": 1_000_000, "output_tokens": 100_000}, {}]
    unset = base.model_copy(
        update={"LLM_INPUT_PRICE_PER_MTOK": None, "LLM_OUTPUT_PRICE_PER_MTOK": None}
    )
    assert cost_metrics(usage, unset).cost_usd_per_task is None
    priced = base.model_copy(
        update={"LLM_INPUT_PRICE_PER_MTOK": 2.0, "LLM_OUTPUT_PRICE_PER_MTOK": 10.0}
    )
    assert cost_metrics(usage, priced).cost_usd_per_task == pytest.approx(1.5)  # (2 + 1) / 2
    assert cost_metrics([{}], unset).cost_usd_per_task == 0.0
    assert timing([]).median_seconds is None and timing([1, 2, 3]).median_seconds == 2


async def report_doc() -> ResearchReportDoc:
    return (await build(research(outputs()))).document


async def test_support_check_counts_the_answers() -> None:
    pairs = sample_facts(await report_doc())
    assert pairs

    def answer(_system: str, user: str) -> dict[str, Any]:
        items = untrusted_payload(user)["items"]
        return {"answers": [{"id": i["id"], "verdict": "yes"} for i in items]}

    llm, _ = fake_llm(answer)
    r = await check_support(pairs, llm)
    assert r.judged == len(pairs) and r.supported_share == 1.0 and r.note == LABEL


async def test_support_check_without_an_llm_reports_nothing() -> None:
    r = await check_support([("a", "b")], None)
    assert r.judged == 0 and r.supported_share is None and "Not run" in r.note


async def test_every_news_item_has_a_date_or_says_so() -> None:
    doc = await report_doc()
    news = doc.section("news_and_sentiment").news
    assert news
    for item in news:
        assert item.url.startswith("http")
        assert item.published_at is not None or "publication date" in doc.model_dump_json()
