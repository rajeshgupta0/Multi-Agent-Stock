from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import verify_password
from app.models.user import RefreshToken, User
from tests.helpers import DEFAULT_PASSWORD, assert_error, login, register

# ------------------------------------------------------------------ register


async def test_register_success(client: AsyncClient) -> None:
    resp = await register(client, email="New.User@Example.com")
    assert resp.status_code == 201, resp.text
    user = resp.json()["user"]
    assert user["email"] == "new.user@example.com"
    assert user["full_name"] == "Alice Example"
    assert user["is_active"] is True
    assert user["last_login_at"] is None
    assert "password" not in resp.text and "password_hash" not in resp.text


async def test_register_duplicate_email(client: AsyncClient) -> None:
    assert (await register(client)).status_code == 201
    assert_error(await register(client, email="ALICE@example.com"), 409, "EMAIL_TAKEN")


async def test_register_weak_password(client: AsyncClient) -> None:
    for weak in ("short1", "lettersonly", "1234567890"):
        assert_error(await register(client, password=weak), 422, "VALIDATION_ERROR")


async def test_register_password_equal_to_email(client: AsyncClient) -> None:
    resp = await register(client, email="carol9@example.com", password="carol9@example.com")
    assert_error(resp, 422, "VALIDATION_ERROR")


async def test_password_stored_hashed(client: AsyncClient, db_session: AsyncSession) -> None:
    await register(client)
    user = (
        await db_session.execute(select(User).where(User.email == "alice@example.com"))
    ).scalar_one()
    assert user.password_hash != DEFAULT_PASSWORD
    assert DEFAULT_PASSWORD not in user.password_hash
    assert user.password_hash.startswith("$argon2id$")
    assert verify_password(DEFAULT_PASSWORD, user.password_hash)


# ------------------------------------------------------------------ login


async def test_login_success(client: AsyncClient, db_session: AsyncSession) -> None:
    await register(client)
    resp = await login(client)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 15 * 60
    assert body["access_token"]
    assert body["user"]["email"] == "alice@example.com"
    assert body["user"]["last_login_at"] is not None
    assert resp.headers["cache-control"] == "no-store"

    set_cookie = resp.headers["set-cookie"].lower()
    assert set_cookie.startswith("refresh_token=")
    for attr in ("httponly", "secure", "samesite=lax", "path=/api/v1/auth"):
        assert attr in set_cookie

    # Only the SHA-256 of the refresh token is stored.
    raw = client.cookies.get("refresh_token")
    assert raw
    stored = (await db_session.execute(select(RefreshToken))).scalars().all()
    assert len(stored) == 1
    assert stored[0].token_hash != raw and len(stored[0].token_hash) == 64


async def test_login_wrong_password_and_unknown_email_look_identical(
    client: AsyncClient,
) -> None:
    await register(client)
    wrong_pw = assert_error(
        await login(client, password="wrong-password-1"), 401, "INVALID_CREDENTIALS"
    )
    unknown = assert_error(
        await login(client, email="nobody@example.com"), 401, "INVALID_CREDENTIALS"
    )
    assert wrong_pw == unknown
    assert wrong_pw["message"] == "Incorrect email or password"


async def test_login_email_is_case_insensitive(client: AsyncClient) -> None:
    await register(client)
    assert (await login(client, email="ALICE@EXAMPLE.COM")).status_code == 200


async def test_login_inactive_user(client: AsyncClient, db_session: AsyncSession) -> None:
    await register(client)
    await db_session.execute(
        update(User).where(User.email == "alice@example.com").values(is_active=False)
    )
    await db_session.commit()

    assert_error(await login(client), 403, "ACCOUNT_DISABLED")
    # Without the right password the account state is not revealed.
    assert_error(await login(client, password="wrong-password-1"), 401, "INVALID_CREDENTIALS")


async def test_login_rate_limited(client: AsyncClient) -> None:
    await register(client)
    for _ in range(5):
        assert (await login(client, password="wrong-password-1")).status_code == 401
    resp = await login(client)  # even the right password is blocked now
    err = assert_error(resp, 429, "RATE_LIMITED")
    assert int(resp.headers["retry-after"]) >= 1
    assert err["details"]["retry_after_seconds"] >= 1


async def test_register_rate_limited(client: AsyncClient) -> None:
    for _ in range(5):
        await register(client, email="spam@example.com")
    assert_error(await register(client, email="spam@example.com"), 429, "RATE_LIMITED")
