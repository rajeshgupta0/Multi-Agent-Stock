# Data sources

Every provider implements `MarketDataProvider` (`backend/app/providers/base.py`), so a source can
be swapped. Every result carries `ProvenanceMeta`: `source`, `source_url` (with API keys removed),
`retrieved_at` (UTC, when *we* fetched it), `provider_symbol`, and `notes` (e.g. the price
basis). `retrieved_at` is always separate from trade or publication dates.

## Providers

| Provider | Module | Key | Capabilities | Exchanges |
| --- | --- | --- | --- | --- |
| Yahoo Finance via yfinance (default) | `yfinance_provider.py` | none | search, price history, profile, statements, quote | NSE, BSE, NYSE, Nasdaq |
| Financial Modeling Prep | `fmp_provider.py` | `FMP_API_KEY` | search, statements | NSE, BSE, NYSE, Nasdaq |
| SEC EDGAR | `sec_edgar_provider.py` | `SEC_USER_AGENT` (required by SEC) | search, profile, statements (XBRL company facts) | NYSE, Nasdaq |

A provider is enabled only when its key or user agent is set. yfinance is always on.

### Fallback order (`registry.py`)

| Capability | Order |
| --- | --- |
| search | fmp → yfinance → sec_edgar |
| statements | fmp → sec_edgar → yfinance |
| profile | yfinance → sec_edgar |
| price history, quote | yfinance |

The registry tries providers in order. It moves on when a provider is unavailable, unsupported,
has no data, or (for search) returns nothing. It logs `provider_served` with the provider that
answered. If every provider was unreachable it raises `ProviderUnavailableError`, which the API
returns as `503 PROVIDER_UNAVAILABLE`.

### Symbol mapping (yfinance)

| Exchange | Our symbol | Provider symbol |
| --- | --- | --- |
| NSE | `INFY` | `INFY.NS` |
| BSE | `INFY` | `INFY.BO` |
| NYSE / Nasdaq | `AAPL`, `BRK.B` | `AAPL`, `BRK-B` |

Yahoo exchange codes accepted from search: `NSI`→NSE, `BSE`→BSE, `NYQ`→NYSE,
`NMS`/`NGM`/`NCM`→Nasdaq. Other venues are ignored, never guessed.

### Price basis

`get_price_history(..., adjusted=True)` passes `auto_adjust` to yfinance explicitly. It records
`price_basis` (`"adjusted"` or `"raw"`) on the frame and in provenance notes.

### HTTP behaviour (FMP, SEC)

- 10 s timeout per request.
- Up to 3 attempts with exponential backoff (0.5 s → 8 s) on HTTP 429, 5xx, timeouts and
  network errors. A 404 means "no data"; other 4xx (bad key) are not retried.
- TTL cache keyed by provider + symbol + request (`CACHE_TTL_SECONDS`, default 900 s). It uses
  Redis when `REDIS_URL` is set, otherwise memory in the process. The SEC ticker list is cached
  for 24 h.
- yfinance calls run in a 4-thread pool (the library is blocking) and use the same cache.

## Listing files (search by company name)

Search reads the local `securities` table, filled from official listing files. Nothing is
hardcoded. Put the files in `backend/data/listings/` and run `make load-securities` (or
`python -m scripts.load_securities` in `backend/`).

