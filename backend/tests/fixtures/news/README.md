# News fixtures — SYNTHETIC TEST DATA

**These are hand-written mock HTTP responses, not real news.** Each file follows the response
format of one source (NewsAPI.org, Finnhub, GDELT DOC 2.0, SEC EDGAR submissions, an RSS/Atom
feed, yfinance). The headlines, URLs and dates are invented to exercise the parsing, relevance,
de-duplication and classification rules. They are not reports about any real company. Tests
serve them through `httpx.MockTransport`; app code never loads them.

All dates sit in late November / early December 2026. The tests pin "now" to
2026-12-04T12:00:00Z.

| File | Source format | Exercises |
| --- | --- | --- |
| `newsapi_infosys.json` | NewsAPI `/v2/everything` | alias match, tracking params, `[Removed]`, irrelevant item, near-duplicate |
| `gdelt_infosys.json` | GDELT DOC `artlist` JSON | `seendate` parsing, a duplicate of a NewsAPI story |
| `gdelt_error.txt` | GDELT plain-text error | error handling |
| `finnhub_infy.json` | Finnhub `/company-news` | company-filtered items; the one without an alias must be rejected |
| `sec_tickers.json` | SEC `company_tickers_exchange.json` | CIK lookup |
| `sec_submissions_infy.json` | SEC `submissions/CIK…json` | form filter (8-K/10-Q/10-K/6-K), window filter |
| `nse_announcements.xml` | RSS 2.0 (exchange-wide) | only this company's announcements kept |
| `ir_feed.atom` | Atom | investor-relations feed parsing |
| `labelled_sentiment.json` | own format | 24 invented headlines with hand-assigned sentiment labels, to measure accuracy |
| `yfinance_news.json` | yfinance `get_news()` | current `content` shape |
| `tcs_newsapi.json` | NewsAPI | ambiguous ticker "TCS" false positives |
