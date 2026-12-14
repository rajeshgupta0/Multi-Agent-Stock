"""EXPLAIN ANALYZE the hot read queries against a realistic data volume.

Synthetic volume is generated INSIDE a transaction that is always rolled back, so nothing is
stored (and these rows are never visible to the app). It exists only so the planner has
enough rows to choose between an index and a sequential scan.

    python scripts/explain_hot_queries.py            # prints plans
    python scripts/explain_hot_queries.py --md FILE  # also writes a Markdown summary
"""

from __future__ import annotations

import argparse
import asyncio
import re
from pathlib import Path

from sqlalchemy import text

from app.db.session import get_engine

USERS = 500
TASKS_PER_USER = 100  # 50 000 research tasks
SECURITIES = 200
BAR_DAYS = 3650  # ~10 years of daily bars per security -> 730 000 bars

# Only module constants are interpolated below (no external input).
SEED = [
    f"""INSERT INTO users (email, password_hash)
        SELECT 'explain-' || g || '@example.invalid', 'x' FROM generate_series(1, {USERS}) g""",
    f"""INSERT INTO securities (symbol, exchange, provider_symbol, name, currency, source,
                               retrieved_at)
        SELECT 'XPL' || g, 'NSE', 'XPL' || g || '.NS', 'Explain ' || g, 'INR', 'explain',
               now() FROM generate_series(1, {SECURITIES}) g""",
    f"""INSERT INTO research_tasks (user_id, security_id, status, analysis_period,
                                   requested_agents, created_at)
        SELECT u.user_id, s.security_id,
               (ARRAY['completed','partial','failed','completed'])[1 + (t % 4)], '1Y',
               ARRAY['fundamental','technical','news','risk'],
               now() - (t || ' hours')::interval
        FROM (SELECT user_id, row_number() OVER () rn FROM users
              WHERE email LIKE 'explain-%') u
        CROSS JOIN generate_series(1, {TASKS_PER_USER}) t
        JOIN (SELECT security_id, row_number() OVER () rn FROM securities
              WHERE source = 'explain') s ON s.rn = 1 + ((u.rn + t) % {SECURITIES})""",
    f"""INSERT INTO price_bars (security_id, trade_date, interval, price_basis, currency,
                               source, retrieved_at)
        SELECT s.security_id, DATE '2016-01-01' + d, '1d', 'raw', 'INR', 'explain', now()
        FROM securities s CROSS JOIN generate_series(0, {BAR_DAYS - 1}) d
        WHERE s.source = 'explain'""",
    "ANALYZE users, securities, research_tasks, price_bars",
]

QUERIES: dict[str, str] = {
    "Research history page (user's tasks, newest first)": """
        SELECT rt.* FROM research_tasks rt
        JOIN securities s ON s.security_id = rt.security_id
        WHERE rt.user_id = :uid
        ORDER BY rt.created_at DESC, rt.task_id LIMIT 20 OFFSET 0""",
    "Research history count": """
        SELECT count(*) FROM research_tasks rt
        JOIN securities s ON s.security_id = rt.security_id
        WHERE rt.user_id = :uid""",
    "Research history filtered by symbol": """
        SELECT rt.* FROM research_tasks rt
        JOIN securities s ON s.security_id = rt.security_id
        WHERE rt.user_id = :uid AND s.symbol = :sym
        ORDER BY rt.created_at DESC, rt.task_id LIMIT 20""",
    "Latest finished task for a security (compare/workspace)": """
        SELECT * FROM research_tasks
        WHERE user_id = :uid AND security_id = :sid AND status IN ('completed','partial')
        ORDER BY completed_at DESC NULLS LAST, created_at DESC LIMIT 1""",
    "Price bars for one security, 1 year": """
        SELECT * FROM price_bars
        WHERE security_id = :sid AND interval = '1d' AND price_basis = 'raw'
          AND currency = 'INR' AND trade_date BETWEEN DATE '2024-01-01' AND DATE '2024-12-31'
        ORDER BY trade_date""",
    "Running-task idempotency lookup": """
        SELECT task_id FROM research_tasks
        WHERE user_id = :uid AND security_id = :sid AND analysis_period = '1Y'
          AND status IN ('queued','running') LIMIT 1""",
}


def _summary(plan: list[str]) -> tuple[str, str]:
    joined = "\n".join(plan)
    idx = sorted(
        set(re.findall(r"Index (?:Only )?Scan(?: Backward)? using (\w+)", joined))
        | set(re.findall(r"Bitmap Index Scan on (\w+)", joined))
    )
    seq = sorted(set(re.findall(r"Seq Scan on (\w+)", joined)))
    m = re.search(r"Execution Time: ([\d.]+) ms", joined)
    used = ", ".join(idx) if idx else "-"
    if seq:
        used += f" (seq scan: {', '.join(seq)})"
    return used, (m.group(1) if m else "?")


async def main(md_path: str | None) -> None:
    rows: list[tuple[str, str, str]] = []
    async with get_engine().connect() as conn:
        trans = await conn.begin()
        try:
            for stmt in SEED:
                await conn.execute(text(stmt))
            uid = (
                await conn.execute(
                    text("SELECT user_id FROM users WHERE email = 'explain-7@example.invalid'")
                )
            ).scalar_one()
            sid, sym = (
                await conn.execute(
                    text("SELECT security_id, symbol FROM securities WHERE symbol = 'XPL9'")
                )
            ).one()
            params = {"uid": uid, "sid": sid, "sym": sym}
            for label, sql in QUERIES.items():
                result = await conn.execute(
                    text("EXPLAIN (ANALYZE, BUFFERS, COSTS OFF) " + sql), params
                )
                plan = [r[0] for r in result.all()]
                print(f"\n=== {label}\n" + "\n".join(plan))
                used, ms = _summary(plan)
                rows.append((label, used, ms))
        finally:
            await trans.rollback()  # never keep the synthetic rows
    if md_path:
        lines = [
            "| Query | Index used | Execution time (ms) |",
            "| --- | --- | --- |",
            *(f"| {a} | {b} | {c} |" for a, b, c in rows),
        ]
        Path(md_path).write_text("\n".join(lines) + "\n", encoding="utf-8")  # noqa: ASYNC240


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--md")
    asyncio.run(main(parser.parse_args().md))
