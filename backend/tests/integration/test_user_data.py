"""Watchlist, preferences, research history — including explicit per-user isolation
(CLAUDE.md rule 7): user A can never read or change user B's rows, and gets 404 (not 403)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.security import Security
from app.models.user import User
from app.models.user_data import ResearchTask
from tests.helpers import assert_error, auth_header, register_and_login

pytestmark = pytest.mark.usefixtures("listings")

WATCHLIST = "/api/v1/watchlist"
PREFS = "/api/v1/preferences"
RESEARCH = "/api/v1/research"


async def _two_users(client: AsyncClient) -> tuple[dict[str, str], dict[str, str]]:
    a = auth_header(await register_and_login(client, "usera@example.com"))
    b = auth_header(await register_and_login(client, "userb@example.com"))
    return a, b


async def _security(db: AsyncSession, symbol: str, exchange: str = "NSE") -> Security:
    sec = (
        await db.execute(
            select(Security).where(Security.symbol == symbol, Security.exchange == exchange)
        )
    ).scalar_one_or_none()
    if sec is None:  # e.g. a symbol not in the listing excerpt
        sec = Security(
            symbol=symbol,
            exchange=exchange,
            provider_symbol=f"{symbol}.NS",
            name=f"{symbol} (test row)",
            currency="INR",
            source="test",
            retrieved_at=datetime.now(UTC),
        )
        db.add(sec)
        await db.commit()
    return sec


async def _user_id(db: AsyncSession, email: str) -> uuid.UUID:
    return (await db.execute(select(User.user_id).where(User.email == email))).scalar_one()


async def _research(
    db: AsyncSession, email: str, symbol: str, *, status: str = "completed", age_minutes: int = 0
) -> uuid.UUID:
    sec = await _security(db, symbol)
    task = ResearchTask(
        user_id=await _user_id(db, email),
        security_id=sec.security_id,
        status=status,
        analysis_period="1Y",
        requested_agents=["fundamental", "technical", "news", "risk"],
        created_at=datetime.now(UTC) - timedelta(minutes=age_minutes),
    )
    db.add(task)
    await db.commit()
    return task.task_id


# ------------------------------------------------------------------ watchlist


async def test_watchlist_add_list_note_remove(client: AsyncClient) -> None:
    a, _ = await _two_users(client)
    assert (await client.get(WATCHLIST, headers=a)).json() == {"items": []}

    resp = await client.post(
        WATCHLIST, json={"symbol": "infy", "exchange": "NSE", "note": " watch Q3 "}, headers=a
    )
    assert resp.status_code == 201, resp.text
    item = resp.json()
    assert item["security"]["symbol"] == "INFY" and item["security"]["currency"] == "INR"
    assert item["note"] == "watch Q3"

    resp = await client.patch(f"{WATCHLIST}/{item['id']}", json={"note": "updated"}, headers=a)
    assert resp.json()["note"] == "updated"

    items = (await client.get(WATCHLIST, headers=a)).json()["items"]
    assert [i["security"]["symbol"] for i in items] == ["INFY"]

    assert (await client.delete(f"{WATCHLIST}/{item['id']}", headers=a)).status_code == 204
    assert (await client.get(WATCHLIST, headers=a)).json() == {"items": []}


async def test_watchlist_add_by_security_id(client: AsyncClient, db_session: AsyncSession) -> None:
    a, _ = await _two_users(client)
    sec = await _security(db_session, "AAPL", "NASDAQ")
    resp = await client.post(WATCHLIST, json={"security_id": str(sec.security_id)}, headers=a)
    assert resp.status_code == 201
    assert resp.json()["security"]["exchange"] == "NASDAQ"


async def test_watchlist_duplicate_is_409(client: AsyncClient) -> None:
    a, _ = await _two_users(client)
    body = {"symbol": "TCS", "exchange": "NSE"}
    assert (await client.post(WATCHLIST, json=body, headers=a)).status_code == 201
    assert_error(await client.post(WATCHLIST, json=body, headers=a), 409, "ALREADY_IN_WATCHLIST")


async def test_watchlist_validation(client: AsyncClient) -> None:
    a, _ = await _two_users(client)
    for bad in (
        {},
        {"symbol": "INFY"},
        {"symbol": "INFY", "exchange": "LSE"},
        {"symbol": "INFY", "exchange": "NSE", "security_id": str(uuid.uuid4())},
    ):
        assert_error(await client.post(WATCHLIST, json=bad, headers=a), 422, "VALIDATION_ERROR")
    assert_error(
        await client.post(WATCHLIST, json={"security_id": str(uuid.uuid4())}, headers=a),
        404,
        "SECURITY_NOT_FOUND",
    )


async def test_watchlist_isolation(client: AsyncClient) -> None:
    a, b = await _two_users(client)
    item = (
        await client.post(WATCHLIST, json={"symbol": "INFY", "exchange": "NSE"}, headers=a)
    ).json()
    await client.post(WATCHLIST, json={"symbol": "TCS", "exchange": "NSE"}, headers=b)

    a_syms = [
        i["security"]["symbol"] for i in (await client.get(WATCHLIST, headers=a)).json()["items"]
    ]
    b_syms = [
        i["security"]["symbol"] for i in (await client.get(WATCHLIST, headers=b)).json()["items"]
    ]
    assert a_syms == ["INFY"] and b_syms == ["TCS"]

    # B cannot modify or delete A's item, and is told it does not exist.
    url = f"{WATCHLIST}/{item['id']}"
    assert_error(await client.patch(url, json={"note": "hijack"}, headers=b), 404, "NOT_FOUND")
    assert_error(await client.delete(url, headers=b), 404, "NOT_FOUND")
    a_items = (await client.get(WATCHLIST, headers=a)).json()["items"]
    assert len(a_items) == 1 and a_items[0]["note"] is None

    # The same security may be on both users' lists.
    assert (
        await client.post(WATCHLIST, json={"symbol": "INFY", "exchange": "NSE"}, headers=b)
    ).status_code == 201


async def test_watchlist_requires_auth(client: AsyncClient) -> None:
    assert_error(await client.get(WATCHLIST), 401, "UNAUTHORIZED")


# ------------------------------------------------------------------ preferences


async def test_preferences_defaults_created_on_first_get(client: AsyncClient) -> None:
    a, _ = await _two_users(client)
    prefs = (await client.get(PREFS, headers=a)).json()
    assert prefs["preferred_markets"] == ["NSE", "BSE"]
    assert prefs["analysis_period"] == "1Y"
    assert prefs["price_interval"] == "1d"
    assert prefs["default_exchange"] is None and prefs["theme"] is None


async def test_preferences_update_and_isolation(client: AsyncClient) -> None:
    a, b = await _two_users(client)
    body = {
        "preferred_markets": ["NASDAQ", "NSE", "NSE"],
        "default_exchange": "NSE",
        "analysis_period": "3Y",
        "price_interval": "1wk",
        "theme": "dark",
    }
    resp = await client.put(PREFS, json=body, headers=a)
    assert resp.status_code == 200, resp.text
    assert resp.json()["preferred_markets"] == ["NSE", "NASDAQ"]  # deduped, canonical order
    assert resp.json()["analysis_period"] == "3Y"

    assert (await client.get(PREFS, headers=b)).json()["preferred_markets"] == ["NSE", "BSE"]


@pytest.mark.parametrize(
    "body",
    [
        {"preferred_markets": []},
        {"preferred_markets": ["LSE"]},
        {"preferred_markets": ["NSE"], "default_exchange": "NYSE"},
        {"preferred_markets": ["NSE"], "analysis_period": "2Y"},
        {"preferred_markets": ["NSE"], "price_interval": "1h"},
        {"preferred_markets": ["NSE"], "theme": "neon"},
    ],
)
async def test_preferences_validation(client: AsyncClient, body: dict[str, object]) -> None:
    a = auth_header(await register_and_login(client))
    assert_error(await client.put(PREFS, json=body, headers=a), 422, "VALIDATION_ERROR")


# ------------------------------------------------------------------ research history


async def test_research_history_isolation(client: AsyncClient, db_session: AsyncSession) -> None:
    a, b = await _two_users(client)
    # User A researches RELIANCE and TATAMOTORS, user B researches INFY.
    await _research(db_session, "usera@example.com", "RELIANCE", age_minutes=10)
    a_tata = await _research(db_session, "usera@example.com", "TATAMOTORS", age_minutes=5)
    b_infy = await _research(db_session, "userb@example.com", "INFY")

    a_page = (await client.get(RESEARCH, headers=a)).json()
    b_page = (await client.get(RESEARCH, headers=b)).json()
    assert [t["security"]["symbol"] for t in a_page["items"]] == ["TATAMOTORS", "RELIANCE"]
    assert a_page["total"] == 2
    assert [t["security"]["symbol"] for t in b_page["items"]] == ["INFY"]

    # Cross-user access looks exactly like "does not exist".
    assert_error(await client.get(f"{RESEARCH}/{b_infy}", headers=a), 404, "NOT_FOUND")
    assert_error(await client.delete(f"{RESEARCH}/{b_infy}", headers=a), 404, "NOT_FOUND")
    assert_error(await client.get(f"{RESEARCH}/{a_tata}", headers=b), 404, "NOT_FOUND")
    assert (await client.get(f"{RESEARCH}/{b_infy}", headers=b)).status_code == 200

    # B filtering by A's symbol sees nothing.
    assert (await client.get(RESEARCH, params={"symbol": "reliance"}, headers=b)).json()[
        "total"
    ] == 0


async def test_research_detail_delete_filter_and_paging(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    a = auth_header(await register_and_login(client, "usera@example.com"))
    ids = [
        await _research(db_session, "usera@example.com", sym, age_minutes=i)
        for i, sym in enumerate(["INFY", "TCS", "INFY", "RELIANCE", "INFY"])
    ]

    detail = (await client.get(f"{RESEARCH}/{ids[0]}", headers=a)).json()
    assert detail["status"] == "completed" and detail["analysis_period"] == "1Y"
    assert detail["requested_agents"] == ["fundamental", "technical", "news", "risk"]

    infy = (await client.get(RESEARCH, params={"symbol": "infy"}, headers=a)).json()
    assert infy["total"] == 3

    page2 = (await client.get(RESEARCH, params={"page": 2, "size": 2}, headers=a)).json()
    assert (page2["page"], page2["size"], page2["total"], len(page2["items"])) == (2, 2, 5, 2)

    assert (await client.delete(f"{RESEARCH}/{ids[0]}", headers=a)).status_code == 204
    assert_error(await client.get(f"{RESEARCH}/{ids[0]}", headers=a), 404, "NOT_FOUND")
    assert (await client.get(RESEARCH, headers=a)).json()["total"] == 4


async def test_research_paging_validation(client: AsyncClient) -> None:
    a = auth_header(await register_and_login(client))
    assert_error(
        await client.get(RESEARCH, params={"size": 500}, headers=a), 422, "VALIDATION_ERROR"
    )
    assert_error(await client.get(RESEARCH, params={"page": 0}, headers=a), 422, "VALIDATION_ERROR")
