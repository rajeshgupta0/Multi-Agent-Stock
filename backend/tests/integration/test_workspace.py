"""Workspace dashboard summary, compare view and onboarding flag. Prices come from the
SYNTHETIC fixture provider; nothing reaches the network."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.services.workspace_service import rebase
from tests.helpers import assert_error, auth_header, register_and_login
from tests.research_fixtures import *  # noqa: F403 (fixtures)
from tests.research_fixtures import start

pytestmark = pytest.mark.usefixtures("listings")


async def test_summary_cards_use_stored_bars_only(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    for sym in ("INFY", "TCS"):
        r = await client.post(
            "/api/v1/watchlist", json={"symbol": sym, "exchange": "NSE"}, headers=headers
        )
        assert r.status_code == 201
    # Store bars for INFY only (one price request); TCS has none yet.
    assert (
        await client.get("/api/v1/securities/NSE/INFY/prices?period=3M", headers=headers)
    ).status_code == 200
    await start(client, headers)

    body = (await client.get("/api/v1/workspace/summary", headers=headers)).json()
    cards = {c["security"]["symbol"]: c for c in body["watchlist"]}
    infy, tcs = cards["INFY"], cards["TCS"]
    assert (
        tcs["last_close"] is None
        and tcs["reason"] == "no_stored_prices"
        and tcs["sparkline"] is None
    )
    closes = infy["sparkline"]["closes"]
    assert 2 <= len(closes) <= 30
    assert infy["last_close"] == closes[-1] and infy["previous_close"] == closes[-2]
    assert infy["change_pct"] == pytest.approx((closes[-1] - closes[-2]) / closes[-2] * 100)
    assert infy["currency"] == "INR" and infy["source"] and infy["retrieved_at"]
    assert body["freshness"]["total"] == 2 and body["freshness"]["missing_count"] == 1
    assert len(body["recent_research"]) == 1


async def test_summary_is_per_user(client: AsyncClient, headers: dict[str, str]) -> None:
    await client.post(
        "/api/v1/watchlist", json={"symbol": "INFY", "exchange": "NSE"}, headers=headers
    )
    await start(client, headers)
    other = auth_header(await register_and_login(client, "b-workspace@example.com"))
    body = (await client.get("/api/v1/workspace/summary", headers=other)).json()
    assert (
        body["watchlist"] == [] and body["recent_research"] == [] and body["recent_reports"] == []
    )
    assert (await client.get("/api/v1/workspace/summary")).status_code == 401


async def test_compare_rebases_to_100_and_reads_task_metrics(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    await start(client, headers)  # INFY gets a finished task; TCS has none
    r = await client.get("/api/v1/compare?securities=NSE:INFY,nse:tcs&period=1Y", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["currency"] == "INR" and body["dates"], [
        (s["key"], s["bars"], s["reason"]) for s in body["series"]
    ]
    infy, tcs = body["series"]
    assert infy["rebased"][0] == pytest.approx(100.0) and tcs["rebased"][0] == pytest.approx(100.0)
    assert len(infy["rebased"]) == len(body["dates"])
    assert infy["period_change_pct"] == pytest.approx(infy["rebased"][-1] - 100)
    assert infy["task_id"] is not None and tcs["task_id"] is None
    assert all(m["reason"] == "no completed research run" for m in tcs["metrics"])
    stored = (await client.get(f"/api/v1/research/{infy['task_id']}", headers=headers)).json()
    for m in infy["metrics"]:
        out = stored["agent_outputs"].get(m["agent"]) or {}
        match = [x for x in out.get("metrics", []) if x["name"] == m["name"]]
        if match:
            assert match[0]["value"] == m["value"]


async def test_compare_blocks_mixed_currencies_and_bad_input(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    mixed = await client.get("/api/v1/compare?securities=NSE:INFY,NASDAQ:AAPL", headers=headers)
    err = assert_error(mixed, 422, "CURRENCY_MISMATCH")
    assert err["details"] == {"NSE:INFY": "INR", "NASDAQ:AAPL": "USD"}
    for q in (
        "NSE:INFY",
        "NSE:INFY,NSE:INFY",
        "NSE:INFY,XX:TCS",
        "NSE:INFY,NSE:TC$",
        "A:1,B:2,C:3,D:4,E:5",
    ):
        assert_error(
            await client.get(f"/api/v1/compare?securities={q}", headers=headers),
            422,
            "VALIDATION_ERROR",
        )
    missing = await client.get("/api/v1/compare?securities=NSE:INFY,NSE:NOPE", headers=headers)
    assert_error(missing, 404, "SECURITY_NOT_FOUND")


def test_rebase_uses_common_dates_without_filling() -> None:
    import pandas as pd

    a = pd.Series(
        {
            pd.Timestamp("2026-01-01"): 10.0,
            pd.Timestamp("2026-01-02"): 11.0,
            pd.Timestamp("2026-01-05"): 12.0,
        }
    )
    b = pd.Series({pd.Timestamp("2026-01-02"): 50.0, pd.Timestamp("2026-01-05"): 25.0})
    dates, out = rebase({"a": a, "b": b})
    assert [d.isoformat() for d in dates] == ["2026-01-02", "2026-01-05"]
    assert out["a"] == pytest.approx([100.0, 12 / 11 * 100])
    assert out["b"] == pytest.approx([100.0, 50.0])


async def test_onboarding_flag_set_on_first_save(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    prefs = (await client.get("/api/v1/preferences", headers=headers)).json()
    assert prefs["onboarded_at"] is None
    body = {
        k: prefs[k]
        for k in (
            "preferred_markets",
            "default_exchange",
            "analysis_period",
            "price_interval",
            "theme",
        )
    }
    saved = (
        await client.put(
            "/api/v1/preferences", json={**body, "analysis_period": "3Y"}, headers=headers
        )
    ).json()
    assert saved["onboarded_at"] is not None and saved["analysis_period"] == "3Y"
