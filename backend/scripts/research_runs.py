"""Shared by evaluate.py and sample_reports.py: real research runs through the same service the
API uses, owned by one evaluation account that nobody can sign in to."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.markets import Exchange
from app.models.security import Security
from app.models.user import User
from app.models.user_data import ResearchTask
from app.services import research_service, search_service
from app.supervisor.queue import production_deps
from app.supervisor.service import run_research

EVALUATION_EMAIL = "evaluation@example.com"
FINISHED = ("completed", "partial", "failed")
Sessions = async_sessionmaker[AsyncSession]


def parse_company(text: str) -> tuple[str, Exchange]:
    """'INFY:NSE' -> ('INFY', Exchange.NSE)"""
    ticker, _, market = text.partition(":")
    return ticker.upper(), Exchange(market.upper())


async def evaluation_user(db: AsyncSession) -> User:
    user = (
        await db.execute(select(User).where(User.email == EVALUATION_EMAIL))
    ).scalar_one_or_none()
    if user is None:
        # "!" is not a valid hash, so no password can match it.
        user = User(email=EVALUATION_EMAIL, password_hash="!", full_name="Evaluation runs")  # noqa: S106
        db.add(user)
        await db.commit()
    return user


async def run_company(sessions: Sessions, ticker: str, market: Exchange, period: str) -> uuid.UUID:
    async with sessions() as db:
        user = await evaluation_user(db)
        security = await search_service.get_security(db, ticker, market)
        if security is None:
            raise SystemExit(f"{ticker} on {market} is not in the listings; load them first")
        task, _ = await research_service.create_task(db, user.user_id, security, period, None)
        task_id = task.task_id
    await run_research(task_id, production_deps())
    return task_id


async def latest_finished(
    db: AsyncSession, ticker: str, market: Exchange, period: str
) -> ResearchTask | None:
    """The evaluation account's newest finished run for a company."""
    return (
        await db.execute(
            select(ResearchTask)
            .join(User, User.user_id == ResearchTask.user_id)
            .join(Security, Security.security_id == ResearchTask.security_id)
            .where(
                User.email == EVALUATION_EMAIL,
                Security.symbol == ticker,
                Security.exchange == market,
                ResearchTask.analysis_period == period,
                ResearchTask.status.in_(FINISHED),
            )
            .order_by(ResearchTask.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
