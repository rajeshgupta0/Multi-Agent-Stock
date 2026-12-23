# Demo script (about 9 minutes)

## Before the demo

1. Start the app and sign in once, so that you know the server and the database work.
2. Run a full research for **INFY (NSE)** and **AAPL (NASDAQ)** with the demo account. These finished
   runs are the backup, so check that both reports open.
3. Leave the watchlist empty except for one company. Close other tabs and set the zoom to 110%.
4. Have one downloaded PDF ready in a folder.

A run usually takes under a minute; news is the slowest part
([measured times](evaluation-report.md)).

## The demo

| Time | Step | Click | Say |
| --- | --- | --- | --- |
| 0:00 | Introduction | Landing page | "StockSage collects market data, lets four agents analyse it, and writes a report in which every number has a source. It describes the past. It gives no investment advice." |
| 0:45 | Login | **Sign in**, enter the demo account | "Passwords are stored only as a hash. Every user sees only their own research." |
| 1:15 | Stock search | Type `Infosys`, show the list, choose **INFY, NSE** | "The same company is listed in India and in New York. We keep the listings apart, because rupees and dollars must never be mixed." |
| 2:00 | Data collection | Stock page: chart, then the source line under it | "Prices are checked for duplicates, gaps and impossible values. The time we retrieved the data is shown apart from the trading date." |
| 2:45 | Agent execution | **Start full research** | "One request starts a LangGraph workflow. Fundamental, Technical and News run at the same time. Risk waits, because it compares their results." |
| 3:15 | Agent execution | Point at the status rows | "If an agent fails, only that agent is retried. If it keeps failing, the run ends as Partial and says why. Nothing is invented to fill the gap." |
| 4:15 | Dashboard | **Summary**, then **Fundamentals** and **Technical** | "Revenue, margins, P/E and the peer comparison. Then price with moving averages, RSI and MACD. Python calculates all of it, not the AI." |
| 5:15 | Dashboard | **News**, open one article link | "Each article has its date, its sentiment and a link to the original." |
| 5:45 | Dashboard | **Risk** | "Volatility against the index, the largest fall, and three hypothetical scenarios. The last panel lists what is known, uncertain and missing." |
| 6:30 | Report | **Report** tab, open the report, click a number such as [1] | "Seven sections, A to G. The number jumps to the source, with its link and retrieval time. Conflicts show both sides; we never pick a winner." |
| 7:30 | Research history | **Research History** | "Every run is kept with its status and report. A second account would see none of this." |
| 8:00 | Download | **Download PDF**, open the file | "The same report as PDF or Markdown, stored in the database." |
| 8:30 | Close | [Evaluation report](evaluation-report.md) | "We compared our calculations with a second, independent implementation, and we tested what happens when agents fail. The report also lists what is not finished." |

## If something goes wrong

| Problem | Do this |
| --- | --- |
| A run takes longer than a minute | "News sources are free and can be slow. Here is one that already finished." Open **Research History** and the finished INFY run. The live run continues in the background |
| The run ends as Partial | Show it: open the reason. This is the designed behaviour |
| "The data provider is busy" | Stored prices stay visible with their retrieval time. Continue with the finished run |
| No internet | Finished runs and reports still open, because they are in the database. Only the article links do not work |
| The app does not start | Show the sample reports in [sample-reports](sample-reports/) and the pictures in the [user guide](user-guide.md) |

## Likely questions

- **Why does Risk not run in parallel?** It compares the other three, so it needs their checked
  outputs. See [agents.md](agents.md#design-decision-why-three-agents-in-parallel-and-risk-after-them).
- **What does the AI do?** It may only explain numbers that Python calculated. Text with a new
  number or with advice is rejected. Without an AI key, fixed templates write the text. If you demo
  without a key, say so.
- **How do you know the numbers are right?** [verification-report.md](verification-report.md):
  the same formulas, written a second time with plain loops, on real INFY and AAPL data.
- **What is a contradiction?** Only when two agents report the same fact differently. A rising price
  with falling profit is called "divergent signals".
- **Is it deployed?** Not yet. The configuration is ready, the hosting accounts are missing.
