# Lighthouse results

Lighthouse 13.8, desktop preset, production build (`vite build` + `vite preview`), run on 2026-12-11 against the local stack. Signed-in pages were audited with a session for a local test account.

| Page | Accessibility | Performance | Best practices |
| --- | --- | --- | --- |
| `/` | 100 | 100 | 96 |
| `/login` | 100 | 100 | 96 |
| `/register` | 100 | 100 | 96 |
| `/glossary` | 100 | 78 | 96 |
| `/about` | 100 | 100 | 96 |
| `/nope` | 100 | 100 | 96 |
| `/workspace` | 100 | 100 | 100 |
| `/stock/NSE/INFY` | 100 | 76 | 100 |
| `/stock/NSE/INFY?tab=technical` | 100 | 75 | 100 |
| `/stock/NSE/INFY?tab=fundamentals` | 100 | 76 | 100 |
| `/stock/NSE/INFY?tab=news` | 100 | 74 | 100 |
| `/stock/NSE/INFY?tab=risk` | 100 | 72 | 100 |
| `/stock/NSE/INFY?tab=report` | 100 | 100 | 100 |
| `/compare?s=NSE:INFY,NSE:TCS` | 100 | 78 | 100 |
| `/research` | 100 | 100 | 100 |
| `/reports` | 100 | 100 | 100 |
| `/watchlist` | 100 | 100 | 100 |
| `/settings/preferences` | 100 | 100 | 100 |

Notes:

- Accessibility is 100 on every page audited (target ≥ 95). Fixes made during the audit: text contrast (slate-400/500 → slate-600 on light backgrounds), a data-table alternative under every chart, aria labels on charts and sparklines.
- Pages with charts score 72–78 for performance because Plotly (the finance partial bundle, ~1.25 MB) is downloaded when a chart first appears. It is a separate lazily-loaded chunk, so pages without charts score 100.
- Best practices is 96 on public pages because the app's session-restore call (`POST /auth/refresh`) logs an expected 401 in the console when nobody is signed in.

Re-run: start the backend and `npm --prefix frontend run preview -- --port 5173`, then `npx lighthouse http://localhost:5173/<page> --preset=desktop --only-categories=accessibility,performance,best-practices`.
