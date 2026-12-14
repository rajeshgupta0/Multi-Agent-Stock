"""Access-token protection, refresh rotation, reuse detection and logout."""

import uuid
from datetime import UTC, datetime, timedelta

from httpx import AsyncClient, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import create_access_token
from app.models.user import RefreshToken, User
from tests.helpers import assert_error, auth_header, register_and_login

ME = "/api/v1/auth/me"
REFRESH = "/api/v1/auth/refresh"
LOGOUT = "/api/v1/auth/logout"


async def _refresh_with(client: AsyncClient, raw: str | None) -> Response:
    """Call /refresh presenting exactly `raw` as the refresh cookie (or none)."""
    client.cookies.clear()
    headers = {"Cookie": f"refresh_token={raw}"} if raw else {}
    return await client.post(REFRESH, headers=headers)


# ------------------------------------------------------------------ protected route


async def test_me_with_valid_token(client: AsyncClient) -> None:
    token = await register_and_login(client)
    resp = await client.get(ME, headers=auth_header(token))
    assert resp.status_code == 200
    assert resp.json()["user"]["email"] == "alice@example.com"


async def test_protected_route_without_token(client: AsyncClient) -> None:
    resp = await client.get(ME)
    assert_error(resp, 401, "UNAUTHORIZED")
    assert resp.headers["www-authenticate"] == "Bearer"


async def test_protected_route_with_non_bearer_scheme(client: AsyncClient) -> None:
    token = await register_and_login(client)
    resp = await client.get(ME, headers={"Authorization": f"Basic {token}"})
    assert_error(resp, 401, "UNAUTHORIZED")


async def test_expired_token(
    client: AsyncClient, db_session: AsyncSession, settings: Settings
) -> None:
    await register_and_login(client)
    user = (await db_session.execute(select(User))).scalar_one()
    expired = create_access_token(
        user.user_id, settings, now=datetime.now(UTC) - timedelta(minutes=16)
    )
    err = assert_error(
        await client.get(ME, headers=auth_header(expired.token)), 401, "UNAUTHORIZED"
    )
    assert "expired" in err["message"].lower()


async def test_tampered_token(client: AsyncClient) -> None:
    token = await register_and_login(client)
    header, payload, signature = token.split(".")
    flipped = ("A" if signature[0] != "A" else "B") + signature[1:]
    assert_error(
        await client.get(ME, headers=auth_header(f"{header}.{payload}.{flipped}")),
        401,
        "UNAUTHORIZED",
    )


async def test_token_for_unknown_user(client: AsyncClient, settings: Settings) -> None:
    token = create_access_token(uuid.uuid4(), settings)
    assert_error(await client.get(ME, headers=auth_header(token.token)), 401, "UNAUTHORIZED")


async def test_refresh_token_cannot_be_used_as_access_token(client: AsyncClient) -> None:
    await register_and_login(client)
    raw_refresh = client.cookies.get("refresh_token")
    assert raw_refresh
    assert_error(await client.get(ME, headers=auth_header(raw_refresh)), 401, "UNAUTHORIZED")


async def test_deactivated_user_access_token_rejected(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    token = await register_and_login(client)
    await db_session.execute(update(User).values(is_active=False))
    await db_session.commit()
    assert_error(await client.get(ME, headers=auth_header(token)), 401, "UNAUTHORIZED")


# ------------------------------------------------------------------ refresh


async def test_refresh_rotates_token(client: AsyncClient, db_session: AsyncSession) -> None:
    await register_and_login(client)
    first = client.cookies.get("refresh_token")
    assert first

    resp = await client.post(REFRESH)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["access_token"] and body["token_type"] == "bearer"
    second = client.cookies.get("refresh_token")
    assert second and second != first

    # The new access token works.
    assert (await client.get(ME, headers=auth_header(body["access_token"]))).status_code == 200

    tokens = (await db_session.execute(select(RefreshToken))).scalars().all()
    assert len(tokens) == 2
    revoked = [t for t in tokens if t.revoked_at is not None]
    assert len(revoked) == 1 and revoked[0].revoked_reason == "rotated"


async def test_refresh_without_cookie(client: AsyncClient) -> None:
    assert_error(await _refresh_with(client, None), 401, "INVALID_REFRESH_TOKEN")


async def test_refresh_with_unknown_token(client: AsyncClient) -> None:
    assert_error(await _refresh_with(client, "not-a-real-token"), 401, "INVALID_REFRESH_TOKEN")


async def test_refresh_with_expired_token(client: AsyncClient, db_session: AsyncSession) -> None:
    await register_and_login(client)
    raw = client.cookies.get("refresh_token")
    await db_session.execute(
        update(RefreshToken).values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    await db_session.commit()
    assert_error(await _refresh_with(client, raw), 401, "INVALID_REFRESH_TOKEN")


async def test_refresh_token_reuse_revokes_all_sessions(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await register_and_login(client)
    stolen = client.cookies.get("refresh_token")
    assert stolen

    # Legitimate client rotates: `stolen` is now revoked, `current` is live.
    assert (await client.post(REFRESH)).status_code == 200
    current = client.cookies.get("refresh_token")
    assert current

    # Attacker replays the old token -> reuse detected.
    assert_error(await _refresh_with(client, stolen), 401, "REFRESH_TOKEN_REUSED")

    # Every token of the user is now revoked, including the legitimate one.
    tokens = (await db_session.execute(select(RefreshToken))).scalars().all()
    assert all(t.revoked_at is not None for t in tokens)
    assert any(t.revoked_reason == "reuse_detected" for t in tokens)
    assert (await _refresh_with(client, current)).status_code == 401


async def test_refresh_issues_cookie_with_same_attributes(client: AsyncClient) -> None:
    await register_and_login(client)
    resp = await client.post(REFRESH)
    set_cookie = resp.headers["set-cookie"].lower()
    for attr in ("httponly", "secure", "samesite=lax", "path=/api/v1/auth"):
        assert attr in set_cookie


# ------------------------------------------------------------------ logout


async def test_logout_revokes_and_clears_cookie(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await register_and_login(client)
    raw = client.cookies.get("refresh_token")
    assert raw

    resp = await client.post(LOGOUT)
    assert resp.status_code == 204
    assert 'refresh_token=""' in resp.headers["set-cookie"] or "max-age=0" in (
        resp.headers["set-cookie"].lower()
    )

    token = (await db_session.execute(select(RefreshToken))).scalar_one()
    assert token.revoked_at is not None and token.revoked_reason == "logout"

    # The logged-out token is rejected, but not treated as theft.
    assert_error(await _refresh_with(client, raw), 401, "INVALID_REFRESH_TOKEN")


async def test_logout_without_cookie_is_ok(client: AsyncClient) -> None:
    assert (await client.post(LOGOUT)).status_code == 204


async def test_stale_logged_out_token_does_not_kill_other_sessions(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await register_and_login(client)
    old = client.cookies.get("refresh_token")
    await client.post(LOGOUT)

    # Log in again (a new session), then a stale tab presents the logged-out token.
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": "alice@example.com", "password": "correct-horse-42"},
    )
    assert login.status_code == 200
    fresh = client.cookies.get("refresh_token")
    assert (await _refresh_with(client, old)).status_code == 401
    assert (await _refresh_with(client, fresh)).status_code == 200
