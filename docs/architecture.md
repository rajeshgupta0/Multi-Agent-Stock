# Architecture

StockSage is a React single-page app, a FastAPI backend and a PostgreSQL database. Research runs
are executed by a LangGraph workflow that coordinates four agents and then builds a report.

```mermaid
flowchart LR
    U[User's browser] -->|HTTPS| F[React app]
    F -->|"/api/v1, JSON and SSE"| A[FastAPI]
    A --> P[(PostgreSQL)]
    A -.->|"optional: queue, rate limits, cache"| R[(Redis)]
    R -.-> W[Research worker]
    A --> S[LangGraph Supervisor]
    W -.-> S
    S --> G1[Fundamental]
    S --> G2[Technical]
    S --> G3[News and Sentiment]
    G1 & G2 & G3 --> G4[Risk]
    G4 --> C[Consolidated result]
    C --> B[Report builder]
    B --> P
    A --> D["Data providers: yfinance, GDELT, and optional keyed sources"]
    G1 & G2 & G3 & G4 -.->|"explains given numbers only"| L[LLM provider]
    B -.-> L
```

Dotted lines are optional: without Redis, runs execute inside the API process; without an LLM key,
summaries come from fixed templates.

## A research run

```mermaid
sequenceDiagram
    actor User
    participant React
    participant API as FastAPI
    participant DB as PostgreSQL
    participant Sup as Supervisor
    participant Ag as Agents
    participant Rep as Report builder
    User->>React: Start research
    React->>API: POST /research (one request)
    API->>DB: research_tasks row, status queued
    API-->>React: 202 with task_id
    API->>Sup: run in the background
    React->>API: GET /research/{id}/events (SSE)
    Sup->>DB: load and validate prices, profile, statements, news
    par independent analyses
        Sup->>Ag: Fundamental
    and
        Sup->>Ag: Technical
    and
        Sup->>Ag: News and Sentiment
    end
    Ag-->>Sup: outputs, validated against their schemas
    Sup->>Sup: retry temporary failures, mark the rest unavailable
    Sup->>Ag: Risk, with whatever is available
    Sup->>DB: agent_results, conflicts, consolidated result
    Sup->>Rep: generate_report
    Rep->>DB: research_reports and source_documents
    API-->>React: status updates, then done
    React->>API: GET report, PDF or Markdown
```

## Database: the six main tables

Generated from the models with `python -m scripts.er_diagram`.

```mermaid
erDiagram
    users ||--o{ saved_stocks : user_id
    users ||--o{ research_tasks : user_id
    research_tasks ||--o{ research_tasks : rerun_of
    research_tasks ||--o{ agent_results : task_id
    research_tasks ||--o{ source_documents : task_id
    research_tasks ||--o{ research_reports : task_id
    users ||--o{ research_reports : user_id
    users {
        uuid user_id PK
        citext email
        text password_hash
        text full_name
        boolean is_active
        datetime created_at
        datetime updated_at
        datetime last_login_at
    }
    saved_stocks {
        uuid id PK
        uuid user_id FK
        uuid security_id FK
        text note
        datetime added_at
    }
    research_tasks {
        uuid task_id PK
        uuid user_id FK
        uuid security_id FK
        text status
        text analysis_period
        array requested_agents
        datetime started_at
        datetime completed_at
        text error
        datetime created_at
        jsonb progress
        jsonb agent_outputs
        jsonb supervisor_output
        jsonb report_summary
        jsonb data_snapshot_ids
        integer llm_tokens_used
        uuid rerun_of FK
    }
    agent_results {
        uuid id PK
        uuid task_id FK
        text agent_name
        text agent_version
        text status
        datetime started_at
        datetime finished_at
        integer duration_ms
        text error
        jsonb output
    }
    source_documents {
        uuid source_id PK
        uuid task_id FK
        text source_type
        text title
        text source_name
        text url
        datetime published_at
        datetime retrieved_at
        array used_in_sections
        text url_check_status
        datetime url_checked_at
    }
    research_reports {
        uuid report_id PK
        uuid task_id FK
        uuid user_id FK
        integer version
        text status
        text error
        jsonb report_json
        text markdown
        blob pdf
        datetime generated_at
        text generator_version
        integer llm_tokens_used
        numeric citation_coverage
        numeric completeness
    }
```

| Name in the project document | Table | Note |
| --- | --- | --- |
| Users | `users` | |
| Research Tasks | `research_tasks` | |
| Agent Results | `agent_results` | renamed from `agent_runs` in migration 0013; one row per attempt |
| Source Documents | `source_documents` | added in migration 0013 |
| Research Reports | `research_reports` | replaces `reports` in migration 0013; one row per version |
| Saved Stocks | `saved_stocks` | renamed from `watchlist_items` in migration 0013; the API path is still `/watchlist` |

Other tables: `user_preferences`, `refresh_tokens`, `securities`, `price_bars`,
`company_profiles`, `financial_statements`, `news_articles` and `data_fetch_log`.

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
- Rate limits: login/register are limited per (IP, email) and per IP. The limiter is in-memory
  per process, or shared through Redis when `REDIS_URL` is set.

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
  paint by `/theme-init.js`.

## User-owned data

`saved_stocks`, `user_preferences`, `research_tasks` and `research_reports` belong to a user. Every service query
filters by the authenticated `user_id`. Another user's row returns `404`, never `403`. Each
resource has explicit isolation tests (`tests/integration/test_user_data.py`).

## Interrupted runs

A run that stays queued or running for more than 25 minutes has lost its process, for example in a
restart. The next request of its owner marks it as failed with a clear message
(`research_service.expire_stale`), so it cannot block a new run of the same company.

## Deployment

Vercel or nginx serves the web app and forwards `/api` to the API on the same origin. See
[deployment.md](deployment.md).

## Market data providers

See [data-sources.md](data-sources.md). `providers/registry.py` chooses a provider by capability
and exchange, with a fallback order. `providers/http.py` handles timeouts, retries and the TTL
cache. `services/search_service.py` searches the local `securities` table (filled from official
listing files) before asking providers.
