"""Hardening: security headers, CORS, per-user rate limits, path/query validation, admin
health details and remaining user-isolation checks (compare)."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.core.config import Settings, get_settings
from tests.helpers import assert_error, auth_header, register_and_login
from tests.research_fixtures import *  # noqa: F403 (fixtures)
from tests.research_fixtures import start

pytestmark = pytest.mark.usefixtures("listings")


@pytest.fixture
def override_settings(app: FastAPI) -> Callable[..., Settings]:
    def apply(**values: object) -> Settings:
        s = get_settings().model_copy(update=values)
        app.dependency_overrides[get_settings] = lambda: s
        return s

    return apply


# ------------------------------------------------------------------ headers + CORS


async def test_security_headers_on_api_responses(client: AsyncClient) -> None:
    r = await client.get("/api/v1/health")
    h = r.headers
    assert h["x-content-type-options"] == "nosniff"
    assert h["referrer-policy"] == "no-referrer"
    assert h["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in h["content-security-policy"]
    assert "default-src 'none'" in h["content-security-policy"]
    assert h["cache-control"] == "no-store"
    assert "x-request-id" in h
    assert "strict-transport-security" not in h  # off unless HSTS_ENABLED
    # Errors carry the headers too.
    e = await client.get("/api/v1/research")
    assert e.status_code == 401 and e.headers["x-content-type-options"] == "nosniff"


async def test_cors_only_for_the_configured_origin(client: AsyncClient) -> None:
    pre = {
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization",
    }
    ok = await client.options(
        "/api/v1/research", headers={"Origin": "http://localhost:5173", **pre}
    )
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert ok.headers.get("access-control-allow-credentials") == "true"
    bad = await client.options(
        "/api/v1/research", headers={"Origin": "https://evil.example", **pre}
    )
    assert "access-control-allow-origin" not in bad.headers
    simple = await client.get("/api/v1/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in simple.headers


# ------------------------------------------------------------------ rate limits


async def test_search_is_limited_per_user(
    client: AsyncClient, override_settings: Callable[..., Settings]
) -> None:
    override_settings(SEARCH_RATE_LIMIT_PER_MINUTE=3)
    a = auth_header(await register_and_login(client, "rl-a@example.com"))
    b = auth_header(await register_and_login(client, "rl-b@example.com"))
    for _ in range(3):
        assert (await client.get("/api/v1/securities/search?q=INFY", headers=a)).status_code == 200
    r = await client.get("/api/v1/securities/search?q=INFY", headers=a)
    err = assert_error(r, 429, "RATE_LIMITED")
    assert int(r.headers["retry-after"]) >= 1 and err["details"]["limit"] == 3
    # Per user: B still has its own budget.
    assert (await client.get("/api/v1/securities/search?q=INFY", headers=b)).status_code == 200


async def test_research_runs_and_reruns_share_an_hourly_limit(
    client: AsyncClient, headers: dict[str, str], override_settings: Callable[..., Settings]
) -> None:
    override_settings(RESEARCH_RATE_LIMIT_PER_HOUR=2)
    first = await start(client, headers)
    rerun = await client.post(f"/api/v1/research/{first['task_id']}/rerun", headers=headers)
    assert rerun.status_code == 202
    r = await client.post(
        "/api/v1/research",
        json={"exchange": "NSE", "symbol": "TCS", "period": "1Y"},
        headers=headers,
    )
    assert_error(r, 429, "RATE_LIMITED")


async def test_report_downloads_are_limited(
    client: AsyncClient, headers: dict[str, str], override_settings: Callable[..., Settings]
) -> None:
    override_settings(REPORT_RATE_LIMIT_PER_MINUTE=1)
    task = await start(client, headers)
    url = f"/api/v1/research/{task['task_id']}/report?format=json"
    assert (await client.get(url, headers=headers)).status_code == 200
    assert_error(await client.get(url, headers=headers), 429, "RATE_LIMITED")


# ------------------------------------------------------------------ input validation


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/securities/NSE/TC$",
        "/api/v1/securities/NSE/AAAAAAAAAAAAAAAAAAAAA/prices",
        "/api/v1/securities/NSE/IN%20FY/profile",
        "/api/v1/securities/XX/INFY",
        "/api/v1/securities/NSE/INFY/prices?period=7Y",
        "/api/v1/securities/NSE/INFY/prices?interval=1m",
        "/api/v1/research?symbol=TC$",
        "/api/v1/research/not-a-uuid",
        "/api/v1/research/not-a-uuid/report?format=json",
    ],
)
async def test_bad_path_and_query_params_are_422(
    client: AsyncClient, headers: dict[str, str], path: str
) -> None:
    assert_error(await client.get(path, headers=headers), 422, "VALIDATION_ERROR")


async def test_symbol_is_normalised_and_validated_in_bodies(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    assert (await client.get("/api/v1/securities/NSE/infy", headers=headers)).status_code == 200
    for symbol in ("IN FY", "A" * 21, "<script>"):
        r = await client.post(
            "/api/v1/research", json={"exchange": "NSE", "symbol": symbol}, headers=headers
        )
        assert_error(r, 422, "VALIDATION_ERROR")
        r = await client.post(
            "/api/v1/agents/technical/run",
            json={"exchange": "NSE", "symbol": symbol, "period": "1Y"},
            headers=headers,
        )
        assert_error(r, 422, "VALIDATION_ERROR")
    r = await client.post(
        "/api/v1/research", json={"exchange": "LSE", "symbol": "INFY"}, headers=headers
    )
    assert_error(r, 422, "VALIDATION_ERROR")


# ------------------------------------------------------------------ admin health details


async def test_health_details_is_admin_only(
    client: AsyncClient, headers: dict[str, str], override_settings: Callable[..., Settings]
) -> None:
    assert_error(await client.get("/api/v1/health/details"), 401, "UNAUTHORIZED")
    assert_error(await client.get("/api/v1/health/details", headers=headers), 404, "NOT_FOUND")

    # `headers` belongs to alice@example.com; the allowlist is case-insensitive.
    override_settings(ADMIN_EMAILS="someone@else.example, ALICE@example.com")
    r = await client.get("/api/v1/health/details", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["db"] == "ok" and body["queue"]["backend"]
    assert {"tasks_queued", "tasks_running", "depth"} <= set(body["queue"])
    assert all(p["state"] in {"closed", "open", "half_open", "unused"} for p in body["providers"])
    assert "LLM_API_KEY" not in r.text and "JWT" not in r.text


# ------------------------------------------------------------------ isolation (compare)


async def test_compare_never_uses_another_users_tasks(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    await start(client, headers)  # user A has a finished INFY task
    url = "/api/v1/compare?securities=NSE:INFY,NSE:TCS&period=1Y"
    mine = (await client.get(url, headers=headers)).json()
    assert mine["series"][0]["task_id"] is not None

    b = auth_header(await register_and_login(client, "compare-b@example.com"))
    theirs = (await client.get(url, headers=b)).json()
    assert all(s["task_id"] is None for s in theirs["series"])
    assert all(m["value"] is None for s in theirs["series"] for m in s["metrics"])


async def test_refresh_is_rate_limited_per_ip(
    client: AsyncClient, override_settings: Callable[..., Settings]
) -> None:
    override_settings(AUTH_RATE_LIMIT_PER_IP_PER_MINUTE=2)
    for _ in range(2):
        r = await client.post("/api/v1/auth/refresh")
        assert r.status_code == 401  # no cookie: rejected, but counted
    assert_error(await client.post("/api/v1/auth/refresh"), 429, "RATE_LIMITED")
