# StockSage: project report

AI-powered multi-agent system for market analysis and research. State: 2026-12-23.

> For research and educational purposes only. Not investment advice.

## 1. Introduction

Researching a listed company means collecting prices, financial statements and news from several
places, calculating ratios and indicators, and judging how reliable all of it is. A single language
model can write such a report quickly, but it can also invent numbers and sources.

StockSage divides the work. Python code collects, checks and calculates. Four agents each analyse one
aspect. A Supervisor coordinates them, and a report module writes down the results with their
sources. A language model may explain the numbers but never produce them.

## 2. Objectives

1. Search companies on NSE, BSE, NYSE and Nasdaq and collect validated data in the right currency.
2. Analyse them with four independent agents: Fundamental, Technical, News and Sentiment, Risk.
3. Coordinate the agents so that the failure of one does not stop the others.
4. Produce a report in which every number and fact can be traced to a source with a retrieval time.
5. Show missing data and conflicting findings openly.
6. Keep each user's research private.

Predictions, price targets and buy or sell advice are not objectives. The system excludes them.

## 3. Architecture

```mermaid
flowchart LR
    U[Browser: React app] -->|JSON and live updates| A[FastAPI]
    A --> S[LangGraph Supervisor]
    S --> F[Fundamental] & T[Technical] & N[News and Sentiment]
    F & T & N --> R[Risk]
    R --> C[Consolidated result] --> B[Report builder]
    A --- P[(PostgreSQL)]
    B --> P
    A --> D[Data providers]
    F & T & N & R -.->|explains given numbers| L[LLM, optional]
```

The browser sends one request to start a run and then follows its status. More diagrams, including the
sequence of a run: [architecture.md](architecture.md).

## 4. Technologies

| Area | Used |
| --- | --- |
| Frontend | React 18, TypeScript, Vite, TanStack Query, Zustand, Tailwind CSS, Plotly |
| Backend | Python, FastAPI, SQLAlchemy 2 (async), Alembic, Pydantic 2 |
| Calculation | pandas, NumPy |
| Agents | LangGraph for the workflow, FinBERT for sentiment, optional LLM (Anthropic by default) |
| Database | PostgreSQL 16; Redis optional |
| Reports | ReportLab (PDF), Plotly with Kaleido (charts) |
| Tests | pytest, Hypothesis, Vitest, Playwright, Locust |

## 5. Implementation by module

**Module 1, accounts.** Passwords are hashed with Argon2. Access tokens are short-lived JWTs; refresh
tokens are rotated and stored as hashes. Users set their markets and analysis period and keep a
watchlist.

**Module 2, market data.** Providers share one interface, so a source can be replaced. Price rows are
checked for duplicates, missing values, impossible prices and gaps. Problems are reported and never
filled in. Every record has its source and retrieval time, apart from the trading date.

**Module 3, Fundamental agent.** Growth, margins, debt, P/E, P/B and ROE from the statements, their
history, and a comparison with peer companies. If the statements use another currency than the share
price, a dated exchange rate with its source is applied.

**Module 4, Technical agent.** SMA, EMA, RSI, MACD with crossovers, volatility and trend. An
indicator without enough history is reported as such.

**Module 5, News and Sentiment agent.** Filters articles for relevance, groups reports of the same
story, detects events, labels sentiment and compares amounts between sources. A claim that rests on
one weak source or on contradicting sources is marked "Could not be verified".

**Module 6, Risk agent.** Volatility against the market index, the largest fall from a peak, five
rule-based financial risks with evidence, sector risks, gaps in the data, and three hypothetical
scenarios. A documented points rule gives the overall level.

**Module 7, Supervisor.** Section 8.

**Module 8, reports.** Seven sections, A to G, built from stored values. Each factual statement needs
a source or a metric, or the report cannot be built. Reports are stored as versions with PDF and Markdown.

**Module 9, dashboard.** One page per run brings together summary, charts, news, risks and report.
Around it: history, saved stocks, comparison, glossary and methodology.

**Module 10, testing and deployment.** Sections 9 and 10.

## 6. Database design

| Table | Content |
| --- | --- |
| `users` | Account with email and password hash |
| `saved_stocks` | A user's watchlist |
| `research_tasks` | One run: request, progress, consolidated result |
| `agent_results` | One row per attempt of an agent, with duration, error and output |
| `source_documents` | Sources of a run with link, publication date and retrieval time |
| `research_reports` | Versions of the report: structured data, Markdown, PDF, quality figures |

