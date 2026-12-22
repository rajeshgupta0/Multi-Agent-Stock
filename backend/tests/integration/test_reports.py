"""Stored reports: the workflow writes them, downloads, regenerate, failures and ownership."""

from __future__ import annotations

import io
import json
import re
import uuid
from typing import Any

import pytest
from httpx import AsyncClient
from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user_data import ResearchReport, SourceDocument
from tests.helpers import assert_error, auth_header, register_and_login
from tests.research_fixtures import *  # noqa: F403 (fixtures)
from tests.research_fixtures import detail, start

pytestmark = pytest.mark.usefixtures("listings")


async def finished(client: AsyncClient, headers: dict[str, str]) -> str:
    return str((await start(client, headers))["task_id"])


async def rows(db: AsyncSession, task_id: str) -> list[ResearchReport]:
    q = select(ResearchReport).where(ResearchReport.task_id == uuid.UUID(task_id))
    return list((await db.execute(q.order_by(ResearchReport.version))).scalars())


@pytest.fixture
def broken_report(monkeypatch: pytest.MonkeyPatch) -> Any:
    def boom(*_: Any) -> Any:
        raise RuntimeError("template error")

    with monkeypatch.context() as m:
        m.setattr("app.reports.service.build_sections", boom)
        yield m


async def test_the_run_stores_report_and_sources(
    client: AsyncClient, headers: dict[str, str], db_session: AsyncSession
) -> None:
    task_id = await finished(client, headers)
    [row] = await rows(db_session, task_id)
    assert row.version == 1 and row.status in ("generated", "partial")
    assert row.report_json and row.markdown and row.pdf
    assert row.completeness is not None and 0 < row.completeness < 1  # the fakes have gaps
    assert row.citation_coverage is not None
    task = await detail(client, headers, task_id)
    assert task["status"] == "completed"
    assert task["report"]["report_id"] == str(row.report_id)
    assert task["progress"]["stages"]["report"]["status"] in ("completed", "partial")
    q = select(SourceDocument).where(SourceDocument.task_id == uuid.UUID(task_id))
    sources = list((await db_session.execute(q)).scalars())
    assert sources and all(s.retrieved_at and s.used_in_sections for s in sources)
    assert {str(s.source_id) for s in sources} == {
        s["source_id"] for s in row.report_json["sources"]
    }


@pytest.mark.parametrize(
    ("fmt", "mime"),
    [("pdf", "application/pdf"), ("md", "text/markdown"), ("json", "application/json")],
)
async def test_download_is_the_stored_file_with_a_clear_name(
    client: AsyncClient, headers: dict[str, str], db_session: AsyncSession, fmt: str, mime: str
) -> None:
    task_id = await finished(client, headers)
    url = f"/api/v1/research/{task_id}/report"
    res = await client.get(url, params={"format": fmt}, headers=headers)
    assert res.status_code == 200 and res.headers["content-type"].startswith(mime)
    name = res.headers["content-disposition"]
    assert re.search(rf'attachment; filename="INFY_NSE_\d{{4}}-\d\d-\d\d_report\.{fmt}"', name)
    [row] = await rows(db_session, task_id)
    if fmt == "pdf":
        assert res.content == row.pdf
        text = PdfReader(io.BytesIO(res.content)).pages[0].extract_text()
        assert "Infosys Limited" in text
    elif fmt == "md":
        assert res.text == row.markdown
    else:
        assert json.loads(res.text) == row.report_json


async def test_regenerate_adds_a_version_and_keeps_the_results(
    client: AsyncClient, headers: dict[str, str], db_session: AsyncSession
) -> None:
    task_id = await finished(client, headers)
    before = await detail(client, headers, task_id)
    res = await client.post(f"/api/v1/research/{task_id}/report/regenerate", headers=headers)
    assert res.status_code == 201 and res.json()["version"] == 2
    after = await detail(client, headers, task_id)
    assert after["agent_outputs"] == before["agent_outputs"]
    assert after["supervisor_output"] == before["supervisor_output"]
    assert [r.version for r in await rows(db_session, task_id)] == [1, 2]
    [listed] = (await client.get("/api/v1/reports", headers=headers)).json()["items"]
    assert listed["version"] == 2 and listed["security"]["symbol"] == "INFY"


