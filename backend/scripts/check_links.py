"""Check every source link of a research task's report and store the result.

    python -m scripts.check_links <task_id> [<task_id> ...]

Requests to one site are at least a second apart. Exit code 1 when a link is broken.
"""

from __future__ import annotations

import asyncio
import sys
import uuid
from collections import Counter

from app.db.session import get_sessionmaker
from app.services.link_check import check_task_links


async def main(task_ids: list[uuid.UUID]) -> int:
    broken = 0
    for task_id in task_ids:
        async with get_sessionmaker()() as db:
            results = await check_task_links(db, task_id)
        counts = Counter(s.split(":")[0] for s in results.values())
        print(f"{task_id}: {len(results)} links, {dict(counts)}")
        for url, status in sorted(results.items()):
            if status != "ok":
                print(f"  {status}: {url}")
        broken += counts["broken"]
    return 1 if broken else 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    raise SystemExit(asyncio.run(main([uuid.UUID(a) for a in sys.argv[1:]])))