Every query on user data filters by the signed-in user. The diagram with all columns is in
[architecture.md](architecture.md#database-the-six-main-tables).

## 7. Agent design

All agents follow one contract: typed input, typed output, no exceptions to the outside. A failed
agent returns the reason. Each metric carries its formula, period and inputs.

The language model is limited in three ways:

- It receives calculated values and may only describe them.
- A check compares every number in its text with the given values. A new number, a forecast or advice
  leads to one more attempt and then to a fixed template.
- News text is treated as untrusted, so that instructions hidden in an article are not followed.

Without an LLM key, all texts come from templates. Every result in this report was produced that way.

## 8. LangGraph workflow

1. Identify the company.
2. Run Fundamental, Technical and News at the same time.
3. Validate the outputs. Retry an agent after a temporary error, at most twice; after an invalid or
   empty output, once.
4. Mark an agent that still fails as unavailable, with the reason.
5. Run Risk with whatever is available. It compares the other agents, so it has to wait for them.
6. Compare the findings and record conflicts with both sides.
7. Build the consolidated result, then the report.

A run is "completed" only when all requested agents and the report succeeded. Details:
[supervisor-workflow.md](supervisor-workflow.md).

## 9. Testing and evaluation

### Tests

| Suite | Result on 2026-12-23 |
| --- | --- |
| Backend: unit, contract, integration, verification | 705 passed, 3 skipped |
| Frontend components | 143 passed |
| Browser (Playwright), stored real data | 16 passed |
| Browser, full workflow with live data | INFY and AAPL passed |
| Ruff, mypy, ESLint, TypeScript | no findings |

The three skipped tests need live data or the real FinBERT model and are run by hand.

| Backend code coverage | agents | supervisor | reports | services | validation |
| --- | --- | --- | --- | --- | --- |
| Lines | 96.2% | 93.4% | 96.9% | 95.0% | 99.0% |

### Calculations

Indicators and ratios were recalculated by a second implementation that uses plain Python loops, on
stored real data for INFY and AAPL. All 36 checks of the Fundamental and Technical figures and all 17
of the Risk figures agree within the tolerance ([verification-report.md](verification-report.md)).

### Evaluation

Five runs with live data on 2026-12-23: INFY, TCS and RELIANCE on NSE, AAPL and MSFT on Nasdaq. Method,
results per company and all gaps: [evaluation-report.md](evaluation-report.md).

| # | Metric | Result |
| --- | --- | --- |
| 1 | Calculation accuracy | 53 of 53 checks |
| 2 | Citation coverage | 100% of fact and calculated statements |
| 3 | Citation correctness | 66 of 66 links open; 4 more refuse automated checks. Whether a source supports its statement: not measured, needs an LLM |
| 4 | Agent completion | 20 of 20 |
| 5 | Error recovery | 7 of 7 injected failures |
| 6 | Response time | median 38.4 s, 90th percentile 42.7 s |
| 7 | Cost per run | $0, because no LLM was used |
| 8 | Report completeness | 85.7%: six of seven sections, as no official news source is configured |

News takes most of the time: 33.1 s in the median, against 1.4 s for Fundamental and less than 0.2 s for
Technical and Risk.

### Other measurements

- **Load:** 20 simulated users for 60 seconds on one local process: 1,741 requests, none failed
  ([load-test.md](load-test.md)).
- **Accessibility:** 100 points in Lighthouse on the audited pages, measured on 2026-12-11
  ([lighthouse.md](lighthouse.md)).
- **FinBERT:** 24 of 24 labels right on headlines written for this test. They are invented and
  deliberately clear, so this shows that the pipeline works, not how good it is on real news.

## 10. Deployment

**The system is not deployed.** Images, server configuration, hosting files, automatic deployment and
a test script for the live site are prepared. The hosting accounts and secrets must be created by the
project owner. The suggested setup is Vercel for the web app, Render for the API and Neon for the
database. HTTPS can be shown only then. The steps, and what has and has not been tested, are in
[deployment.md](deployment.md).

## 11. Limitations

- No LLM key was available. AI-written text, the source support check and AI cost are not measured.
- No official announcement source is configured, so the news section of every live report is partial.
- Prices and statements come from Yahoo Finance through an unofficial client. Values can be missing or late.
- The evaluation covers five runs. The figures describe those runs, not the system in general.
- Peers come from a short hand-made list when too few companies of the industry are stored.
- FinBERT needs more memory than small free hosts are expected to offer.
- Past data does not say what will happen next.

## 12. Future work

1. Deploy, and run the smoke test against the live address.
2. Add an LLM key; measure text quality, source support and cost.
3. Connect official sources: SEC filings, exchange and company announcements.
4. Measure sentiment on real, independently labelled headlines.
5. Shorten the news step, the slowest part of a run.
6. Evaluate more companies and repeat the runs.

## 13. Data sources

| Source | Used for |
| --- | --- |
| [Yahoo Finance](https://finance.yahoo.com), through yfinance | Prices, profiles, statements, exchange rates, news |
| [GDELT](https://www.gdeltproject.org) | News |
| [NSE](https://www.nseindia.com), [Nasdaq Trader](https://www.nasdaqtrader.com) | Lists of companies |
| [SEC EDGAR](https://www.sec.gov/edgar), Financial Modeling Prep, NewsAPI, Finnhub, announcement feeds | Supported, not configured |

Limits, terms and fallback order: [data-sources.md](data-sources.md). FinBERT is the model
[ProsusAI/finbert](https://huggingface.co/ProsusAI/finbert).
