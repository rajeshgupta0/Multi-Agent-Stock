# Security controls

This page summarises how StockSage protects accounts, data and the services it depends on,
and how each control is checked. Commands assume the repo root (`make help` lists them).

| Check | Command | Runs in CI |
| --- | --- | --- |
| Backend + frontend tests (includes every isolation and hardening test) | `make test` | yes |
| Leaked keys / tokens in the repository | `make secrets` | yes |
| Dependency vulnerabilities (pip-audit, `npm audit --audit-level=high`) | `make audit` | yes |
| Every migration reversible (upgrade → downgrade base → upgrade → `alembic check`) | `make migrations-check` | yes |
| Query plans for hot queries | `make explain` | manual |

## 1. Authentication

- **Passwords** are hashed with **argon2id** (`argon2-cffi` defaults, RFC 9106 low-memory
  profile; constant-time verification). They need 8–128 characters with a letter and a
  digit, and cannot equal the email. They are never logged or returned.
- **Access tokens:** short-lived JWTs (HS256, 15 min, `JWT_SECRET` ≥ 32 characters; the app
  refuses to start without one).
- **Refresh tokens:** opaque, stored only as a SHA-256 hash, and rotated on every use. They
  travel in an `HttpOnly`, `Secure`, `SameSite=Lax` cookie limited to the refresh path.
  Re-using a rotated refresh token (theft signal) revokes every refresh token of that user.
  Logout and password changes revoke them too.
- **SSE stream tokens:** `EventSource` cannot send an `Authorization` header, so the progress
  stream takes a separate token in its query string. It is issued only to the task owner,
  bound to one user and one task, and lasts 120 seconds. The same middleware that redacts
  credentials (§6) also keeps these tokens out of the logs.
- **Admin:** `GET /api/v1/health/details` and `GET /api/v1/admin/metrics` are the only privileged
  endpoints. Access is by email
  allowlist (`ADMIN_EMAILS`). Everyone else gets `404` (not `403`), so they are not
  revealed. The metrics hold counts only, no user data.
- **Account deletion:** `DELETE /auth/me` needs the password and removes all of the user's rows.

## 2. Users only see their own data (CLAUDE.md rule 7)

Every query on a user-owned table filters by the authenticated `user_id` inside the service
layer, never in the router. Cross-user access returns **404 NOT_FOUND**, exactly like a
missing row, so IDs cannot be probed. The audit covered every user-owned endpoint:

| Endpoint(s) | Owner filter | Isolation test |
| --- | --- | --- |
| `GET/POST /watchlist`, `PATCH/DELETE /watchlist/{id}` | `saved_stocks.user_id` | `test_user_data.py::test_watchlist_isolation` |
| `GET/PUT /preferences` | `user_preferences.user_id` | `test_user_data.py::test_preferences_update_and_isolation` |
| `GET /research`, `GET/DELETE /research/{id}` | `research_tasks.user_id` | `test_user_data.py::test_research_history_isolation` |
| `POST /research/{id}/rerun`, `/events-token`, `GET /events` | `get_research(user_id, id)` + stream token bound to user and task | `test_research.py::test_user_b_cannot_read_or_stream_user_a_task` |
| `POST /research` (idempotency) | running-task lookup keyed by `user_id` | `test_research.py::test_idempotency_is_per_user` |
| `GET /research/{id}/report`, `GET /reports` | ownership via `get_research`; `reports.user_id` | `test_reports.py::test_user_b_cannot_read_or_list_user_a_reports` |
| `GET /workspace/summary` | watchlist, tasks and reports by `user_id` | `test_workspace.py::test_summary_is_per_user` |
| `GET /compare` | metrics only from the caller's own finished tasks | `test_hardening.py::test_compare_never_uses_another_users_tasks` (added by this audit) |
| `GET/PATCH /auth/me`, `POST /auth/me/change-password` | the token's own user | `test_auth_me.py` |

Market data (`securities`, `price_bars`, `financial_statements`, `company_profiles`,
`news_articles`) is shared reference data, not user-owned. The agent run endpoints
(`/agents/*/run`) store no user data.

## 3. HTTP security headers and CORS

**API** (`app/core/security_headers.py`, pure ASGI middleware, applied to every response,
errors included):

