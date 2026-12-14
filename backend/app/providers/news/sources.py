"""News and official-announcement providers. Only official APIs and published feeds are used;
nothing is scraped. Each provider records its name on every item it returns.

| Provider              | Kind     | Key / setting            | Coverage              |
| --------------------- | -------- | ------------------------ | --------------------- |
| newsapi               | news     | NEWSAPI_KEY              | keyword search        |
| finnhub               | news     | FINNHUB_API_KEY          | NYSE / Nasdaq symbols |
| gdelt                 | news     | none                     | keyword search        |
| yfinance              | news     | none (fallback)          | per symbol            |
| sec_edgar_filings     | official | SEC_USER_AGENT           | NYSE / Nasdaq issuers |
| exchange RSS (NSE/BSE)| official | NSE_/BSE_ANNOUNCEMENTS_RSS_URL | exchange-wide feed |
| investor-relations RSS| official | NEWS_IR_RSS_FEEDS        | per configured company|
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

import structlog

from app.core.markets import US_EXCHANGES, Exchange
from app.providers.base import ProviderNoDataError, ProviderUnavailableError
from app.providers.http import ProviderHttpClient, public_url
from app.providers.news.base import (
    CompanyIdentity,
    NewsFetch,
    NewsKind,
    NewsProvider,
    RawNewsItem,
    SourceType,
)
from app.providers.news.feeds import clean_text, parse_date, parse_feed
from app.providers.sec_edgar_provider import TICKERS_URL, parse_ticker_table
from app.providers.yfinance_provider import to_provider_symbol

logger = structlog.get_logger(__name__)


def _utc_from_unix(value: Any) -> datetime | None:
    try:
        return datetime.fromtimestamp(float(value), UTC)
    except (TypeError, ValueError, OSError):
        return None


class MinInterval:
    """Keeps at least `seconds` between calls (for APIs with a per-client rate limit)."""

    def __init__(self, seconds: float) -> None:
        self.seconds = seconds
        self._last = 0.0
        self._lock = asyncio.Lock()

    async def wait(self) -> None:
        async with self._lock:
            delay = self._last + self.seconds - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            self._last = time.monotonic()


# ------------------------------------------------------------------ NewsAPI.org


class NewsApiProvider(NewsProvider):
    name = "newsapi"
    kind: NewsKind = "news"
    description = "NewsAPI.org /v2/everything (keyword search in title and description)"
    URL = "https://newsapi.org/v2/everything"

    def __init__(self, http: ProviderHttpClient) -> None:
        self._http = http  # created with the X-Api-Key header; the key never appears in URLs

    async def fetch(
        self, company: CompanyIdentity, start: datetime, end: datetime, search_terms: list[str]
    ) -> NewsFetch:
        params = {
            "q": " OR ".join(f'"{t}"' for t in search_terms[:4]),
            "searchIn": "title,description",
            "from": start.strftime("%Y-%m-%dT%H:%M:%S"),
            "to": end.strftime("%Y-%m-%dT%H:%M:%S"),
            "language": "en",
            "sortBy": "publishedAt",
            "pageSize": 100,
        }
        data = await self._http.get_json(self.URL, params=params, cache_symbol=company.symbol)
        if not isinstance(data, dict) or data.get("status") != "ok":
            message = data.get("message") if isinstance(data, dict) else "unexpected response"
            raise ProviderUnavailableError(self.name, str(message))
        items = []
        for a in data.get("articles") or []:
            title, url = a.get("title"), a.get("url")
            if not title or not url or title == "[Removed]":
                continue
            items.append(
                RawNewsItem(
                    headline=clean_text(title) or title,
                    url=url,
                    provider=self.name,
                    source_name=(a.get("source") or {}).get("name"),
                    published_at=parse_date(a.get("publishedAt")),
                    description=clean_text(a.get("description")),
                    language="en",
                )
            )
        return NewsFetch(self.name, items, public_url(self.URL, params))


# ------------------------------------------------------------------ Finnhub


class FinnhubProvider(NewsProvider):
    name = "finnhub"
    kind: NewsKind = "news"
    description = "Finnhub /company-news (company-filtered; NYSE/Nasdaq symbols)"
    URL = "https://finnhub.io/api/v1/company-news"

    def __init__(self, api_key: str, http: ProviderHttpClient) -> None:
        self._key = api_key
        self._http = http

    def not_applicable_reason(self, company: CompanyIdentity) -> str | None:
        if company.exchange not in US_EXCHANGES:
            return "Finnhub company news covers NYSE/Nasdaq symbols only"
        return None

    async def fetch(
        self, company: CompanyIdentity, start: datetime, end: datetime, search_terms: list[str]
    ) -> NewsFetch:
        params = {
            "symbol": company.symbol,
            "from": start.date().isoformat(),
            "to": end.date().isoformat(),
        }
        data = await self._http.get_json(
            self.URL, params={**params, "token": self._key}, cache_symbol=company.symbol
        )
        if not isinstance(data, list):
            raise ProviderUnavailableError(self.name, "unexpected response")
        items = [
            RawNewsItem(
                headline=clean_text(n.get("headline")) or "",
                url=n["url"],
                provider=self.name,
                source_name=n.get("source"),
                published_at=_utc_from_unix(n.get("datetime")),
                description=clean_text(n.get("summary")),
                language="en",
                company_filtered=True,
            )
            for n in data
            if n.get("headline") and n.get("url")
        ]
        return NewsFetch(self.name, items, public_url(self.URL, params))


# ------------------------------------------------------------------ GDELT DOC 2.0


class GdeltProvider(NewsProvider):
    name = "gdelt"
    kind: NewsKind = "news"
    description = "GDELT DOC 2.0 API (artlist; headlines and links only; last 3 months)"
    URL = "https://api.gdeltproject.org/api/v2/doc/doc"

    def __init__(self, http: ProviderHttpClient, min_interval_seconds: float = 5.0) -> None:
        self._http = http
        # GDELT asks clients to send at most one request every 5 seconds.
        self._throttle = MinInterval(min_interval_seconds)

    async def fetch(
        self, company: CompanyIdentity, start: datetime, end: datetime, search_terms: list[str]
    ) -> NewsFetch:
        terms = [f'"{t}"' for t in search_terms[:3] if len(t) >= 3]
        if not terms:
            raise ProviderNoDataError(self.name, "no search term long enough for GDELT")
        query = terms[0] if len(terms) == 1 else "(" + " OR ".join(terms) + ")"
        params = {
            "query": query,
            "mode": "artlist",
            "format": "json",
            "maxrecords": 75,
            "sort": "datedesc",
            "startdatetime": start.strftime("%Y%m%d%H%M%S"),
            "enddatetime": end.strftime("%Y%m%d%H%M%S"),
        }
        await self._throttle.wait()
        text = await self._http.get_text(self.URL, params=params, cache_symbol=company.symbol)
        try:
            data = json.loads(text) if text.strip() else {}
        except json.JSONDecodeError as exc:
            # GDELT answers query errors with a plain-text message.
            raise ProviderUnavailableError(self.name, f"GDELT: {text.strip()[:160]}") from exc
        items = []
        for a in data.get("articles") or []:
            if not a.get("title") or not a.get("url"):
                continue
            seen = a.get("seendate")
            published = None
            if seen:
                try:
                    published = datetime.strptime(seen, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
                except ValueError:
                    published = None
            lang = a.get("language")
            items.append(
                RawNewsItem(
                    headline=clean_text(a["title"]) or a["title"],
                    url=a["url"],
                    provider=self.name,
                    source_name=a.get("domain"),
                    published_at=published,  # GDELT's first-seen time
                    language="en" if lang == "English" else (lang or None),
                )
            )
        return NewsFetch(self.name, items, public_url(self.URL, params))


# ------------------------------------------------------------------ yfinance (fallback)

_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="yf-news")


def parse_yfinance_news(raw: list[dict[str, Any]]) -> list[RawNewsItem]:
    """yfinance returns either {content: {...}} (current) or flat dicts (older versions)."""
    items: list[RawNewsItem] = []
    for entry in raw:
        content = entry.get("content")
        c: dict[str, Any] = content if isinstance(content, dict) else entry
        title = c.get("title")
        url = (
            (
                (c.get("canonicalUrl") or {}).get("url")
                if isinstance(c.get("canonicalUrl"), dict)
                else None
            )
            or (
                (c.get("clickThroughUrl") or {}).get("url")
                if isinstance(c.get("clickThroughUrl"), dict)
                else None
            )
            or c.get("link")
        )
        if not title or not url:
            continue
        provider = c.get("provider")
        source = provider.get("displayName") if isinstance(provider, dict) else c.get("publisher")
        published = parse_date(c.get("pubDate")) or _utc_from_unix(c.get("providerPublishTime"))
        items.append(
            RawNewsItem(
                headline=clean_text(title) or title,
                url=url,
                provider="yfinance",
                source_name=source,
                published_at=published,
                description=clean_text(c.get("summary") or c.get("description")),
                company_filtered=True,
            )
        )
    return items


class YFinanceNewsProvider(NewsProvider):
    name = "yfinance"
    kind: NewsKind = "news"
    description = "Yahoo Finance news via yfinance (company-filtered; used only as a fallback)"

    def __init__(self, loader: Callable[[str], list[dict[str, Any]]] | None = None) -> None:
        self._loader = loader or self._load

    @staticmethod
    def _load(provider_symbol: str) -> list[dict[str, Any]]:
        import yfinance as yf

        return list(yf.Ticker(provider_symbol).get_news(count=30) or [])

    async def fetch(
        self, company: CompanyIdentity, start: datetime, end: datetime, search_terms: list[str]
    ) -> NewsFetch:
        ps = company.provider_symbol or to_provider_symbol(company.symbol, company.exchange)
        loop = asyncio.get_running_loop()
        try:
            raw = await loop.run_in_executor(_executor, self._loader, ps)
        except Exception as exc:  # yfinance raises many types; all mean "unavailable"
            raise ProviderUnavailableError(self.name, f"news failed: {type(exc).__name__}") from exc
        items = [
            i
            for i in parse_yfinance_news(raw)
            if i.published_at is None or start <= i.published_at <= end
        ]
        return NewsFetch(self.name, items, f"https://finance.yahoo.com/quote/{ps}/news")


# ------------------------------------------------------------------ SEC EDGAR filings

SEC_FORMS = ("8-K", "10-Q", "10-K", "6-K")
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"


def parse_sec_filings(
    data: dict[str, Any], cik: int, start: datetime, end: datetime
) -> list[RawNewsItem]:
    recent = (data.get("filings") or {}).get("recent") or {}
    forms = recent.get("form") or []
    name = data.get("name") or "issuer"
    items: list[RawNewsItem] = []
    for i, form in enumerate(forms):
        if form not in SEC_FORMS:
            continue

        def col(key: str, idx: int = i) -> Any:
            values = recent.get(key) or []
            return values[idx] if idx < len(values) else None

        accepted = parse_date(col("acceptanceDateTime"))
        filed = parse_date(col("filingDate"))
        published = accepted or filed
        if published is None or not (start <= published <= end):
            continue
        accession, doc = col("accessionNumber"), col("primaryDocument")
        if not accession or not doc:
            continue
        description = col("primaryDocDescription") or form
        items.append(
            RawNewsItem(
                headline=f"{name} filed {form}: {description}",
                url=f"https://www.sec.gov/Archives/edgar/data/{cik}/{str(accession).replace('-', '')}/{doc}",
                provider="sec_edgar_filings",
                source_name="SEC EDGAR",
                published_at=published,
                description=f"Form {form} filed with the U.S. SEC on {col('filingDate')}.",
                source_type="regulatory_filing",
                language="en",
                company_filtered=True,
            )
        )
    return items


class SecFilingsProvider(NewsProvider):
    name = "sec_edgar_filings"
    kind: NewsKind = "official"
    description = "SEC EDGAR submissions (8-K, 10-Q, 10-K, 6-K) for NYSE/Nasdaq issuers"

    def __init__(self, http: ProviderHttpClient) -> None:
        self._http = http  # created with the required SEC User-Agent

    def not_applicable_reason(self, company: CompanyIdentity) -> str | None:
        if company.exchange not in US_EXCHANGES:
            return "SEC filings apply to NYSE/Nasdaq issuers only"
        return None

    async def fetch(
        self, company: CompanyIdentity, start: datetime, end: datetime, search_terms: list[str]
    ) -> NewsFetch:
        tickers = await self._http.get_json(TICKERS_URL, cache_symbol="tickers", ttl_seconds=86400)
        cik = next(
            (
                c
                for c, _n, t, ex in parse_ticker_table(tickers)
                if t.upper() == company.symbol.upper() and ex == company.exchange
            ),
            None,
        )
        if cik is None:
            raise ProviderNoDataError(self.name, f"no SEC CIK for {company.symbol}")
        url = SUBMISSIONS_URL.format(cik=cik)
        data = await self._http.get_json(url, cache_symbol=company.symbol)
        return NewsFetch(self.name, parse_sec_filings(data, cik, start, end), url)


# ------------------------------------------------------------------ RSS feeds (official)


class RssFeedProvider(NewsProvider):
    """A published RSS/Atom feed.

    company_feeds maps "EXCHANGE:SYMBOL" -> feed URL (investor-relations feeds: every item is
    about that company). exchange_feed is an exchange-wide announcements feed (NSE/BSE), whose
    items must still match the company's aliases.
    """

    kind: NewsKind = "official"

    def __init__(
        self,
        name: str,
        http: ProviderHttpClient,
        *,
        source_name: str,
        company_feeds: dict[str, str] | None = None,
        exchange: Exchange | None = None,
        exchange_feed_url: str | None = None,
        source_type: SourceType = "official_announcement",
    ) -> None:
        self.name = name
        self._http = http
        self._source_name = source_name
        self._company_feeds = {k.upper(): v for k, v in (company_feeds or {}).items()}
        self._exchange = exchange
        self._exchange_url = exchange_feed_url
        self._source_type = source_type
        self.description = (
            f"{source_name} announcements RSS"
            if exchange
            else f"{source_name} (configured RSS feeds)"
        )

    def _url_for(self, company: CompanyIdentity) -> tuple[str | None, bool]:
        key = f"{company.exchange.value}:{company.symbol}".upper()
        if key in self._company_feeds:
            return self._company_feeds[key], True
        if self._exchange is not None and company.exchange == self._exchange and self._exchange_url:
            return self._exchange_url, False
        return None, False

    def not_applicable_reason(self, company: CompanyIdentity) -> str | None:
        url, _ = self._url_for(company)
        if url is None:
            return f"no {self._source_name} feed configured for {company.exchange.value}:{company.symbol}"
        return None

    async def fetch(
        self, company: CompanyIdentity, start: datetime, end: datetime, search_terms: list[str]
    ) -> NewsFetch:
        url, per_company = self._url_for(company)
        if url is None:
            raise ProviderNoDataError(self.name, "no feed configured")
        text = await self._http.get_text(url, cache_symbol=company.symbol)
        try:
            entries = parse_feed(text)
        except ValueError as exc:
            raise ProviderUnavailableError(self.name, str(exc)) from exc
        items = [
            RawNewsItem(
                headline=e.title,
                url=e.link,
                provider=self.name,
                source_name=self._source_name,
                published_at=e.published,
                description=e.summary,
                source_type=self._source_type,
                company_filtered=per_company,
            )
            for e in entries
            if e.published is None or start <= e.published <= end
        ]
        return NewsFetch(self.name, items, url)
