"""Checks whether source links still open, and stores the result in source_documents.

Statuses: ok, redirected-to-ok counts as ok; blocked = the site answered but refuses automated
requests (401, 403, 405, 429, 999), so nothing can be said about the link; broken:<reason>."""

from __future__ import annotations

import asyncio
import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user_data import SourceDocument

BLOCKED = frozenset({401, 403, 405, 429, 999})
USER_AGENT = "Mozilla/5.0 (compatible; StockSage-link-check/1.0)"
PER_HOST_DELAY_SECONDS = 1.0


async def check_url(client: httpx.AsyncClient, url: str) -> str:
    if urlsplit(url).scheme not in ("http", "https"):
        return "broken:unsupported address"
    try:
        response = await client.head(url)
        if response.status_code >= 400:  # many sites do not support HEAD
            async with client.stream("GET", url) as streamed:
                response = streamed
    except httpx.TimeoutException:
        return "broken:timeout"
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        return f"broken:{type(exc).__name__}"
    if response.status_code < 400:
        return "ok"
    return "blocked" if response.status_code in BLOCKED else f"broken:HTTP {response.status_code}"


async def check_urls(
    urls: Sequence[str],
    *,
    client: httpx.AsyncClient | None = None,
    delay: float = PER_HOST_DELAY_SECONDS,
) -> dict[str, str]:
    """Hosts run in parallel; requests to one host are spaced by `delay` seconds."""
    hosts: dict[str, list[str]] = defaultdict(list)
    for url in dict.fromkeys(urls):
        hosts[urlsplit(url).netloc].append(url)
    results: dict[str, str] = {}
    own = client is None
    http = client or httpx.AsyncClient(
        timeout=10.0, follow_redirects=True, headers={"User-Agent": USER_AGENT}
    )

    async def one_host(items: list[str]) -> None:
        for i, url in enumerate(items):
            if i:
                await asyncio.sleep(delay)
            results[url] = await check_url(http, url)

    try:
        await asyncio.gather(*(one_host(items) for items in hosts.values()))
    finally:
        if own:
            await http.aclose()
    return results


async def check_task_links(
    db: AsyncSession,
    task_id: uuid.UUID,
    *,
    client: httpx.AsyncClient | None = None,
    delay: float = PER_HOST_DELAY_SECONDS,
) -> dict[str, str]:
    urls = (
        await db.scalars(
            select(SourceDocument.url).where(
                SourceDocument.task_id == task_id, SourceDocument.url.is_not(None)
            )
        )
    ).all()
    await db.commit()  # no open transaction during the network calls
    results = await check_urls([u for u in urls if u], client=client, delay=delay)
    now = datetime.now(UTC)
    for url, status in results.items():
        await db.execute(
            update(SourceDocument)
            .where(SourceDocument.task_id == task_id, SourceDocument.url == url)
            .values(url_check_status=status, url_checked_at=now)
        )
    await db.commit()
    return results
