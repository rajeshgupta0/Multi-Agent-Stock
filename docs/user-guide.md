# User guide

The pictures show the real app with stored INFY prices and statements from the test setup. That
setup has no news sources and no AI key, so those parts show their "not available" text.

> For research and educational purposes only. Not investment advice.

## From search to report in eight steps

### 1. Sign in

Create an account or sign in. The first sign-in asks for your markets (NSE/BSE or NYSE/Nasdaq) and
the analysis period. You can change both under **Settings → Preferences**.

![Sign-in page](screenshots/01-login.png)

### 2. Search for a company

Type a name or a ticker, for example *Infosys*, *TCS*, *Apple* or *MSFT*. The list shows the
exchange of every match. INFY on NSE and INFY on NYSE are different listings in different
currencies.

![Search results](screenshots/02-search.png)

### 3. Look at the stock and start the research

The stock page shows the price history with its source and retrieval time. Click **Start full
research**. The browser sends one request to the FastAPI backend and gets a task number back.

![Stock page](screenshots/03-stock.png)

### 4. Watch the agents

The Supervisor collects the data and runs Fundamental, Technical and News at the same time, then
Risk, which needs their results. Each row shows Pending, Running, Retrying, Completed or
Unavailable. A failed agent is retried; the others keep running.

![Live progress](screenshots/04-progress.png)

### 5. Read the research dashboard

One page holds everything about the run: summary, conflicts between agents, and a tab per topic.

![Dashboard summary](screenshots/05-dashboard-summary.png)

| Tab | What it shows |
| --- | --- |
| [Fundamentals](screenshots/06-dashboard-fundamentals.png) | Revenue, earnings, margins, debt, P/E, P/B, ROE and their history |
| [Technical](screenshots/07-dashboard-technical.png) | Price with SMA and EMA, RSI, MACD, volume |
| [News](screenshots/08-dashboard-news.png) | Articles with date, sentiment and a link to the original |
| [Risk](screenshots/09-dashboard-risk.png) | Volatility, drawdown, financial and sector risks, scenarios, what is missing |
| [Report](screenshots/10-dashboard-report.png) | State of the report and its downloads |

### 6. Open the report

The report has seven sections, A to G. Numbers in brackets such as [1] jump to the source in
section G, with its link and retrieval time. A section without data says why.

![Report](screenshots/11-report.png)

### 7. Download it

**Download PDF** and **Download Markdown** give you the stored files, for example
`INFY_NSE_2026-12-22_report.pdf`. **Regenerate report** makes a new version from the same results.

### 8. Find it again

**Research History** lists your runs with their status and report. Only you can see them.

![Research history](screenshots/12-history.png)

## Task status

| Label | Meaning |
| --- | --- |
| Pending | The task is created and waiting |
| In Progress | Agents are running or the report is being written |
| Completed | All agents finished **and** the report is ready |
| Partial | Something is missing; the page names it and shows the rest |
| Failed | No usable result. The page gives the reason; you can run it again |

## Saved stocks and comparison

The **Watchlist** keeps companies with their last close, a small chart and a research button.
**Compare** puts two to four companies of the same currency side by side. Different currencies
cannot be mixed.

![Watchlist](screenshots/13-watchlist.png)

## Messages you may see

| Message | What to do |
| --- | --- |
| No company found | Check the spelling, or use the ticker; check the chosen markets |
| The data provider is busy | Wait a minute and try again. Stored data stays visible, marked as cached |
| StockSage cannot reach its database | A problem on the server. The banner disappears when it is solved |
| Not available: … | The source did not have this value. It is never estimated |
| The run was interrupted | The server restarted. Start the run again |

## For administrators

Accounts listed in `ADMIN_EMAILS` can open `/admin/metrics`: completion rates, response times,
citation coverage, link checks and AI cost over all runs, without any user data.

The words used in the app are explained on its **Glossary** page, the formulas under
**Methodology** and in [calculations.md](calculations.md).