| File | Publisher | Where to get it | Loaded as |
| --- | --- | --- | --- |
| `EQUITY_L.csv` | NSE | <https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv> (also linked from nseindia.com → Market Data → Securities available for trading) | NSE, INR, with ISIN |
| `bse_scrips.csv` | BSE | bseindia.com → Corporates → [List of Scrips](https://www.bseindia.com/corporates/List_Scrips.html): Segment *Equity*, Status *Active*, then the download icon. Save as `bse_scrips.csv`. | BSE, INR, with ISIN and industry |
| `nasdaqlisted.txt` | Nasdaq Trader | <https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt> | Nasdaq, USD (ETFs and test issues skipped) |
| `otherlisted.txt` | Nasdaq Trader | <https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt> | NYSE only (exchange code `N`), USD (ETFs and test issues skipped) |

- Optionally add `<file>.meta.json` with `{"retrieved_at": "<ISO 8601 with offset>",
  "source_url": "…"}`. Otherwise the file's modification time is used as `retrieved_at`.
- Loading upserts on `(symbol, exchange)`. Rows previously loaded from the same file but missing
  from the new one are marked `is_active = false` (delisted), not deleted.
- The BSE site blocks scripted downloads, so that file must be downloaded by hand.
- Listing files hold no sector data, so `sector` stays `null` until a provider fills it.
  Industry comes from the BSE file only.

### Search ranking

`search_service.py`, over active rows in the requested exchanges:

| Rank | Match | Rule |
| --- | --- | --- |
| 0 | `exact_symbol` | `symbol = upper(query)` |
| 1 | `symbol_prefix` | `symbol LIKE upper(query)%` |
| 2 | `name_prefix` | `name ILIKE query%` |
| 3 | `fuzzy_name` | pg_trgm: `name % query` (similarity ≥ 0.3, the default `pg_trgm.similarity_threshold`) or `query <% name` (word similarity ≥ 0.6, the default `pg_trgm.word_similarity_threshold`) |

Ties are ordered by `greatest(similarity, word_similarity)` (higher first), then ticker length,
then ticker, then exchange. GIN trigram indexes on `name` and `symbol` support all four filters.
Results are capped at 10.

## Test fixtures

`backend/tests/fixtures/listings/` holds small labelled excerpts of these files. See
`backend/tests/fixtures/README.md`: the BSE excerpt was typed in by hand and is labelled as such.

---

## News and official announcements

Implementation: `backend/app/providers/news/` (sources, feed parsing, registry) and
`backend/app/services/news.py` + `news_text.py` (relevance, URLs, classification, de-dup).
Tests: `backend/tests/unit/test_news_text.py`, `test_news_providers.py`,
`tests/integration/test_news.py` (mocked HTTP; synthetic fixtures in `tests/fixtures/news/`).

**Principles.** Only official APIs and published feeds are used. Nothing is scraped. Every
stored item came from a source, and the source is recorded (`raw_provider`). Items are never
invented. Only the headline, a short description and a snippet of at most 500 characters are
stored, never full article text. An official source that is not configured or unreachable is
reported as a data gap.

### Sources

| Source | Setting | Type | Coverage | Terms and limits (summary; check the provider's current terms) |
| --- | --- | --- | --- | --- |
| [NewsAPI.org](https://newsapi.org/terms) `/v2/everything` | `NEWSAPI_KEY` | news | keyword search in title + description | Free Developer plan is for development and non-commercial use only, about 100 requests/day, with delayed articles. A paid plan is needed in production. Article `content` is truncated by the API and is not stored. Attribute the source publisher. |
| [Finnhub](https://finnhub.io/terms-of-service) `/company-news` | `FINNHUB_API_KEY` | news (company-filtered) | NYSE / Nasdaq symbols | Free tier: 60 calls/min, North American companies. Display and redistribution are subject to Finnhub's terms. |
| [GDELT DOC 2.0](https://www.gdeltproject.org/about.html#termsofuse) `mode=artlist` | none (`NEWS_GDELT_ENABLED`) | news | keyword search, last 3 months | Open data, free to use with attribution to the GDELT Project. GDELT asks clients to send at most **one request every 5 seconds**; the provider enforces that interval. Only headlines, links and the first-seen time are returned. |
| Yahoo Finance via yfinance | none (`NEWS_YFINANCE_FALLBACK`) | news (company-filtered) | per symbol | **Fallback only**: used only when the news APIs above found nothing. yfinance is an unofficial client, and Yahoo's terms limit use to personal, non-commercial purposes. |
| Google News RSS | — | — | — | **Not used.** Google's terms do not permit automated retrieval and republication of Google News results. |
| [SEC EDGAR](https://www.sec.gov/os/accessing-edgar-data) submissions API | `SEC_USER_AGENT` | regulatory_filing | NYSE / Nasdaq issuers (incl. foreign issuers' 6-K) | Free, public. SEC **requires a descriptive User-Agent** with contact details and allows at most **10 requests/second**. Forms kept: **8-K, 10-Q, 10-K, 6-K**. |
| NSE corporate announcements | `NSE_ANNOUNCEMENTS_RSS_URL` | official_announcement | exchange-wide RSS feed, filtered to the company | Only a **published feed URL** you configure is read. The NSE website is not scraped (its terms restrict automated access). Unset → data gap. |
| BSE corporate announcements | `BSE_ANNOUNCEMENTS_RSS_URL` | official_announcement | exchange-wide RSS feed, filtered to the company | As for NSE. BSE's announcement API is internal and not offered for automated use, so it is not called. Unset → data gap. |
| Company investor-relations feeds | `NEWS_IR_RSS_FEEDS` (JSON `{"NSE:INFY": "https://…/rss"}`) | official_announcement | per configured company | Only feeds the company publishes as RSS/Atom. Every item is treated as being about that company. |

Requests go through the shared HTTP layer: 10 s timeout, retries with backoff on 429/5xx, and
a TTL cache. Feeds are parsed with `defusedxml`, which blocks entity-expansion and
external-entity attacks.

### Fetch order and caching

1. The primary news sources (NewsAPI, Finnhub, GDELT) and the official sources run
   concurrently.
2. yfinance runs only if the primary news sources produced no relevant item. Otherwise it is
   reported as `skipped`.
3. Stored results are reused for `NEWS_TTL_SECONDS` (default **30 minutes**) per window;
   `refresh=true` refetches.
4. Every source's outcome is written to `data_fetch_log`: `ok`, `no_data`, `error`, plus a
   per-request summary.

### Relevance filter

The **company alias set** is built from the listing name(s), the stored profile name, the
ticker and the ISIN.

| Alias | Example (Infosys) | Strength |
| --- | --- | --- |
| Short name (legal suffixes removed: Limited, Ltd, Inc, Corp, PLC…; "American Depositary Shares" removed) | `Infosys` | strong, unless it is a single common word or shorter than 4 letters (`Apple` → ambiguous) |
| Legal name; short name + " Ltd" | `Infosys Limited`, `Infosys Ltd` | strong |
| First two words of a name with ≥ 3 words | `Tata Consultancy` | strong |
| Ticker | `INFY` | strong if ≥ 4 letters and not a common word; otherwise ambiguous (`TCS`) |
| ISIN | `INE009A01021` | strong |

An item is accepted only if an alias appears in the **headline** or the **first 300
characters of the description**. Names match case-insensitively on word boundaries. Tickers
and ISINs match exactly (upper case, whole word), so "Infyniti" or "infy" do not match INFY.

| Match | relevance_score | Reason stored |
| --- | --- | --- |
| Strong alias in the headline | 1.0 | `alias 'Infosys' in headline` |
| Strong alias in the description (first 300 chars) | 0.8 | `alias '…' in description` |
| Ambiguous alias + finance context (shares, stock, NSE/BSE/NYSE/Nasdaq, results, revenue, profit, dividend, analysts, …) | 0.6 | `ambiguous alias 'TCS' in headline with finance context 'shares'` |
| Ambiguous alias, company-filtered source (Finnhub, yfinance, per-company feed) | 0.5 | `…; source is company-filtered (finnhub)` |
| Per-company official feed | 1.0 | `official source for this company` |
| Anything else, **including company-filtered news with no alias** | rejected | not stored; counted in the source's `rejected`. A live run showed that the yfinance and Finnhub company feeds also return market roundups and other companies' stories (e.g. a Best Buy article under TCS), so an alias is always required for news. |

### Classification

`regulatory_filing` (SEC EDGAR) and `official_announcement` (exchange or investor-relations
feeds) come from the source itself. A `news` item is reclassified when its URL is on:

- `sec.gov` → `regulatory_filing`
- `nseindia.com` / `bseindia.com` → `official_announcement`
- the company's own website (from its stored profile) → `official_announcement`

### URL normalisation and de-duplication

- **URLs**: lowercase scheme and host, `https`, drop `www.`, default ports, fragments,
  trailing slashes and tracking parameters (`utm_*`, `gclid`, `fbclid`, `mc_cid`, `ref`,
  `ocid`, `guce_*`, …), and sort the remaining query parameters. The normalised URL is unique
  per security. The same article may belong to two listings, for example INFY on NSE and NYSE,
  which is why the spec's global unique was relaxed.
- **Near-duplicate clusters** (`dedup_cluster_id`):
  - Headlines are normalised: lower case, publisher suffix like " - Reuters" removed,
    punctuation removed.
  - Two items join the same cluster when rapidfuzz `token_set_ratio ≥ 90` and they were
    published **within 48 hours** of each other (single linkage).
  - Guard: the shorter headline must have ≥ 4 words and ≥ 60% of the longer one's words, so
    "Infosys shares" does not absorb every longer Infosys headline.
  - Undated items cluster only on identical headlines.
  - **All members are kept** (needed for conflict detection), and existing cluster ids are
    reused so they stay stable.

### Window

The window is the last **7, 30 (default) or 90 days**, by `published_at`. Items without a
publication date count by `retrieved_at`.
