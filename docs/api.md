# API reference

Base path: `/api/v1`. Interactive OpenAPI docs: `/docs` (it lists every endpoint with a description
and an example body). Postman: import
[postman/StockSage.postman_collection.json](postman/StockSage.postman_collection.json) and set its
`email` and `password` variables; the login request stores the token. Both come from the code:
`python -m scripts.export_postman`.

## Conventions

**Errors.** Every non-2xx response has this body:

```json
{ "error": { "code": "STRING_CODE", "message": "Human readable", "details": null } }
```

| Status | Code                   | When                                                      |
| ------ | ---------------------- | --------------------------------------------------------- |
| 401    | `UNAUTHORIZED`         | Missing, malformed, expired or tampered access token       |
| 404    | `NOT_FOUND`            | Unknown route, or a user-owned row that is not yours (never 403, so existence is not leaked) |
| 404    | `SECURITY_NOT_FOUND`   | No such listed security                                    |
| 409    | `ALREADY_IN_WATCHLIST` | The security is already on your watchlist                  |
| 503    | `PROVIDER_UNAVAILABLE` | Market data providers failed (timeouts, 5xx, rate limits) and nothing local matched |
| 503    | `PROVIDER_BUSY`        | The data provider limits requests; try again after `Retry-After` seconds |
| 503    | `DATABASE_UNAVAILABLE` | The database cannot be reached; the web app shows a banner until it is back |
| 422    | `VALIDATION_ERROR`     | Body/query failed validation; `details` lists `{loc, msg, type}` (submitted values are never echoed) |
| 429    | `RATE_LIMITED`         | Too many attempts; `Retry-After` header and `details.retry_after_seconds` |
| 500    | `INTERNAL_ERROR`       | Unexpected server error                                    |

**Request IDs.** Send `X-Request-ID` (1–128 chars of `A-Z a-z 0-9 . _ -`) or one is generated.
Either way it is echoed in the response header and attached to every server log line.

**Timestamps** are ISO 8601 with a UTC offset.

---

## Health

### `GET /health`

```json
{ "status": "ok", "db": "ok", "version": "0.1.0" }
```

`db` is `"down"` (and `status` is `"degraded"`) when the database cannot be reached. The endpoint
still answers 200.

---

## Authentication — `/auth`

### Tokens

| Token   | Format | Lifetime | Where it travels |
| ------- | ------ | -------- | ---------------- |
| Access  | JWT (HS256), claims `sub` (user_id), `type="access"`, `iat`, `exp`, `jti` | 15 min (`ACCESS_TOKEN_MINUTES`) | `Authorization: Bearer <token>` |
| Refresh | Opaque, 64 random bytes (base64url) | 7 days (`REFRESH_TOKEN_DAYS`) | Cookie `refresh_token`: `HttpOnly`, `Secure` (unless `COOKIE_SECURE=false`), `SameSite=Lax`, `Path=/api/v1/auth` |

- Only the SHA-256 of a refresh token is stored.
- Each `/refresh` revokes the presented token and issues a new one (**rotation**).
- Presenting a token that was **already rotated** is treated as theft. Every refresh token of
  that user is revoked and the response is `401 REFRESH_TOKEN_REUSED`.
- Tokens revoked by logout or a password change are rejected with `401 INVALID_REFRESH_TOKEN`.
  They do not trigger reuse detection, so a stale tab cannot sign the user out of newer sessions.
- Access tokens stay valid until they expire (at most 15 minutes), even after logout or a
  password change.

### User object

```json
{
  "user_id": "1f0c6f9e-6a3e-4d0b-9a57-3c1c2b9f0e11",
  "email": "alice@example.com",
  "full_name": "Alice Example",
  "is_active": true,
  "created_at": "2026-12-02T11:30:00.123456Z",
  "last_login_at": "2026-12-02T11:31:02.654321Z"
}
```

### Token response (login, refresh)

```json
{ "access_token": "<jwt>", "token_type": "bearer", "expires_in": 900, "user": { "...": "user object" } }
```

Sent with `Cache-Control: no-store` and a `Set-Cookie: refresh_token=...` header.

### `POST /auth/register` → `201`

Body:

