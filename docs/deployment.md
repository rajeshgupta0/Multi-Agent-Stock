# Deployment

**Status: prepared, not deployed.** The files are in the repository. The hosting accounts and
secrets have to be created by the project owner, so there are no live URLs yet. What has and has
not been tested is listed [at the end](#what-has-been-tested).

## Hosting choice

| Part | Suggested host | Why |
| --- | --- | --- |
| Web app | Vercel | Serves the built files over HTTPS and forwards `/api` to the backend |
| API | Render, free web service | Runs our own Docker image; has deploy hooks |
| PostgreSQL | Neon, free plan | Render's free database expires after 30 days, Neon's does not have that limit |

Plan limits, read from the hosts' documentation on 2026-12-23 unless marked:

| Host | Limit | What it means here |
| --- | --- | --- |
| Render free | Stops after 15 minutes without traffic | The first request afterwards is slow. A run that is cut off is marked "interrupted" after 25 minutes and can be started again |
| Render free | 750 hours a month per workspace | Enough for one service |
| Render free | 512 MB of memory (*not confirmed, check before you sign up*) | No FinBERT, no Chromium: `SENTIMENT_ENGINE=llm`, `REPORT_CHARTS_ENABLED=false` |
| Neon free | Sleeps after 5 minutes without queries | A short delay on the first query |
| Neon free | Storage limit (*check the current number*) | A report with its PDF takes up to about 0.4 MB |
| Vercel Hobby | Personal use; time limit for forwarded requests (*not confirmed*) | If the live progress stream is cut, the page asks every 2 seconds instead |

### Sentiment without FinBERT

`SENTIMENT_ENGINE` is `llm`, `finbert` or `both`. Unset, it is `llm` in production and `both`
elsewhere. FinBERT is loaded only when it is enabled and first needed.

| Value | Needs | Trade-off |
| --- | --- | --- |
| `llm` | `LLM_API_KEY` | Little memory; costs tokens; no second opinion |
| `finbert` | an image built with `WITH_FINBERT=true` and more memory | No cost per article; it only labels sentiment |
| `both` | both of the above | The two models are compared and disagreements are shown |

With `llm` and no key, articles are listed without a sentiment label.

## Steps

Do these in order. Type secrets only into the hosts' own pages. Button names can change.

### 1. Database (Neon)

1. Sign up at neon.com and create a project with PostgreSQL 16.
2. Open **Connect**, turn **Connection pooling** off, and copy the connection string.
   Use it exactly as shown; the app converts it.

### 2. API (Render)

1. Sign up at render.com with GitHub and allow access to this repository.
2. Click **New → Blueprint** and choose the repository. Render reads `render.yaml`.
3. Fill in the values it asks for:
   - `DATABASE_URL`: the Neon connection string
   - `FRONTEND_ORIGIN`: `http://localhost:5173` for now; step 3 changes it
   - `ADMIN_EMAILS`: your sign-in email, to open `/admin/metrics`
   - `LLM_API_KEY`: your Anthropic key (without it, texts come from fixed templates)
   - `SEC_USER_AGENT`, `NEWSAPI_KEY`, `FINNHUB_API_KEY`: optional, can stay empty
4. Apply it and wait until the service is live. Render generates `JWT_SECRET`.
5. Open `/api/v1/health` on the service address. It must show `"db":"ok"`.

Database migrations run once at each start, before the server accepts requests.

### 3. Web app (Vercel)

1. In `frontend/vercel.json`, replace `backend-host-not-set.invalid` with your Render host name
   and merge that through a pull request. The placeholder is there on purpose: a guessed name
   could belong to somebody else, who would then receive the logins.
2. Sign up at vercel.com with GitHub and import the repository.
3. Set **Root Directory** to `frontend`, and allow files outside it (the build reads `docs/`).
4. Add the environment variable `VITE_API_URL` with the value `/api/v1`, then deploy.
5. Copy the site address. In Render, set `FRONTEND_ORIGIN` to it, without a slash at the end.

### 4. Companies and demo account

On your own computer, in `backend/`, in a terminal window you close afterwards:

```powershell
$env:DATABASE_URL = Read-Host "Neon connection string"
$env:DEMO_EMAIL = "demo@example.com"
$env:DEMO_PASSWORD = Read-Host "Password for the demo account"
.venv\Scripts\python -m scripts.seed --download
```

This loads the NSE, Nasdaq and NYSE listings and creates the demo account. It adds no prices or
news. The BSE file has to be downloaded by hand (see [data-sources.md](data-sources.md)).

### 5. Check the live site

```powershell
.venv\Scripts\python -m scripts.smoke_test_deployed https://YOUR-SITE.vercel.app
```

It tests health, HTTPS, the HTTP redirect, login, search, a full research run, the downloads, and
that a second account cannot see the first one's data. Both test accounts are deleted at the end.

### 6. Automatic deployment

1. Render: in the service settings, copy the **Deploy Hook** address.
2. Vercel: in the project's Git settings, create a deploy hook for `main` and copy its address.
   Turn off automatic builds there, so that only the hook deploys.
3. GitHub: **Settings → Secrets and variables → Actions**. Add `RENDER_DEPLOY_HOOK_URL` and
   `VERCEL_DEPLOY_HOOK_URL`.

After that, a merge into `main` deploys both parts, but only when all CI jobs pass. Without these
secrets the deploy job does nothing.

## Environment variables

`.env.example` lists every setting with its default. These matter in production:

| Variable | Where | Secret | Value |
| --- | --- | --- | --- |
| `DATABASE_URL` | Render | **yes** | Neon connection string |
| `JWT_SECRET` | Render | **yes** | Generated by Render; at least 32 characters |
| `LLM_API_KEY` | Render | **yes** | Anthropic key |
| `NEWSAPI_KEY`, `FINNHUB_API_KEY`, `FMP_API_KEY` | Render | **yes** | Optional data sources |
| `SEC_USER_AGENT` | Render | personal | Name and email, required by the SEC |
| `ADMIN_EMAILS` | Render | personal | Who may open `/admin/metrics` |
| `FRONTEND_ORIGIN` | Render | no | Exact site address |
| `ENVIRONMENT`, `COOKIE_SECURE`, `COOKIE_SAMESITE`, `HSTS_ENABLED` | Render | no | Set in `render.yaml` |
| `FORWARDED_ALLOW_IPS`, `DB_POOL_SIZE`, `DB_MAX_OVERFLOW` | Render | no | Set in `render.yaml` |
| `SENTIMENT_ENGINE`, `REPORT_CHARTS_ENABLED`, `WITH_CHARTS` | Render | no | Set in `render.yaml` |
| `LLM_INPUT_PRICE_PER_MTOK`, `LLM_OUTPUT_PRICE_PER_MTOK` | Render | no | Your price, for the cost metric |
| `VITE_API_URL` | Vercel | no | `/api/v1` |
| `RENDER_DEPLOY_HOOK_URL`, `VERCEL_DEPLOY_HOOK_URL` | GitHub Actions | **yes** | Deploy hooks |
| `DEMO_EMAIL`, `DEMO_PASSWORD` | your terminal | **yes** | Only while seeding |

Everything that starts with `VITE_` is visible to every visitor. Never put a key there.

## Security of the setup

- **Cookie**: the browser only talks to the site address, which forwards `/api` to Render. The
  login cookie therefore belongs to the site itself: `Secure`, `HttpOnly`, `SameSite=Lax`.
  Calling Render directly would need `SameSite=None`, a cross-site cookie that some browsers
  block. The app supports it (`COOKIE_SAMESITE=none`), but it is not the suggested setup.
- **HTTPS**: the site and the API send HSTS. The smoke test checks HTTPS and the redirect.
- **Caching**: API answers are sent with `no-store` (report files with `private`), so the
  forwarding host may not keep them for other visitors.
- **CORS**: only the exact origins in `FRONTEND_ORIGIN` are allowed. The app does not start with
  `*` (`tests/unit/test_config.py`). Refresh and logout also check the `Origin` header.
- **Rate limits per address**: on Render the address comes from a header that a client can forge,
  so this limit is only a first barrier there. The limits per account do not depend on it.
- **Logs**: JSON with request and task ids; passwords, tokens and keys are removed
  ([security.md](security.md)).

## Alternative: one server with Docker

`docker-compose.prod.yml` describes the whole site on one machine: nginx with the web app, the API
with two workers, a separate worker for research runs, Redis, PostgreSQL, and a daily backup.

```bash
# .env.prod (never commit it): POSTGRES_PASSWORD, JWT_SECRET, FRONTEND_ORIGIN, optional API keys
docker compose -f docker-compose.prod.yml --env-file .env.prod up -d --build
docker compose -f docker-compose.prod.yml exec api python -m scripts.seed --download --dir /tmp/listings
```

It listens on port 8080 without TLS. Put a proxy with a certificate in front: the login cookie
needs HTTPS.

**Backups**: one dump a day in the `backups` volume, kept for seven days. Restore with:

```bash
docker compose -f docker-compose.prod.yml exec backup \
  pg_restore -h db -U stocksage -d stocksage --clean --if-exists /backups/FILE.dump
```

Copy the dumps to another machine as well; a volume does not survive the loss of the server.

## What has been tested

| Item | State |
| --- | --- |
| `smoke_test_deployed.py` | Passed on 2026-12-23 against a **local** server with real data. HTTPS was not covered |
| Production images, nginx, compose file | **Not tested yet.** The development PC has no Docker. The CI job `images` is written to build and start them |
| Backup and restore | **Not tested yet** |
| Render, Vercel and Neon settings | **Not tested yet**; they need the accounts |
