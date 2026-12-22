"""Report endpoints: formats, caching per (task, format), ownership and not-ready tasks."""

from __future__ import annotations

import json
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user_data import ReportRow
from app.reports import render
from tests.helpers import assert_error, auth_header, register_and_login
from tests.research_fixtures import *  # noqa: F403 (fixtures)
from tests.research_fixtures import start

pytestmark = pytest.mark.usefixtures("listings")


async def finished(client: AsyncClient, headers: dict[str, str]) -> str:
    accepted = await start(client, headers)
    return str(accepted["task_id"])


async def test_html_md_json_reports_are_generated_and_cached(
    client: AsyncClient, headers: dict[str, str], db_session: AsyncSession
) -> None:
    task_id = await finished(client, headers)
    url = f"/api/v1/research/{task_id}/report"

    html = await client.get(url, headers=headers)
    assert html.status_code == 200
    assert html.headers["content-type"].startswith("text/html")
    assert html.headers["content-disposition"].startswith("inline")
    body = html.text
    for title in (
        "Executive Summary",
        "Company Profile",
        "Fundamental Analysis",
        "Technical Analysis",
        "News &amp; Sentiment",
        "Risk Assessment",
        "Data Quality &amp; Limitations",
        "Sources &amp; Methodology",
        "Disclaimer",
    ):
        assert title in body
    assert "For research and educational purposes only. Not investment advice." in body

    md = await client.get(url, params={"format": "md"}, headers=headers)
    assert md.status_code == 200 and md.headers["content-type"].startswith("text/markdown")
    assert md.headers["content-disposition"].startswith("attachment")
    assert md.text.startswith("# ")

    raw = await client.get(url, params={"format": "json"}, headers=headers)
    doc: dict[str, Any] = json.loads(raw.text)
    assert {"report", "outputs"} <= set(doc)
    assert set(doc["outputs"]) == {"consolidated_research", "summary"}
    assert doc["outputs"]["consolidated_research"]["overall_status"] == "completed"

    again = await client.get(url, headers=headers)
    assert again.content == html.content  # served from the cache
    count = await db_session.scalar(select(func.count()).select_from(ReportRow))
    assert count == 3

    listing = await client.get("/api/v1/reports", headers=headers)
    assert listing.status_code == 200
    items = listing.json()["items"]
    assert {i["format"] for i in items} == {"html", "md", "json"}
    assert all(i["task_id"] == task_id and i["size"] > 0 for i in items)
    assert items[0]["security"]["symbol"] == "INFY"


async def test_pdf_unavailable_is_a_clear_error(
    client: AsyncClient, headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    task_id = await finished(client, headers)
    monkeypatch.setattr(
        render, "pdf_available", lambda: "WeasyPrint is not available on this server (OSError)"
    )
    res = await client.get(
        f"/api/v1/research/{task_id}/report", params={"format": "pdf"}, headers=headers
    )
    assert_error(res, 503, "PDF_UNAVAILABLE")


async def test_pdf_is_rendered_from_the_html(
    client: AsyncClient, headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    task_id = await finished(client, headers)
    seen: list[str] = []

    def fake_pdf(report: Any) -> bytes:
        seen.append(render.to_html(report))
        return b"%PDF-1.7 test"

    monkeypatch.setattr("app.reports.service.to_pdf", fake_pdf)
    res = await client.get(
        f"/api/v1/research/{task_id}/report", params={"format": "pdf"}, headers=headers
    )
    assert res.status_code == 200
    assert res.headers["content-type"] == "application/pdf"
    assert res.content.startswith(b"%PDF")
    assert seen and "Executive Summary" in seen[0]


async def test_invalid_format_and_unfinished_task(
    client: AsyncClient, headers: dict[str, str], queue: Any
) -> None:
    task_id = await finished(client, headers)
    bad = await client.get(
        f"/api/v1/research/{task_id}/report", params={"format": "docx"}, headers=headers
    )
    assert_error(bad, 422, "VALIDATION_ERROR")

    queue.deps = None  # leave the next task queued
    accepted = await start(client, headers, period="3Y")
    res = await client.get(f"/api/v1/research/{accepted['task_id']}/report", headers=headers)
    assert_error(res, 409, "REPORT_NOT_READY")


async def test_user_b_cannot_read_or_list_user_a_reports(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    task_id = await finished(client, headers)
    assert (
        await client.get(f"/api/v1/research/{task_id}/report", headers=headers)
    ).status_code == 200

    tokens_b = await register_and_login(client, "b-reports@example.com")
    headers_b = auth_header(tokens_b)
    for fmt in ("html", "pdf", "md", "json"):
        res = await client.get(
            f"/api/v1/research/{task_id}/report", params={"format": fmt}, headers=headers_b
        )
        assert_error(res, 404, "NOT_FOUND")
    assert (await client.get("/api/v1/reports", headers=headers_b)).json()["items"] == []
    anon = await client.get(f"/api/v1/research/{task_id}/report")
    assert anon.status_code == 401