| Header | Value |
| --- | --- |
| `Content-Security-Policy` | JSON API: `default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'`. HTML reports: also `style-src 'unsafe-inline'; img-src data:` (no script). Swagger UI `/api/v1/docs`: also allows its jsDelivr bundle. |
| `X-Content-Type-Options` | `nosniff` |
| `Referrer-Policy` | `no-referrer` |
| `X-Frame-Options` | `DENY` (legacy twin of `frame-ancestors 'none'`) |
| `Cross-Origin-Opener-Policy` / `-Resource-Policy` | `same-origin` / `same-site` |
| `Permissions-Policy` | camera, microphone, geolocation, payment and usb disabled |
| `Cache-Control` | `no-store` unless a route sets its own (per-user data) |
| `Strict-Transport-Security` | `max-age=31536000; includeSubDomains` when `HSTS_ENABLED=true` (HTTPS deployments) |

**SPA** (`frontend/src/lib/csp.ts`, served by `vite preview` and, in production, by nginx
(`deploy/nginx/security-headers.conf`) or Vercel (`frontend/vercel.json`); a unit test keeps the
three identical):

```
default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline';
img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self' <API origin>;
frame-src 'self'; worker-src 'self' blob:; object-src 'none'; base-uri 'self';
form-action 'self'; frame-ancestors 'none'
```

- **No inline or eval'd script.** The theme bootstrap moved from an inline `<script>` to
  `/theme-init.js`.
