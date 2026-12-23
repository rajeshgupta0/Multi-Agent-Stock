"""Peer companies come from stored profiles or from the fixed list, never invented."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.markets import Exchange
from app.models.security import Security
from app.services.agent_inputs import _peer_groups, find_peers, fixed_peers

pytestmark = pytest.mark.usefixtures("listings")


async def security(db: AsyncSession, symbol: str, exchange: str) -> Security:
    q = select(Security).where(Security.symbol == symbol, Security.exchange == exchange)
    return (await db.scalars(q)).one()


async def add(db: AsyncSession, symbol: str) -> None:
    exists = select(Security).where(Security.symbol == symbol, Security.exchange == "NSE")
    if (await db.scalars(exists)).first() is None:
        db.add(
            Security(
                symbol=symbol,
                exchange="NSE",
                name=f"{symbol} Limited",
                currency="INR",
                provider_symbol=f"{symbol}.NS",
                country="IN",
                source="test",
                retrieved_at=datetime.now(UTC),
            )
        )
        await db.flush()


async def test_fixed_list_is_used_when_no_industry_peers_are_stored(
    db_session: AsyncSession,
) -> None:
    infy = await security(db_session, "INFY", "NSE")
    await add(db_session, "TCS")
    await add(db_session, "WIPRO")
    peers, basis = await find_peers(db_session, infy, "Information Technology Services")
    assert {"TCS", "WIPRO"} <= {p.symbol for p in peers}
    assert "INFY" not in {p.symbol for p in peers} and {p.exchange for p in peers} == {"NSE"}
    assert basis == "the app's fixed list of comparable companies"


async def test_a_company_outside_the_list_gets_no_peers(db_session: AsyncSession) -> None:
    infy = await security(db_session, "INFY", "NYSE")  # not in the US list
    assert await find_peers(db_session, infy, None) == ([], None)


def test_groups_are_consistent() -> None:
    groups = _peer_groups()
    assert set(groups) == {"india", "us"}
    for names in (*groups["india"].values(), *groups["us"].values()):
        assert len(names) == len(set(names)) >= 3
    assert ("MSFT", Exchange.NASDAQ) in fixed_peers("AAPL", Exchange.NASDAQ)
    assert fixed_peers("ZZZZ", Exchange.NSE) == []