| Field       | Rules |
| ----------- | ----- |
| `email`     | Valid email; trimmed and lowercased; unique (case-insensitive, `CITEXT`) |
| `password`  | 8–128 chars, at least one letter and one digit, not equal to the email |
| `full_name` | Optional, ≤ 200 chars; blank becomes `null` |

Response: `{"user": <user object>}`.
Errors: `409 EMAIL_TAKEN`, `422 VALIDATION_ERROR`, `429 RATE_LIMITED`.

### `POST /auth/login` → `200`

Body: `{"email": "...", "password": "..."}`. Response: token response + refresh cookie. Updates
`last_login_at`.

Errors:
- `401 INVALID_CREDENTIALS`, message `"Incorrect email or password"`. The response is identical
  for an unknown email and a wrong password, and both take about the same time.
- `403 ACCOUNT_DISABLED`: the password was correct but the account is inactive. This is only
  revealed after the password is verified.
- `429 RATE_LIMITED`, `422 VALIDATION_ERROR`.

### `POST /auth/refresh` → `200`

No body; uses the `refresh_token` cookie. Response: new token response + rotated cookie.
Errors: `401 INVALID_REFRESH_TOKEN` (missing, unknown, expired, logged out),
`401 REFRESH_TOKEN_REUSED` (all of the user's sessions were revoked).

### `POST /auth/logout` → `204`

Revokes the refresh token in the cookie (if any) and clears the cookie. No access token needed.

### `GET /auth/me` → `200`  🔒

Response: `{"user": <user object>}`. Errors: `401 UNAUTHORIZED`.

### `PATCH /auth/me` → `200`  🔒

Body: `{"full_name": "New Name"}` (or `null` to clear). Other fields are rejected (`422`).
Response: `{"user": <user object>}`.

### `POST /auth/me/change-password` → `204`  🔒

Body: `{"current_password": "...", "new_password": "..."}`. `new_password` follows the
registration rules. On success **all refresh tokens of the user are revoked** and the cookie is
cleared. The client must log in again.
Errors: `400 INVALID_CURRENT_PASSWORD`, `422 VALIDATION_ERROR`, `401 UNAUTHORIZED`.

### `DELETE /auth/me` → `204`  🔒

Body: `{"password": "..."}`. Deletes the account and everything that belongs to it.
Errors: `400 INVALID_CURRENT_PASSWORD`, `401 UNAUTHORIZED`, `429 RATE_LIMITED`.

### Origin check

`/auth/refresh` and `/auth/logout` use the cookie. A request whose `Origin` header is not one of
`FRONTEND_ORIGIN` gets `403 ORIGIN_NOT_ALLOWED`.

### Rate limits

`/auth/login` and `/auth/register` allow `AUTH_RATE_LIMIT_PER_MINUTE` (default 5) attempts per
minute per (client IP, email), and `AUTH_RATE_LIMIT_PER_IP_PER_MINUTE` (default 30) per IP.
All attempts count, successful or not. The limiter is in-memory per process. Swap in a Redis
backend (`app/core/rate_limit.py`) before running several workers.

### curl walkthrough

```bash
API=http://localhost:8000/api/v1
curl -s -X POST $API/auth/register -H 'Content-Type: application/json' \
  -d '{"email":"alice@example.com","password":"correct-horse-42","full_name":"Alice"}'

# Log in; the refresh cookie goes into cookies.txt
TOKEN=$(curl -s -c cookies.txt -X POST $API/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"alice@example.com","password":"correct-horse-42"}' | python -c "import sys,json;print(json.load(sys.stdin)['access_token'])")

curl -s $API/auth/me -H "Authorization: Bearer $TOKEN"
curl -s -b cookies.txt -c cookies.txt -X POST $API/auth/refresh      # rotates the cookie
curl -s -b cookies.txt -c cookies.txt -X POST $API/auth/logout -o /dev/null -w '%{http_code}\n'  # 204
```

(With `COOKIE_SECURE=true`, curl only sends the cookie over HTTPS or to `localhost`.)

---

## Securities — `/securities` 🔒

### `GET /securities/search?q=&exchanges=`

| Param | Rules |
| --- | --- |
| `q` | 1–100 chars, required. Empty or whitespace-only → `422`. Trimmed; tickers are uppercased; a `.NS` / `.BO` suffix is stripped and narrows the search to NSE / BSE. |
| `exchanges` | Optional comma-separated subset of `NSE,BSE,NYSE,NASDAQ`. Default: the user's `preferred_markets`. Unknown value → `422`. |

Response:

```json
{
  "query": "Infosys",
  "took_ms": 4.2,
  "message": null,
  "results": [
    { "security_id": "…", "symbol": "INFY", "name": "Infosys Limited", "exchange": "NSE",
      "currency": "INR", "sector": null, "match_type": "name_prefix", "source": "nse_equity_list" }
  ]
}
```

- At most 10 results. Each listing is its own row, so INFY on NSE, BSE and NYSE are three rows,
  each with its own currency.
- Ranking: `exact_symbol` > `symbol_prefix` > `name_prefix` > `fuzzy_name` (pg_trgm), then
  trigram similarity, then shorter ticker. Details in [data-sources.md](data-sources.md#search-ranking).
- If nothing matches locally, providers are asked (`match_type: "provider"`). Their matches are
  stored in `securities` so they get a `security_id`.
- No match: `200` with `results: []` and
  `message: "No company found for 'xyz'. Check the spelling or try the ticker symbol."`
- Nothing local and every provider unreachable: `503 PROVIDER_UNAVAILABLE`.

### `GET /securities/{exchange}/{symbol}`

Full row: `security_id, symbol, exchange, provider_symbol, name, currency, country, sector,
industry, isin, is_active, source, source_url, retrieved_at`. The exchange is case-insensitive.
Unknown → `404 SECURITY_NOT_FOUND`.

---

## Watchlist — `/watchlist` 🔒

All routes only see the current user's items. Another user's item id → `404 NOT_FOUND`.

| Method & path | Body | Result |
| --- | --- | --- |
| `GET /watchlist` | — | `{"items": [WatchlistItem]}`, newest first |
| `POST /watchlist` | `{"security_id": "…"}` **or** `{"symbol": "INFY", "exchange": "NSE"}`, optional `note` (≤ 1000) | `201 WatchlistItem`; `409 ALREADY_IN_WATCHLIST`; `404 SECURITY_NOT_FOUND` |
| `PATCH /watchlist/{id}` | `{"note": "…" \| null}` | `200 WatchlistItem` |
| `DELETE /watchlist/{id}` | — | `204` |

`symbol` + `exchange` is resolved against the local securities table first, then providers.
WatchlistItem: `{id, note, added_at, security: {security_id, symbol, exchange, name, currency}}`.
Prices are not part of the watchlist response yet.

---

## Preferences — `/preferences` 🔒

`GET /preferences` creates the defaults on first call:

```json
{ "preferred_markets": ["NSE", "BSE"], "default_exchange": null, "analysis_period": "1Y",
  "price_interval": "1d", "theme": null, "updated_at": "…" }
```

`PUT /preferences` replaces them all. Rules: `preferred_markets` is a non-empty subset of
`NSE, BSE, NYSE, NASDAQ` (deduplicated, stored in that order); `default_exchange` must be one of
`preferred_markets` or `null`; `analysis_period` ∈ `1M 3M 6M 1Y 3Y 5Y`; `price_interval` ∈
`1d 1wk 1mo`; `theme` ∈ `light dark system` or `null`.

---

## Research history — `/research` 🔒

| Method & path | Result |
| --- | --- |
| `GET /research?page=1&size=20&symbol=INFY` | `{items, page, size, total}`; newest first; `size` ≤ 100; `symbol` filter is case-insensitive |
| `POST /research` `{ticker, market, analysis_period?, company_name?, agents?}` | `202` `{task_id, status, status_url, events_url, task_url, existing}`. The running task is returned when the same user already runs the same ticker, market and period. `company_name` is informational: the ticker and market identify the company. The earlier names `symbol`, `exchange`, `period` still work |
| `GET /research/{task_id}/status` | live status: `{task_id, overall_status, current_step, agents[], warnings, error, updated_at}` |
| `POST /research/{task_id}/rerun` | `202`; a new task, the old one is kept |
| `GET /research/{task_id}` | `ResearchTask` + `agent_outputs`, `supervisor_output` (`ConsolidatedResearch`), `agent_runs` (one row per attempt) |
| `GET /research/{task_id}/events` | Server-Sent Events: `status` with the same object as `/status` on every change, then `done` |
| `GET /research/{task_id}/summary` | `ReportSummary`: executive summary, themes, conflicts, unavailable sections. Written once by the report module, then stored. `409 REPORT_NOT_READY` until the task is `completed` or `partial` |
| `DELETE /research/{task_id}` | `204` |

ResearchTask: `{task_id, status, analysis_period, requested_agents, started_at, completed_at,
error, created_at, security}`. `status` ∈ `queued running completed partial failed`. Another
user's task → `404`. Each entry of `agents`: `{name, status, retry_count, max_attempts,
last_error_kind, last_error_message, started_at, finished_at, duration_ms, detail}`.
`POST /api/research` and `GET /api/research/{task_id}/status` are aliases with the same handlers,
authentication and rate limit. Agent status values: `pending running retrying completed
unavailable skipped`. Schemas: `docs/schemas/consolidated_research.schema.json`,
`docs/schemas/report_summary.schema.json`.

---

## Reports 🔒

| Method & path | Result |
| --- | --- |
| `GET /research/{task_id}/report?format=pdf\|md\|json` | The stored file, e.g. `INFY_NSE_2026-12-22_report.pdf` |
| `POST /research/{task_id}/report/regenerate` | `201`; a new version from the same results |
| `GET /reports` | The newest report of each of your runs |
| `GET /reports/{report_id}` | The structured report for the viewer |

Another user's task or report → `404`.

## Administration 🔒

`GET /admin/metrics` returns the evaluation metrics over the newest 500 finished runs: completion
rate and times per agent, citation coverage, completeness, link checks and LLM cost. Accounts not
listed in `ADMIN_EMAILS` get `404`.

---

## Market data — `/securities/{exchange}/{symbol}/…` 🔒

Validation, units and freshness rules: [calculations.md](calculations.md).

### `GET …/prices?period=1M|3M|6M|1Y|3Y|5Y&interval=1d|1wk|1mo&refresh=false`

`period` defaults to the user's `analysis_period`. Response:

```json
{
  "security": {"security_id": "…", "symbol": "INFY", "exchange": "NSE", "name": "Infosys Limited", "currency": "INR"},
  "period": "1Y", "interval": "1d", "start": "2025-12-01", "end": "2026-12-02",
  "currency": "INR", "price_basis": "raw",
  "bars": [{"date": "2026-01-05", "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "adj_close": 1.0, "volume": 100, "flags": []}],
  "validation": {"total_rows": 250, "valid_rows": 250, "duplicates": [], "missing": {}, "inconsistent": [],
                 "extreme_moves": [], "gaps": [], "quality_score": 100, "is_usable": {"usable": true, "reason": "…"}},
  "provenance": {"source": "yfinance", "source_url": "https://finance.yahoo.com/quote/INFY.NS", "retrieved_at": "2026-12-02T10:15:00Z"},
  "freshness": {"last_trade_date": "2026-12-02", "age_hours": 0.4, "is_stale": false, "stale_after": "2026-12-02T10:00:00Z"},
  "served_from": "provider",
  "notes": []
}
```

- `served_from`: `cache` (stored, still fresh), `provider` (just fetched), `stale_cache`
  (providers failed, older stored bars served, `is_stale: true`), `none` (no bars).
- No price data at the provider → `200`, `bars: []`, `validation.is_usable.reason =
  "provider returned no price history"`.
- Providers down and nothing stored → `503 PROVIDER_UNAVAILABLE`.
- Every fetch (success, no data, error) is recorded in `data_fetch_log`.

### `GET …/profile?refresh=false`

`{security, available, reason, profile: {name, description, sector, industry, exchange, country,
website, employees, market_cap, shares_outstanding, currency}, unavailable_fields, provenance,
freshness, served_from}`. No profile at the provider → `200` with `available: false` and
`reason: "provider returned no company profile"`.

### `GET …/financials?statement=income|balance|cashflow&period=annual|quarterly&refresh=false`

```json
{
  "statement": "balance", "period": "annual", "available": true, "reason": null,
  "currency": "INR", "reported_currency": "INR", "unit": "absolute", "scale": 1,
  "canonical_items": ["total_assets", "…"],
  "periods": [{"fiscal_period_end": "2025-03-31",
               "items": {"total_assets": 1000.0, "inventory": null, "…": null},
               "unavailable_items": ["inventory"],
               "derived_items": {},
               "validation_flags": []}],
  "unavailable_items": ["inventory"],
  "validation_flags": [],
  "provenance": {"source": "yfinance", "source_url": "…", "retrieved_at": "…"},
  "served_from": "provider", "notes": []
}
```

- Periods are newest first. `unavailable_items` at the top level lists items missing in
  *every* period.
- Derived values appear in `derived_items` with `{"derived": true, "formula": "…"}`.
- Nothing at the provider → `200` with `available: false`, `reason: "provider returned no
  balance sheet"` (or income statement / cash flow statement). Providers down with nothing
  stored → `503`.

---

## News — `GET /securities/{exchange}/{symbol}/news?days=30&type=all&refresh=false` 🔒

| Param | Values |
| --- | --- |
| `days` | `7`, `30` (default), `90`; anything else → `422` |
| `type` | `all` (default), `news`, `official` (official announcements + regulatory filings) |
| `refresh` | `true` refetches instead of using results stored in the last 30 minutes |

```json
{
  "security": {"symbol": "INFY", "exchange": "NSE", "…": "…"},
  "available": true,
  "reason": null,
  "window": {"days": 30, "start": "2026-11-04T12:00:00Z", "end": "2026-12-04T12:00:00Z"},
  "type": "all",
  "items": [{
    "id": "…", "headline": "…", "description": "…", "content_snippet": "≤ 500 chars",
    "url": "normalised URL", "canonical_url": "…", "source_name": "Example Wire",
    "source_type": "news | official_announcement | regulatory_filing",
    "published_at": "…", "retrieved_at": "…", "language": "en",
    "relevance_score": 1.0, "relevance_reason": "alias 'Infosys' in headline",
    "dedup_cluster_id": "…", "cluster_size": 2, "provider": "newsapi"
  }],
  "clusters": 5,
  "aliases": ["Infosys", "Infosys Limited", "Infosys Ltd", "INFY", "INE009A01021"],
  "sources": [{"name": "gdelt", "kind": "news", "status": "ok", "items": 2, "rejected": 1, "detail": null, "source_url": "…"}],
  "data_gaps": ["bse_announcements: …"],
  "retrieved_at": "…",
  "served_from": "provider"
}
```

- Each source's `status` is one of `ok`, `no_data`, `error`, `not_configured`,
  `not_applicable` (e.g. Finnhub for an NSE listing) or `skipped` (the yfinance fallback was
  not needed).
- With no items: `available: false` and a `reason`, one of:
  - "no news source is configured for this company"
  - "news sources were unreachable: …"
  - "no news or announcements about X found in the last N days"
- Items are never fabricated.
- Rules (sources, terms, relevance, de-duplication): [data-sources.md](data-sources.md#news-and-official-announcements).

## Agents — `/agents` 🔒

| Method | Path | Body | Returns |
| --- | --- | --- | --- |
| GET | `/agents` | — | registered agents with input/output JSON Schemas |
| POST | `/agents/fundamental/run` | `{exchange, symbol, period?, peers?, fx?}` | `FundamentalOutput` |
| POST | `/agents/technical/run` | `{exchange, symbol, period?, config?}` | `TechnicalOutput` |
| POST | `/agents/news/run` | `{exchange, symbol, days: 7\|30\|90}` (default 30) | `NewsSentimentOutput` |
| POST | `/agents/risk/run` | `{exchange, symbol, period?, news_days?: 7\|30\|90, config?}` | `RiskOutput` |

- `days` / `news_days` outside 7, 30, 90 → `422 VALIDATION_ERROR`; unknown security → `404 SECURITY_NOT_FOUND`.
- `/agents/risk/run` runs the Fundamental, Technical and News agents first. Any of them may fail;
  the failure is reported in `agent_statuses`, `risk_flags` (category `information`) and
  `limitations`, and the risk analysis continues.
- Every output carries `disclaimer`: "For research and educational purposes only. Not investment advice."
- Field details: [agents.md](agents.md); formulas: [calculations.md](calculations.md).
