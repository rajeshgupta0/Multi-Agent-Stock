"""Prepare a new database: listings and one demo account. Never adds prices or news.

    python -m scripts.seed               load data/listings and create the demo account
    python -m scripts.seed --download    fetch the official NSE and Nasdaq Trader files first

The account comes from DEMO_EMAIL and DEMO_PASSWORD. It is printed once, when it is created.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from datetime import UTC, datetime
from pathlib import Path

import httpx

from app.core.errors import AppError
from app.db.session import get_sessionmaker
from app.schemas.auth import RegisterRequest
from app.services import auth_service
from scripts.load_securities import DEFAULT_DIR
from scripts.load_securities import main as load_listings

LISTINGS = {
    "EQUITY_L.csv": "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv",
    "nasdaqlisted.txt": "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt",
    "otherlisted.txt": "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt",
}


def download(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": "Mozilla/5.0 (compatible; StockSage/1.0)"}
    for name, url in LISTINGS.items():
        response = httpx.get(url, headers=headers, timeout=60, follow_redirects=True)
        response.raise_for_status()
        (directory / name).write_bytes(response.content)
        meta = {"retrieved_at": datetime.now(UTC).isoformat(), "source_url": url}
        (directory / f"{name}.meta.json").write_text(json.dumps(meta), encoding="utf-8")
        print(f"downloaded {name}")


async def demo_account() -> None:
    email, password = os.environ.get("DEMO_EMAIL"), os.environ.get("DEMO_PASSWORD")
    if not email or not password:
        print("No demo account: set DEMO_EMAIL and DEMO_PASSWORD to create one.")
        return
    data = RegisterRequest(email=email, password=password, full_name="Demo User")
    async with get_sessionmaker()() as db:
        try:
            await auth_service.register_user(
                db, email=data.email, password=data.password, full_name=data.full_name
            )
        except AppError as exc:
            if exc.code != "EMAIL_TAKEN":
                raise
            print(f"Demo account {email} already exists; its password was not changed.")
            return
    print(f"Demo account created (shown once): {email} / {password}")


async def main(directory: Path) -> int:
    code = await load_listings(directory, False, None)
    await demo_account()
    return code


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    parser.add_argument("--download", action="store_true")
    args = parser.parse_args()
    if args.download:
        download(args.dir)
    raise SystemExit(asyncio.run(main(args.dir)))
