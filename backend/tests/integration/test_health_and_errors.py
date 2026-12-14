from httpx import AsyncClient

from app import __version__
from tests.helpers import assert_error


async def test_health_reports_db_ok(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "db": "ok", "version": __version__}


async def test_request_id_generated_and_echoed(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/health")
    assert resp.headers.get("X-Request-ID")

    resp = await client.get("/api/v1/health", headers={"X-Request-ID": "abc-123"})
    assert resp.headers["X-Request-ID"] == "abc-123"


async def test_malformed_request_id_is_replaced(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/health", headers={"X-Request-ID": "bad id\twith spaces"})
    assert resp.headers["X-Request-ID"] != "bad id\twith spaces"


async def test_unknown_route_uses_standard_error(client: AsyncClient) -> None:
    assert_error(await client.get("/api/v1/does-not-exist"), 404, "NOT_FOUND")


async def test_validation_error_uses_standard_error_without_echoing_input(
    client: AsyncClient,
) -> None:
    resp = await client.post(
        "/api/v1/auth/register", json={"email": "not-an-email", "password": "secretpw1"}
    )
    err = assert_error(resp, 422, "VALIDATION_ERROR")
    assert isinstance(err["details"], list)
    assert "secretpw1" not in resp.text


async def test_cors_allows_frontend_origin(client: AsyncClient) -> None:
    resp = await client.options(
        "/api/v1/health",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
    )
    assert resp.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert resp.headers.get("access-control-allow-credentials") == "true"
