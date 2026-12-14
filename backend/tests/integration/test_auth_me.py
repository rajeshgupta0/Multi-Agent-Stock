"""/me, PATCH /me, change-password, and per-user isolation (CLAUDE.md rule 7)."""

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import RefreshToken
from tests.helpers import DEFAULT_PASSWORD, assert_error, auth_header, login, register_and_login

ME = "/api/v1/auth/me"
CHANGE_PW = "/api/v1/auth/me/change-password"


async def test_patch_me_updates_full_name(client: AsyncClient) -> None:
    token = await register_and_login(client)
    resp = await client.patch(
        ME, json={"full_name": "  Alice Q. Example "}, headers=auth_header(token)
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["user"]["full_name"] == "Alice Q. Example"

    resp = await client.patch(ME, json={"full_name": None}, headers=auth_header(token))
    assert resp.json()["user"]["full_name"] is None


async def test_patch_me_rejects_other_fields(client: AsyncClient) -> None:
    token = await register_and_login(client)
    resp = await client.patch(
        ME, json={"email": "evil@example.com", "is_active": False}, headers=auth_header(token)
    )
    assert_error(resp, 422, "VALIDATION_ERROR")


async def test_patch_me_requires_auth(client: AsyncClient) -> None:
    assert_error(await client.patch(ME, json={"full_name": "x"}), 401, "UNAUTHORIZED")


async def test_users_only_see_and_change_their_own_profile(client: AsyncClient) -> None:
    alice = await register_and_login(client, "alice@example.com")
    bob = await register_and_login(client, "bob@example.com")

    assert (await client.get(ME, headers=auth_header(alice))).json()["user"][
        "email"
    ] == "alice@example.com"
    assert (await client.get(ME, headers=auth_header(bob))).json()["user"][
        "email"
    ] == "bob@example.com"

    await client.patch(ME, json={"full_name": "Bob Only"}, headers=auth_header(bob))
    alice_view = (await client.get(ME, headers=auth_header(alice))).json()["user"]
    assert alice_view["full_name"] != "Bob Only"


async def test_change_password_wrong_current(client: AsyncClient) -> None:
    token = await register_and_login(client)
    resp = await client.post(
        CHANGE_PW,
        json={"current_password": "not-my-password-1", "new_password": "brand-new-pass-9"},
        headers=auth_header(token),
    )
    assert_error(resp, 400, "INVALID_CURRENT_PASSWORD")


async def test_change_password_weak_new(client: AsyncClient) -> None:
    token = await register_and_login(client)
    resp = await client.post(
        CHANGE_PW,
        json={"current_password": DEFAULT_PASSWORD, "new_password": "weak"},
        headers=auth_header(token),
    )
    assert_error(resp, 422, "VALIDATION_ERROR")


async def test_change_password_revokes_all_refresh_tokens(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    token = await register_and_login(client)
    await login(client)  # a second session
    old_refresh = client.cookies.get("refresh_token")

    resp = await client.post(
        CHANGE_PW,
        json={"current_password": DEFAULT_PASSWORD, "new_password": "brand-new-pass-9"},
        headers=auth_header(token),
    )
    assert resp.status_code == 204, resp.text

    tokens = (await db_session.execute(select(RefreshToken))).scalars().all()
    assert len(tokens) == 2
    assert all(t.revoked_reason == "password_change" for t in tokens)

    client.cookies.clear()
    resp = await client.post(
        "/api/v1/auth/refresh", headers={"Cookie": f"refresh_token={old_refresh}"}
    )
    assert_error(resp, 401, "INVALID_REFRESH_TOKEN")

    assert_error(await login(client), 401, "INVALID_CREDENTIALS")
    assert (await login(client, password="brand-new-pass-9")).status_code == 200
