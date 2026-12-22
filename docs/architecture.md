# Architecture

_Status: skeleton. Filled in as modules land._

## Components

- **Frontend** (`frontend/`): React 18 + Vite SPA. TanStack Query for server state, Zustand for
  auth state (the access token is kept in memory only).
- **Backend** (`backend/app/`): FastAPI under `/api/v1`. Routers stay thin; business logic lives
  in `services/`; data sources sit behind provider interfaces in `providers/`.
- **Database**: PostgreSQL 16 through async SQLAlchemy 2.0 + asyncpg; schema managed by Alembic.
- **Agents** (`backend/app/agents/<agent>/`): Fundamental, Technical, News & Sentiment and
  Risk. Each has Pydantic input/output models in `schemas.py`.
- **Supervisor** (`backend/app/supervisor/`): the LangGraph workflow that runs the agents, retries,
  records conflicts and hands one `ConsolidatedResearch` to **Reports** (`backend/app/reports/`).
- **LLM client** (`backend/app/llm/`): provider-agnostic, configured by `LLM_PROVIDER` /
  `LLM_MODEL` / `LLM_API_KEY`. It only explains numbers computed in Python.

## Cross-cutting

- **Errors**: every error is `{"error": {"code", "message", "details"}}` (see `app/core/errors.py`).
- **Request IDs**: `X-Request-ID` is accepted or generated, echoed in the response and bound to
  every log line.
- **Logging**: structlog, JSON lines by default. Passwords, tokens and API keys are never logged.
- **Config**: `app/core/config.py` (pydantic-settings). The app refuses to start without a
  `JWT_SECRET` of at least 32 characters.

## Authentication

- Access token: JWT (HS256 by default), 15 minutes, claims `sub`, `type="access"`, `iat`, `exp`,
  `jti`. It is sent as `Authorization: Bearer`.
- Refresh token: an opaque string from 64 random bytes, sent as an httpOnly cookie scoped to
  `/api/v1/auth`. Only its SHA-256 is stored. It rotates on every refresh. Presenting a token
  that was already rotated revokes all of the user's refresh tokens (reuse detection).
- Passwords: argon2id via argon2-cffi.
- Rate limits: login/register are limited per (IP, email) and per IP. The limiter is in-memory,
  per process. Use a Redis-backed limiter before running several workers.

## Frontend session handling

- The access token lives only in memory (Zustand `store/auth.ts`). A reload loses it, so on app
  load `RootShell` calls `POST /auth/refresh` once, using the httpOnly cookie, to restore the
  session silently.
- `api/client.ts` attaches the Bearer token. On a `401` it refreshes once and retries once. If
  the refresh fails it clears the session, shows a "Session expired" toast and redirects to
  `/login`.
- Refresh is single-flight: concurrent `401`s share one `/auth/refresh` call. Two parallel
  refreshes with the same cookie would look like token theft to the backend's reuse detection.
  Two *tabs* refreshing at the same instant can still trip it (both tabs get signed out). That is
  accepted for now.
- Route guards: `RequireAuth` (workspace pages) and `GuestOnly` (login/register).
- Theme: light/dark toggle saved to `localStorage` (`stocksage-theme`), applied before first
  paint by a small inline script in `index.html`.

## User-owned data

`watchlist_items`, `user_preferences` and `research_tasks` belong to a user. Every service query
filters by the authenticated `user_id`. Another user's row returns `404`, never `403`. Each
resource has explicit isolation tests (`tests/integration/test_user_data.py`).

## Market data providers

See [data-sources.md](data-sources.md). `providers/registry.py` chooses a provider by capability
and exchange, with a fallback order. `providers/http.py` handles timeouts, retries and the TTL
cache. `services/search_service.py` searches the local `securities` table (filled from official
listing files) before asking providers.
