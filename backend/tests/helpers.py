"""Small helpers shared by integration tests."""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient, Response

DEFAULT_PASSWORD = "correct-horse-42"


async def register(
    client: AsyncClient,
    email: str = "alice@example.com",
    password: str = DEFAULT_PASSWORD,
    full_name: str | None = "Alice Example",
) -> Response:
    payload: dict[str, Any] = {"email": email, "password": password}
    if full_name is not None:
        payload["full_name"] = full_name
    return await client.post("/api/v1/auth/register", json=payload)


async def login(
    client: AsyncClient, email: str = "alice@example.com", password: str = DEFAULT_PASSWORD
) -> Response:
    return await client.post("/api/v1/auth/login", json={"email": email, "password": password})


async def register_and_login(
    client: AsyncClient, email: str = "alice@example.com", password: str = DEFAULT_PASSWORD
) -> str:
    """Return the access token; the refresh cookie lands in the client's cookie jar."""
    assert (await register(client, email, password)).status_code == 201
    resp = await login(client, email, password)
    assert resp.status_code == 200, resp.text
    token: str = resp.json()["access_token"]
    return token


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def assert_error(resp: Response, status: int, code: str) -> dict[str, Any]:
    assert resp.status_code == status, resp.text
    body: dict[str, Any] = resp.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message", "details"}
    assert body["error"]["code"] == code
    return body["error"]  # type: ignore[no-any-return]