async def test_failed_report_keeps_results_and_can_be_regenerated(
    client: AsyncClient, headers: dict[str, str], broken_report: Any
) -> None:
    task_id = await finished(client, headers)
    task = await detail(client, headers, task_id)
    assert task["status"] == "partial"  # never "completed" without a report
    assert "The report could not be generated" in task["error"]
    assert "template error" not in json.dumps(task)
    assert set(task["agent_outputs"]) == {"fundamental", "technical", "news_sentiment", "risk"}
    assert task["report"]["status"] == "failed"
    summary = await client.get(f"/api/v1/research/{task_id}/summary", headers=headers)
    assert summary.status_code == 200
    again = await client.post(f"/api/v1/research/{task_id}/report/regenerate", headers=headers)
    assert_error(again, 500, "REPORT_FAILED")

    broken_report.undo()
    fixed = await client.post(f"/api/v1/research/{task_id}/report/regenerate", headers=headers)
    assert fixed.status_code == 201 and fixed.json()["version"] == 3
    task = await detail(client, headers, task_id)
    assert (task["status"], task["error"]) == ("completed", None)


async def test_missing_pdf_is_a_clear_error(
    client: AsyncClient, headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_: Any) -> bytes:
        raise RuntimeError("x")

    monkeypatch.setattr("app.reports.service.to_pdf", boom)
    task_id = await finished(client, headers)
    url = f"/api/v1/research/{task_id}/report"
    assert_error(
        await client.get(url, params={"format": "pdf"}, headers=headers), 503, "PDF_UNAVAILABLE"
    )
    assert (await client.get(url, params={"format": "md"}, headers=headers)).status_code == 200


async def test_invalid_format_and_unfinished_task(
    client: AsyncClient, headers: dict[str, str], queue: Any
) -> None:
    task_id = await finished(client, headers)
    url = f"/api/v1/research/{task_id}/report"
    assert_error(
        await client.get(url, params={"format": "docx"}, headers=headers), 422, "VALIDATION_ERROR"
    )
    queue.deps = None  # leave the next task queued
    waiting = (await start(client, headers, period="3Y"))["task_id"]
    for call in (
        client.get(f"/api/v1/research/{waiting}/report", headers=headers),
        client.post(f"/api/v1/research/{waiting}/report/regenerate", headers=headers),
    ):
        assert_error(await call, 409, "REPORT_NOT_READY")


async def test_viewer_gets_the_structured_report(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    task_id = await finished(client, headers)
    report_id = (await detail(client, headers, task_id))["report"]["report_id"]
    body = (await client.get(f"/api/v1/reports/{report_id}", headers=headers)).json()
    assert body["pdf_available"] is True and body["task_id"] == task_id
    assert len(body["report"]["sections"]) == 7
    assert_error(
        await client.get(f"/api/v1/reports/{uuid.uuid4()}", headers=headers), 404, "NOT_FOUND"
    )


async def test_user_b_cannot_reach_user_a_reports(
    client: AsyncClient, headers: dict[str, str], db_session: AsyncSession
) -> None:
    task_id = await finished(client, headers)
    report_id = (await detail(client, headers, task_id))["report"]["report_id"]
    other = auth_header(await register_and_login(client, "b-reports@example.com"))
    base = f"/api/v1/research/{task_id}"
    for fmt in ("pdf", "md", "json"):
        res = await client.get(f"{base}/report", params={"format": fmt}, headers=other)
        assert_error(res, 404, "NOT_FOUND")
    regenerate = await client.post(f"{base}/report/regenerate", headers=other)
    assert_error(regenerate, 404, "NOT_FOUND")
    viewer = await client.get(f"/api/v1/reports/{report_id}", headers=other)
    assert_error(viewer, 404, "NOT_FOUND")
    assert (await client.get("/api/v1/reports", headers=other)).json()["items"] == []
    assert len(await rows(db_session, task_id)) == 1
    assert (await client.get(f"{base}/report")).status_code == 401
    assert (await client.get(f"/api/v1/reports/{report_id}")).status_code == 401
