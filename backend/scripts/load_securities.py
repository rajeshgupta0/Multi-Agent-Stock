"""Load official exchange listing files into the `securities` table.

Usage (from backend/):
    python -m scripts.load_securities                   # reads data/listings/
    python -m scripts.load_securities --dir path/to/dir --dry-run

Expected files (any subset): EQUITY_L.csv (NSE), bse_scrips.csv|json (BSE),
nasdaqlisted.txt and otherlisted.txt (Nasdaq Trader). Optional `<file>.meta.json` sidecars
record {"retrieved_at": "<ISO 8601 with offset>", "source_url": "..."}; otherwise the file's
modification time is used as retrieved_at. See docs/data-sources.md.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core.config import get_settings
from app.services.listings import discover_listing_files, upsert_listing

DEFAULT_DIR = Path(__file__).resolve().parents[1] / "data" / "listings"


async def main(directory: Path, dry_run: bool, database_url: str | None) -> int:
    files = discover_listing_files(directory)
    if not files:
        print(f"No listing files found in {directory}. See docs/data-sources.md.")
        return 1
    for f in files:
        print(
            f"{f.source:<28} {f.path.name:<20} rows={len(f.rows):>6}  "
            f"retrieved_at={f.retrieved_at.isoformat()}"
        )
    if dry_run:
        return 0

    engine = create_async_engine(database_url or get_settings().DATABASE_URL)
    try:
        async with AsyncSession(engine) as db:
            for f in files:
                written = await upsert_listing(db, f)
                print(f"loaded {written} rows from {f.path.name}")
            await db.commit()
    finally:
        await engine.dispose()
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    parser.add_argument("--dry-run", action="store_true", help="parse and report only")
    parser.add_argument("--database-url", default=None)
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.dir, args.dry_run, args.database_url)))
