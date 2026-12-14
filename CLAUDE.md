# Project: StockSage — AI-Powered Multi-Agent System for Market Analysis and Research

## What we are building

A web app where a registered user searches a listed company (NSE, BSE, NYSE, Nasdaq), the system collects validated market data, four specialised agents analyse it (Fundamental, Technical, News & Sentiment, Risk), a Supervisor agent combines their structured outputs, and the user gets a sourced, timestamped research report saved to their personal history.

## Tech stack (do not substitute without asking)

- **Frontend:** React 18 + Vite + TypeScript, React Router, TanStack Query, Zustand (auth state), React Hook Form + Zod, Tailwind CSS, Plotly (react-plotly.js), Vitest + Testing Library, Playwright (e2e).
- **Backend:** Python 3.11+, FastAPI, SQLAlchemy 2.0 (async) + asyncpg, Alembic, Pydantic v2 + pydantic-settings, passlib[bcrypt] or argon2-cffi, python-jose or PyJWT, httpx, pandas, numpy, yfinance, tenacity (retries), structlog, pytest + pytest-asyncio.
- **Database:** PostgreSQL 16 (Docker). Redis optional for cache/rate limits.
- **LLM:** provider-agnostic client in `backend/app/llm/`, configured by env (`LLM_PROVIDER`, `LLM_MODEL`, API key). Default provider Anthropic.

## Repository layout

```
/backend/app/{core,db,models,schemas,api/v1,services,providers,agents,llm,validation,reports,utils}
/backend/tests/{unit,integration,fixtures}
/frontend/src/{api,components,features/{auth,search,stock,technical,fundamental,news,risk,research,watchlist,settings},hooks,lib,pages,store,types}
/docs/  (architecture.md, calculations.md, data-sources.md, api.md, agents.md)
docker-compose.yml, Makefile, .env.example
```

## Non-negotiable rules

1. **NEVER invent financial data, prices, news, ratios or sources.** If a value is unavailable, return `null` plus a reason (`"unavailable": "provider returned no balance sheet"`), and show "Not available" in the UI.
2. **NEVER use random or mock data in non-test code paths.** Fixtures with real historical data are allowed only under `backend/tests/fixtures` and must be labelled.
3. **All numerical calculations happen in Python (pandas/numpy).** The LLM only explains numbers it is given. It never computes them. Every LLM prompt must pass the computed values in, and instruct the model not to introduce new numbers or facts.
4. **Every piece of retrieved data carries provenance:** `source` (provider name), `source_url` where one exists, and `retrieved_at` (UTC, timezone-aware). `retrieved_at` is always separate from the trading date / publication date.
5. **Every agent has a Pydantic input model and output model** in `backend/app/agents/<agent>/schemas.py`. Agents live in separate packages and can be run and tested on their own.
6. **Technical indicators and risk metrics are descriptive of the past.** All user-facing text must avoid predictions, buy/sell/hold advice and price targets. Show the disclaimer: *"For research and educational purposes only. Not investment advice."*
7. **Users only see their own data.** Every query on user-owned tables filters by the authenticated `user_id`. Write a test for this on every user-owned resource.
8. **Passwords are hashed (bcrypt/argon2).** Never log passwords, tokens or API keys.
9. **Currency and exchange are stored with every price series** (INR for NSE/BSE, USD for NYSE/Nasdaq). Never mix currencies in one calculation.
10. **Handle insufficient data explicitly** (e.g. a 50-day SMA needs 50 valid closes; otherwise return `null` with reason `"insufficient_history"`).
11. **Type everything:** mypy-friendly Python type hints, TypeScript strict mode. No `any` unless commented why.
12. **Each feature ships with tests.** `make test` must pass before a task is considered done.
13. **Document every formula, period and threshold** in `docs/calculations.md` when you implement it.

## Commands

| Command        | Action                                                                 |
| -------------- | ---------------------------------------------------------------------- |
| `make dev`     | docker compose up (db) + backend (uvicorn --reload) + frontend (vite)  |
| `make test`    | backend pytest + frontend vitest                                       |
| `make lint`    | ruff + mypy + eslint + tsc --noEmit                                    |
| `make migrate` | alembic upgrade head                                                   |
| `make e2e`     | playwright tests                                                       |

## Coding conventions

- API under `/api/v1`. JSON errors follow `{"error": {"code": str, "message": str, "details": any}}`.
- Services contain business logic; routers stay thin.
- Providers implement an abstract interface so a data source can be swapped.
- Dates: store trade dates as `DATE`, timestamps as `TIMESTAMPTZ` (UTC). Frontend shows them in the user's local time zone, labelled.

## Additions for Modules 6 and 7

### Tech stack (additions)

- **Multi-agent orchestration:** `langgraph` (latest stable, pinned exactly in `backend/pyproject.toml`) for the Supervisor workflow. Reference: https://docs.langchain.com/oss/python/langgraph/overview
- `langchain-core` only where it is needed for LLM/tool integration with LangGraph; the provider-agnostic client in `backend/app/llm/` stays the way the app calls models.

### Repository layout (additions)

```
/backend/app/supervisor/{state.py, nodes.py, workflow.py, validation.py, errors.py, conflicts.py, consolidate.py}
```

### Non-negotiable rules (additions)

14. **The Supervisor only coordinates, validates, retries, detects conflicts and consolidates.** It never performs an agent's analysis itself, and it never writes the final report. Report generation is Module 8 (`backend/app/reports`).
15. **Git: work only on feature branches; never push directly to main; open a pull request.**
