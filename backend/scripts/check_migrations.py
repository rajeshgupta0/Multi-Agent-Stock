"""Check that every Alembic migration is reversible.

Creates a scratch database, runs upgrade head -> downgrade base -> upgrade head, then
`alembic check` (models match migrations), and drops the scratch database.
Needs a role allowed to CREATE DATABASE. Exit code 0 = all good.

    python scripts/check_migrations.py
"""

from __future__ import annotations

import asyncio
import subprocess
import sys
import uuid

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import get_settings


async def _admin(sql: str) -> None:
    url = make_url(get_settings().DATABASE_URL).set(database="postgres")
    engine = create_async_engine(url, isolation_level="AUTOCOMMIT")
    async with engine.connect() as conn:
        await conn.execute(text(sql))
    await engine.dispose()


def _alembic(*args: str, db_url: str) -> None:
    cmd = [sys.executable, "-m", "alembic", "-x", f"db_url={db_url}", *args]
    print("$ alembic", " ".join(args), flush=True)
    subprocess.run(cmd, check=True)  # noqa: S603 (fixed argv: this interpreter + alembic)


def main() -> int:
    name = f"stocksage_migcheck_{uuid.uuid4().hex[:8]}"
    scratch = make_url(get_settings().DATABASE_URL).set(database=name)
    db_url = scratch.render_as_string(hide_password=False)
    asyncio.run(_admin(f'CREATE DATABASE "{name}"'))
    try:
        _alembic("upgrade", "head", db_url=db_url)
        _alembic("downgrade", "base", db_url=db_url)
        _alembic("upgrade", "head", db_url=db_url)
        _alembic("check", db_url=db_url)
        print("migrations OK: upgrade -> downgrade base -> upgrade -> check")
        return 0
    except subprocess.CalledProcessError as exc:
        print(f"migration check FAILED: {exc}", file=sys.stderr)
        return 1
    finally:
        asyncio.run(_admin(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


if __name__ == "__main__":
    raise SystemExit(main())
