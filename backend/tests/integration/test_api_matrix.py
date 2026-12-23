"""Every API area of the Module 10 document: valid input, invalid input, no sign-in and another
user's resource."""

from __future__ import annotations

from typing import Any

import pytest
import pytest_asyncio
from httpx import AsyncClient

from tests.helpers import DEFAULT_PASSWORD, assert_error, auth_header, register, register_and_login
from tests.research_fixtures import *  # noqa: F403 (fixtures)
from tests.research_fixtures import START, start

pytestmark = pytest.mark.usefixtures("listings")

COMPANY = {"exchange": "NSE", "symbol": "INFY", "period": "1Y"}
MISSING = "00000000-0000-4000-8000-000000000000"


@pytest_asyncio.fixture
async def ids(client: AsyncClient, headers: dict[str, str]) -> dict[str, str]:
    """A finished task of user A (`headers`) with its report and one saved stock."""
    task = await start(client, headers)
    reports = (await client.get("/api/v1/reports", headers=headers)).json()["items"]
    saved = await client.post("/api/v1/watchlist", headers=headers, json=COMPANY_REF)
    return {
        "task": task["task_id"],
        "report": reports[0]["report_id"],
        "item": saved.json()["id"],
    }


COMPANY_REF = {"exchange": "NSE", "symbol": "TCS"}

# area, method, path, valid body, expected status, invalid variant (path or body), its status
AREAS: list[tuple[str, str, str, Any, int, str | None, Any, int]] = [
    ("stock search", "GET", "/securities/search?q=infosys", None, 200, "/securities/search?q=", None, 422),
    ("market data", "GET", "/securities/NSE/INFY/prices?period=1Y", None, 200, "/securities/NSE/INFY/prices?period=7Y", None, 422),
    ("company", "GET", "/securities/NSE/INFY", None, 200, "/securities/LSE/INFY", None, 422),
    ("unknown company", "GET", "/securities/NSE/INFY/profile", None, 200, "/securities/NSE/NOSUCH/profile", None, 404),
    ("start research", "POST", "/research", START, 202, None, {**START, "exchange": "LSE"}, 422),
    ("start research, unknown", "POST", "/research", START, 202, None, {**START, "symbol": "NOSUCH"}, 404),
    ("agent run", "POST", "/agents/technical/run", COMPANY, 200, None, {**COMPANY, "period": "9Y"}, 422),
    ("research task", "GET", "/research/{task}", None, 200, "/research/not-a-uuid", None, 422),
    ("research status", "GET", "/research/{task}/status", None, 200, f"/research/{MISSING}/status", None, 404),
    ("report download", "GET", "/research/{task}/report?format=md", None, 200, "/research/{task}/report?format=docx", None, 422),
    ("report regenerate", "POST", "/research/{task}/report/regenerate", None, 201, f"/research/{MISSING}/report/regenerate", None, 404),
    ("report view", "GET", "/reports/{report}", None, 200, f"/reports/{MISSING}", None, 404),
    ("research history", "GET", "/research?page=1&size=5", None, 200, "/research?page=0", None, 422),
    ("saved stock", "PATCH", "/watchlist/{item}", {"note": "n"}, 200, f"/watchlist/{MISSING}", {"note": "n"}, 404),
]  # fmt: skip


@pytest.mark.parametrize(
    ("method", "path", "body", "ok", "bad_path", "bad_body", "bad"),
    [a[1:] for a in AREAS],
    ids=[a[0] for a in AREAS],
)
async def test_valid_invalid_and_unauthorised(
    client: AsyncClient,
    headers: dict[str, str],
    ids: dict[str, str],
    method: str,
    path: str,
    body: Any,
    ok: int,
    bad_path: str | None,
    bad_body: Any,
    bad: int,
) -> None:
    async def call(url: str, payload: Any, h: dict[str, str]) -> Any:
        return await client.request(method, "/api/v1" + url.format(**ids), json=payload, headers=h)

    good = await call(path, body, headers)
    assert good.status_code == ok, good.text
    wrong = await call(bad_path or path, bad_body, headers)
    assert wrong.status_code == bad, wrong.text
    error = wrong.json()["error"]
    assert error["code"] and len(error["message"]) > 5
    client.cookies.clear()
    assert_error(await call(path, body, {}), 401, "UNAUTHORIZED")


OWNED = [
    ("GET", "/research/{task}"),
    ("GET", "/research/{task}/status"),
    ("GET", "/research/{task}/summary"),
    ("GET", "/research/{task}/report?format=pdf"),
    ("GET", "/research/{task}/report?format=json"),
    ("POST", "/research/{task}/report/regenerate"),
    ("POST", "/research/{task}/rerun"),
    ("POST", "/research/{task}/events-token"),
    ("DELETE", "/research/{task}"),
    ("GET", "/reports/{report}"),
    ("PATCH", "/watchlist/{item}"),
    ("DELETE", "/watchlist/{item}"),
]


async def test_another_users_resources_answer_404(
    client: AsyncClient, headers: dict[str, str], ids: dict[str, str]
) -> None:
    other = auth_header(await register_and_login(client, "mallory@example.com"))
    for method, path in OWNED:
        body = {"note": "x"} if method == "PATCH" else None
        r = await client.request(method, "/api/v1" + path.format(**ids), headers=other, json=body)
        assert r.status_code == 404, f"{method} {path}: {r.status_code}"
    for path in ("/research", "/reports", "/watchlist"):
        assert (await client.get("/api/v1" + path, headers=other)).json()["items"] == []
    # and nothing of user A was changed
    assert (await client.get(f"/api/v1/research/{ids['task']}", headers=headers)).status_code == 200


async def test_registration_and_login(client: AsyncClient) -> None:
    assert (await register(client, "new@example.com")).status_code == 201
    assert (await register(client, "new@example.com")).status_code == 409
    for email, password in (("not-an-email", DEFAULT_PASSWORD), ("b@example.com", "short1")):
        assert_error(await register(client, email, password), 422, "VALIDATION_ERROR")
    url = "/api/v1/auth/login"
    good = {"email": "new@example.com", "password": DEFAULT_PASSWORD}
    assert (await client.post(url, json=good)).json()["access_token"]
    wrong = await client.post(url, json={**good, "password": "wrong-password-1"})
    assert wrong.status_code == 401 and "password" in wrong.json()["error"]["message"].lower()
    assert_error(await client.post(url, json={"email": "new@example.com"}), 422, "VALIDATION_ERROR")