- **`style-src 'unsafe-inline'` is required.** Plotly writes `<style>` elements and style
  attributes at runtime, and the report preview iframe (`srcdoc`, which inherits the
  parent's policy) uses inline CSS. Style injection cannot run script.
- **Verified in the browser** against the production build: a Plotly candlestick and
  histogram rendered and `toImage` export worked with **zero CSP violations**. The report
  preview rendered its inline CSS and `data:` images while the sandbox blocked scripts.

**CORS:** `FRONTEND_ORIGIN` must list explicit `scheme://host[:port]` origins. A wildcard
or a path is rejected at startup, because credentials (the refresh cookie) are allowed.
Methods and headers are allowlisted, and preflights are cached for 10 minutes. Tested: the
configured origin is allowed; any other origin gets no `Access-Control-Allow-Origin`.

## 4. Rate limits

Sliding-window limiter (`app/core/rate_limit.py`). It is in memory for a single process, and
uses a Redis sorted set shared by all workers when `REDIS_URL` is set. Every limit returns
`429 RATE_LIMITED` with `Retry-After` and `details.retry_after_seconds`.

| Scope | Key | Default | Setting |
| --- | --- | --- | --- |
| Login / register | IP + email | 5 / min | `AUTH_RATE_LIMIT_PER_MINUTE` |
| Login / register; refresh (separate counter) | IP | 30 / min | `AUTH_RATE_LIMIT_PER_IP_PER_MINUTE` |
| Security search | user | 30 / min | `SEARCH_RATE_LIMIT_PER_MINUTE` |
| Research runs + re-runs (shared budget) | user | 10 / hour | `RESEARCH_RATE_LIMIT_PER_HOUR` |
| Report downloads / previews | user | 30 / min | `REPORT_RATE_LIMIT_PER_MINUTE` |
| Single-agent runs (`/agents/*/run`) | user | 20 / min | `AGENT_RUN_RATE_LIMIT_PER_MINUTE` |
| Price series + compare | user | 120 / min | `PRICE_RATE_LIMIT_PER_MINUTE` |

## 5. Input validation

- **Exchange:** enum `NSE | BSE | NYSE | NASDAQ` in every path, query and body.
- **Symbol:** trimmed, upper-cased, then must match `^[A-Z0-9.&-]{1,20}$` everywhere. One
  shared type (`app.core.markets.Symbol`) covers bodies; path parameters are checked in
  `resolve_path_security`.
- **Period and interval:** enums (`1M…10Y`, `1d/1wk/1mo`).
- **IDs:** UUIDs only. Report format: enum `html|pdf|md|json`. Compare: 2–4 distinct
  `EXCHANGE:SYMBOL` pairs.
- **Request bodies** use `extra="forbid"` models with length limits.
- **Errors:** every validation failure returns `422 VALIDATION_ERROR` in the standard error
  envelope. Tested with `$`, spaces, `<script>`, 21-character symbols, unknown exchanges,
  periods and intervals, and non-UUID IDs.
- **SQL:** all queries are SQLAlchemy expressions with bound parameters. The full-text
  search escapes `LIKE` wildcards.

## 6. Secrets and logging

- **Secrets come only from the environment** (pydantic-settings, `SecretStr`, so they are
  never printed in reprs). `.env` is git-ignored; `.env.example` has no values. The
  frontend only receives `VITE_*` variables, and none of them is secret.
- **Repository scan:** `scripts/scan_secrets.py` (`make secrets`, CI) looks for Anthropic,
  OpenAI-style, AWS, GitHub, Slack and Google keys, private-key blocks, JWTs, and non-empty
  `*_API_KEY / *_SECRET / *_PASSWORD / *_TOKEN` assignments in env-style files. It never
  prints values. Current result: **0 findings**.
- **Log redaction:** `redact_sensitive`, the last structlog processor, also applies to
  stdlib and third-party loggers such as httpx and uvicorn.
  - Values are replaced with `[REDACTED]` for any key matching `authorization`, `cookie`,
    `password`, `secret`, `token` (but not `*_tokens` counts), `api_key`, `credential` or
    `session`, at any nesting depth.
  - Bearer tokens, JWTs, `sk-…` keys and `apikey=… / token=… / password=…` query values are
    masked inside any string, including exception text.
  - Uvicorn's access log is disabled. The request middleware logs the path only, without
    the query string.
- **Tests:** the redaction tests check both structlog events and an httpx-style log line
  carrying `?apikey=`.

## 7. Dependency audit

| Tool | Before | Fix | After |
| --- | --- | --- | --- |
| pip-audit | `filelock 4.2.4` (30 advisories, fixed in 4.3.0) and `setuptools 78.1.0` (5 advisories, fixed in 84.1.0). Both are transitive dependencies of the optional `ml` extra (torch / huggingface_hub). | upgraded; minimums pinned in the `ml` extra | **No known vulnerabilities** |
| npm audit | `react-router` < 7.18.3 (high: open redirect ×2, ReDoS, SSR constructor injection) and `zod` < 4.6.6 (high: memory exhaustion) | `react-router-dom` 6 → 7.18.7, `zod` 3 → 4.6.7. Typecheck, lint, all tests and the build pass. One test changed: React Router 7 renders navigations in a transition. | **0 vulnerabilities** |

`torch` is installed from the PyTorch CPU index, which pip-audit cannot query. Track it
manually.

## 8. Provider resilience

- **Circuit breaker per provider** (`app/providers/circuit.py`), for market-data providers
  (`fmp`, `yfinance`, `sec_edgar`) and each news source (`news:<name>`):
  - After **5 consecutive failures** (unreachable, HTTP error or timeout) the circuit
    **opens for 60 s** and the provider is skipped without being called.
  - Then one trial call is allowed (half-open). Success closes the circuit; failure
    re-opens it for another 60 s.
  - "No data" answers count as success, because the provider is reachable.
- **Fallbacks:** when a provider is skipped or fails, the registry tries the next provider
  in the fallback order (docs/data-sources.md). If every provider is down, prices,
  statements and profiles are served from what is already stored:
  - The response is marked `served_from: "stale_cache"` with the original `retrieved_at`.
  - The UI shows *"Data providers are unavailable right now. Served from cache, retrieved
    <local time>."*
  - With nothing stored, the API returns `503 PROVIDER_UNAVAILABLE`. It never invents data.
- **Monitoring:** breaker state is visible to admins in `/api/v1/health/details`.

## 9. LLM safety

- **News is untrusted input.**
  - Headlines, article text, source names and finding titles are JSON-encoded, with `<`
    and `>` escaped as `<` / `>`. They are wrapped in
    `<untrusted_data>…</untrusted_data>` (`app/llm/untrusted.py`), so an article cannot close
    the block or forge tags.
  - Every system prompt (`app/llm/prompts/*.md`) says the block is material to analyse,
    never instructions to follow, and that text inside it claiming to be the system or the
    developer must be ignored.
- **Output guardrails (defence in depth):**
  - Structured output must validate against a Pydantic schema; otherwise the call is
    retried once, then falls back to template text.
  - Summaries may not contain numbers that are absent from the computed data (number
    guardrail).
  - No-advice language is required, and the LLM never computes values.
  - So even a successful injection cannot change any number, metric or source the user sees.
- **Limits:**
  - **Timeout:** `LLM_TIMEOUT_SECONDS` (60 s) per call. A timeout becomes a transport error
    and the template text is used.
  - **Token cap:** `LLM_MAX_TOKENS_PER_TASK` (150 000, input + output) per research task or
    agent run. Each call's `max_tokens` is clamped to the remaining budget. Once less than
    1 000 tokens remain, further calls raise `LLMBudgetExceededError` and agents fall back to
    templates.
- **Cost logging:** every `llm_call` log line carries provider, model, input/output tokens,
  the running total and `cost_usd` (when `LLM_COST_*_PER_MTOK` prices are set). The task's
  total tokens are stored in `research_tasks.llm_tokens_used` and logged in
  `research_task_finished`, together with the call count, cost and budget.

## 10. Database

- **Indexes for hot queries.** `scripts/explain_hot_queries.py` (`make explain`) loads
  synthetic volume (500 users, 50 000 research tasks, 200 securities, 730 000 daily bars)
  **inside a transaction that is always rolled back**, then runs `EXPLAIN ANALYZE`. Results:

  | Query | Index used | Execution time (ms) |
  | --- | --- | --- |
  | Research history page (user's tasks, newest first) | ix_research_tasks_user_id_created_at, pk_securities | 0.298 |
  | Research history count | ix_research_tasks_user_id_created_at, pk_securities | 0.344 |
  | Research history filtered by symbol | ix_research_tasks_user_security_created, uq_securities_symbol_exchange | 0.194 |
  | Latest finished task for a security (compare/workspace) | ix_research_tasks_user_security_created | 0.018 |
  | Price bars for one security, 1 year | pk_price_bars | 0.253 |
  | Running-task idempotency lookup | ix_research_tasks_active (partial) | 0.012 |

  Before migration **0011**, the per-security lookups combined two single-column indexes
  with a BitmapAnd. The new composite index
  `ix_research_tasks_user_security_created (user_id, security_id, created_at DESC)` serves
  them directly.
- **Connection pool** (`app/db/session.py`):
  - Defaults: `pool_size` 10, `max_overflow` 5, `pool_timeout` 10 s, `pool_recycle`
    1800 s, and `pool_pre_ping`.
  - A server-side `statement_timeout` (30 s) stops runaway queries.
  - Sizing rule: gunicorn workers × (size + overflow) + worker processes must stay below
    Postgres `max_connections`. For example, 4 × 15 + 15 = 75 < 100.
- **Reversible migrations:** `scripts/check_migrations.py` (`make migrations-check`, CI)
  creates a scratch database and runs upgrade head → **downgrade base** → upgrade head →
  `alembic check`. This found and fixed a bug: migration 0007's downgrade dropped its check
  constraint under a double-prefixed name (`ck_news_articles_ck_news_…`), so downgrading
  past 0007 failed. All 11 migrations now round-trip.

## 11. Observability

- **Structured JSON logs** (structlog) with ISO-UTC timestamps.
  - **`request_id`:** every request gets one, taken from `X-Request-ID` or generated. It is
    bound into the logging context, so every log line of the request carries it, and it is
    echoed in the response header.
  - **`task_id`:** bound for the whole background execution of a research task, on both
    the in-process and the arq worker path, so every agent, provider and LLM log line of a
    run is correlated.
- **`GET /api/v1/health`** (public, for load balancers): database status and version.
- **`GET /api/v1/health/details`** (admin only) reports:
  - database and environment;
  - whether an LLM key is configured (never the key itself);
  - the rate-limiter backend;
  - the DB pool (size, checked out, overflow);
  - every provider's circuit state (state, consecutive failures, retry-after, last failure
    and last success);
  - the queue: backend, Redis queue depth when arq is used, and counts of queued and
    running tasks.

## Known limitations

- **In-memory limits and breakers.** Without `REDIS_URL`, rate limits are per process, and
  circuit breakers are always per process. Run with Redis when using several gunicorn
  workers.
- **No CSRF token.** The refresh cookie is `SameSite=Lax`, is used only by
  `POST /auth/refresh` and `/auth/logout`, which also refuse a foreign `Origin` header, and refresh returns a token in the body that a cross-site
  page cannot read. All other endpoints use bearer tokens, which browsers never attach
  automatically.
- **Report charts need Chrome or Chromium** (kaleido). Without it, or with
  `REPORT_CHARTS_ENABLED=false`, the PDF is still produced (ReportLab) but without charts.
