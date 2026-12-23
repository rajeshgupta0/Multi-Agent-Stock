# Calculations

Every formula, look-back period and threshold is documented here when it is implemented
(CLAUDE.md rule 13). All calculations run in Python (pandas/numpy). The LLM never computes values.

For each metric, record: formula, inputs and period, insufficient-data rule, currency handling,
interpretation notes (descriptive of the past, not predictive), and tests.

---

## Data validation (OHLCV price bars)

Implementation: `backend/app/validation/ohlcv.py` → `validate_ohlcv(df) -> (clean_df, ValidationReport)`.
Tests: `backend/tests/unit/test_ohlcv_validation.py` (synthetic fixtures in
`backend/tests/fixtures/ohlcv/`).

**Core rule: prices are never invented.** No forward-fill, interpolation, back-fill or
synthetic bars. Problems are *flagged* on the row and summarised in the report. Only two kinds
of rows are dropped: those whose date cannot be parsed (reported in `invalid_dates`) and
duplicates of a date (one row is kept, see step 3).

| Step | Rule | Outcome |
| --- | --- | --- |
| 1. Schema | Required columns `date, open, high, low, close, volume` (`adj_close` optional). Values are coerced to numbers; anything non-numeric becomes null. Dates are parsed per value: a timezone-aware timestamp is first converted to the **exchange's local time zone** (`Asia/Kolkata` for NSE/BSE, `America/New_York` for NYSE/Nasdaq), then the date is taken. | Missing columns → `is_usable=false`. Unparseable dates → dropped, listed in `invalid_dates`. |
| 2. Order | Sorted ascending by date (stable). | `was_unsorted` reported. |
| 3. Duplicates | Several rows for one date. If all value columns are identical, one is kept. If they conflict, the **last-retrieved** row is kept (by `retrieved_at`, or the last in input order if there is none). | `duplicates[]` with `date, count, kind (identical/conflict)`. Conflicts flagged `duplicate_conflict`. |
| 4. Missing values | Reported per column with dates. Missing `close` → flag `missing_close`; the row is kept but `usable=false`, so it is excluded from indicator calculations. Missing `open/high/low` → kept, flagged `missing_open/high/low`. Missing volume → null, flagged `missing_volume`. | `missing{column: [dates]}` |
| 5. Consistency | `high ≥ low`. `open` and `close` must lie in `[low × (1 − t), high × (1 + t)]` with tolerance **t = 0.5%** (`ValidationConfig.ohlc_tolerance`), to allow for raw vs adjusted basis rounding. Every price must be `> 0`. Volume must be `≥ 0`. | Flags `inconsistent_ohlc` (high<low or open/close out of range), `non_positive_price` (row `usable=false`), `negative_volume` (the volume is set to null, never kept). Each issue listed in `inconsistent[]`. |
| 6. Outliers | Daily return `close_t / close_prev − 1`, using the previous valid close. If `|return| > 40%` (`extreme_move_threshold`) → flag `extreme_move`. The row is **not removed**: it could be a split or a data error and needs review. | `extreme_moves[]` with previous close, close, return %. |
| 7. Gaps | Daily data only. For consecutive bars, count the business days (Mon–Fri) strictly between them (`numpy.busday_count − 1`). More than **5** → reported. Exchange holidays are not modelled, which is why the threshold is above a normal holiday cluster. No bars are invented. | `gaps[]` with `start, end, missing_business_days`. |
| 8. Score | See below. | `quality_score`, `is_usable`. |

### Quality score (0–100)

```
row_penalty  = Σ over kept rows of min(1, Σ weight(flag))  +  number of rows dropped for invalid dates
gap_penalty  = min(20, 2 × number of reported gaps)
quality      = floor(clamp(100 − 100 × row_penalty / total_input_rows − gap_penalty, 0, 100))
```

| Flag | Weight |
| --- | --- |
| `missing_close`, `non_positive_price`, `inconsistent_ohlc` | 1.0 |
| `duplicate_conflict` | 0.5 |
| `missing_open`, `missing_high`, `missing_low`, `missing_volume`, `negative_volume`, `extreme_move` | 0.25 |

`valid_rows` counts rows with none of `missing_close`, `non_positive_price` or `inconsistent_ohlc`.

`is_usable` is false when there is no row with a usable close, or when `quality < 50`. The
reason is always given. With no data at all, the reason is "provider returned no price history".

### Storage and serving

- Bars are stored in `price_bars` on a **raw** price basis (`price_basis='raw'`). The provider's
  split/dividend-adjusted close is kept alongside in `adj_close`. The basis is requested
  explicitly from yfinance (`auto_adjust=False`) and recorded.
- Each bar carries `currency` (INR for NSE/BSE, USD for NYSE/Nasdaq), `source`, `source_url`,
  `retrieved_at` (UTC, when we fetched it, always separate from `trade_date`) and its
  `validation_flags`.
- A newer fetch never replaces a stored bar that has a valid close with a row that lacks
  one. Providers sometimes return an incomplete row for the latest session; the stored value
  is kept until a complete row arrives.
- A provider currency that differs from the listing currency is **refused**, not stored.
  Serving only reads bars in the listing currency.
- When serving from storage the report is recomputed for the requested range, and the flags
  stored at ingest time (e.g. `duplicate_conflict`) are kept on each bar. The full ingest
  report is stored in `data_fetch_log.validation`.

### Freshness (market-aware cache)

- Periods: 1M = 31, 3M = 92, 6M = 183, 1Y = 366, 3Y = 1096, 5Y = 1827 calendar days back from
  today's date at the exchange.
- Stored prices are served when the last successful fetch covers the requested start and the
  **next regular market close after `retrieved_at`** has not passed yet. Closes are 15:30
  Asia/Kolkata for NSE/BSE and 16:00 America/New_York for NYSE/Nasdaq, weekdays only. Holidays
  are not modelled: at worst they cause one extra refetch.
- `freshness = {last_trade_date, age_hours, is_stale, stale_after}`.
- If providers fail and stored bars exist, they are served with `served_from="stale_cache"` and
  `is_stale=true`. Otherwise the response is `503 PROVIDER_UNAVAILABLE`.

---

## Financial statements

Implementation: `backend/app/services/statements.py`. Tests: `backend/tests/unit/test_statements.py`.

- **Canonical keys.** Income: `total_revenue, cost_of_revenue, gross_profit, operating_income,
  ebitda, interest_expense, pretax_income, income_tax, net_income, eps_basic, eps_diluted,
  shares_diluted`. Balance: `total_assets, total_liabilities, total_equity, current_assets,
  current_liabilities, cash_and_equivalents, total_debt, long_term_debt, short_term_debt,
  inventory, receivables`. Cash flow: `operating_cash_flow, capital_expenditure,
  free_cash_flow, investing_cash_flow, financing_cash_flow, dividends_paid`.
- **Label maps.** Each provider (yfinance, FMP, SEC us-gaap tags) has an ordered list of source
  labels per key; the first one present with a number wins. An unknown provider is tried
  against every known vocabulary.
- **Missing values.** A missing item stays `null` and is listed in `unavailable_items`. It is
  never filled from another period or estimated.
- **Units.** Values are absolute numbers (`unit="absolute"`, `scale=1`) in the
  **reported currency** (`reported_currency`). `currency` is the listing's trading currency.
  When they differ, the response is flagged `reported_currency_differs_from_trading_currency`
  and says not to combine them without an explicit conversion.
- **Sign convention.** Cash outflows are negative. SEC reports capital expenditure as a positive
  payment (`PaymentsToAcquirePropertyPlantAndEquipment`); it is negated and flagged
  `sign_flipped:capital_expenditure`.
- **Derived items.** Only `free_cash_flow = operating_cash_flow + capital_expenditure`
  (capex ≤ 0, i.e. OCF − |CapEx|). It is computed only when the source does not report FCF and
  both inputs exist, and it is marked `{"derived": true, "formula": …}`.
- **Validation flags (per period).**
  - Balance identity: `|assets − (liabilities + equity)| / |assets| > 1%` → `balance_identity_mismatch`.
    If any of the three is missing → `balance_identity_unchecked`.
  - Sign anomalies → `sign_anomaly:<key>`: negative revenue, diluted shares, assets,
    liabilities, current assets/liabilities, cash, debt, inventory or receivables; positive
    capital expenditure or dividends paid.
- A period where the provider supplied none of the canonical items is dropped.
- **Freshness.** Statements are refetched after 7 days. Profiles go stale at the next market
  close, because market cap moves daily. A market cap in a currency other than the listing
  currency is not stored.
- **No data is not an error.** The response is `200` with `available: false` and a reason, e.g.
  "provider returned no balance sheet".

---

## Price summary (last close and change)

`backend/app/services/prices.py → price_summary()`, returned as `summary` by the prices endpoint.

- Uses the last two bars in the requested range with a **valid close** (present, > 0, not
  flagged `missing_close` / `non_positive_price`).
- `change = last_close − previous_close`; `change_pct = change / previous_close × 100`.
- Both closes are in the listing currency on a raw price basis. Their dates are returned, so a
  gap (e.g. a holiday or a missing bar) is visible.
- One valid close only → `change`/`change_pct` null with `reason: "insufficient_history"`.
  None → all null with `reason: "no valid close in range"`.
- Descriptive only: the change between two past closes, not an indication of future moves.

---

## Fundamental metrics

Implementation: `backend/app/agents/fundamental/calculations.py` (pure functions, each returns a
`MetricValue` with its formula and inputs) and `analysis.py` (history, peers, findings).
Tests: `backend/tests/unit/test_fundamental.py`, where every ratio is checked against
hand-computed values from a synthetic statement set.

**Basis.** Ratios use the **latest annual** statements unless stated. Percentages are in percent
units. Ratios are multiples ("x"). Statement values are in the reported currency.

| Metric | Formula | Not computed when |
| --- | --- | --- |
| Revenue growth YoY | (Rev_t − Rev_{t−1}) / \|Rev_{t−1}\| × 100 | either year missing; prior year 0 |
| Revenue CAGR | (Rev_last / Rev_first)^(1/years) − 1, × 100; years = number of annual intervals | fewer than **3** annual periods with revenue; either revenue ≤ 0 |
| Net income growth | (NI_t − NI_{t−1}) / \|NI_{t−1}\| × 100 | either missing; prior 0 |
| Diluted EPS, EPS growth | reported diluted EPS; growth as above | not reported |
| Gross margin | gross_profit / revenue × 100. If gross profit is not reported, (revenue − cost_of_revenue) / revenue × 100, labelled in `formula` | revenue ≤ 0 or inputs missing |
| Operating margin | operating_income / revenue × 100 | as above |
| Net margin | net_income / revenue × 100 | as above |
| ROE | net_income / average(equity_{t−1}, equity_t) × 100. Without the opening balance, closing equity is used and `reason` says so | average equity ≤ 0 (`invalid_input`) |
| ROA | net_income / average(total_assets_{t−1}, total_assets_t) × 100 (same fallback) | average assets ≤ 0 |
| P/E | price / TTM diluted EPS. TTM = sum of the **last 4 quarterly** diluted EPS (4 consecutive quarters spanning ≤ 300 days). Otherwise the latest annual EPS. If no diluted EPS is reported at all: price / (latest annual net_income / current shares_outstanding), an estimate that ignores dilution. The basis used is labelled in `period` and `formula` | EPS ≤ 0 → null, "not meaningful: negative earnings"; currency mismatch |
| P/B | price / (total_equity / shares_outstanding) | equity ≤ 0 (`invalid_input`); currency mismatch |
| Market cap | price × shares_outstanding, in the price currency | price or shares missing |
| Debt-to-equity | total_debt / total_equity; total_debt = long-term + short-term debt if total is not reported (labelled) | equity ≤ 0 (`invalid_input`) |
| Current ratio | current_assets / current_liabilities | liabilities ≤ 0 |
| Interest coverage | operating_income / \|interest_expense\| | interest expense 0 or missing |
| Net debt | total_debt − cash_and_equivalents (reported currency) | inputs missing |
| Free cash flow | reported FCF; else operating_cash_flow + capital_expenditure (capex ≤ 0), labelled | inputs missing |
| FCF margin | FCF / revenue (same fiscal year) × 100 | revenue ≤ 0 |
| OCF / net income | operating_cash_flow / net_income (earnings quality) | NI ≤ 0 → "not meaningful: negative earnings" |

**Currency check.** Rates come from `app/services/fx.py`. P/E and P/B combine the price (trading currency) with per-share statement
values (reported currency). If the two currencies differ, for example an Indian listing priced
in INR whose provider statements are in USD, the statement values are first converted with a
documented `FxConversion` (`from_currency`,
`to_currency`, `rate`, `source`, `as_of`). The per-share value is converted
(`value × rate`) and the rate, pair, source and date are recorded in `inputs`. Ratios that use
only statement data (margins, ROE, D/E…), or only the price (market cap), are unaffected. The
rate is the provider's last daily close of the pair on or before the price date (at most 10 days
earlier), listed among the sources. If no rate can be retrieved, both ratios are
`invalid_input` with the reason. One current rate is applied to a full-year figure, so the
result is approximate. Two currencies are never combined without a conversion.

**History table.** Each metric is recomputed for every available annual period. Direction
compares the latest value with the previous one using the relative change
(v_t − v_{t−1}) / |v_{t−1}| × 100:

- within **±2%** → `stable`
- otherwise `improving` or `declining`, according to whether higher is better (inverted for
  debt-to-equity)
- `n/a` when a value is missing; OCF/NI reports only the change.

**Peer comparison.** Peers are the ones the caller names (up to 5); else companies in the same
currency whose stored profile has the same industry; else, when fewer than two are stored, the
project's own short list (`app/agents/fundamental/peer_groups.yaml`, names only). The same company
on another exchange never counts. The report says how the peers were chosen. They go through exactly the same functions, each in its
own currencies. The comparison covers P/E, P/B, gross/operating/net margin, ROE, D/E, current
ratio and revenue growth.

- The company's position is `above` / `below` the peer median, or `in_line` within ±2%.
- A ratio needs **at least 2 peers** with data. Otherwise its position is `unavailable` and a
  note says so.

**Findings (rule-based).**

| Rule | Threshold |
| --- | --- |
| Revenue growth | reported as positive/negative beyond ±2% |
| Consecutive change (net/operating/gross margin, ROE, revenue growth, D/E) | the same direction (beyond the ±2% band) in at least **2** consecutive years |
| Negative earnings | P/E not meaningful |
| High leverage | D/E > **2.0** |
| Low liquidity | current ratio < **1.0** |
| Low interest coverage | < **1.5** |
| Earnings quality | OCF/NI reported; flagged below **0.8** |
| Negative free cash flow | FCF < 0 |
| Peer position | P/E, net margin and ROE vs the peer median |

**Data validation.** Missing statements and every metric that could not be computed are listed
in `data_gaps`. Balance-sheet identity failures and sign anomalies from Module 2 become
`warnings`.

---

## Technical indicators

Implementation: `backend/app/agents/technical/indicators.py` (pure pandas/numpy, close-based) and
`conditions.py`. Tests: `backend/tests/unit/test_indicators.py`. Values are checked against
(1) the SMA example, (2) hand-computed values on a 30-row synthetic fixture (arithmetic in the
fixture file), (3) the `ta` library within 1e-6 after warm-up, and (4) `statistics.stdev`.

**Input.** Validated daily closes from Module 2. Only rows with a usable close are used: no
`missing_close` or `non_positive_price`. Rows are sorted by date and de-duplicated. Short
analysis periods are computed on **3 years** of closes so that long windows are warmed up.
Charts, crossovers and conditions then cover only the requested period.

| Indicator | Formula | Default periods | Needs |
| --- | --- | --- | --- |
| SMA(n) | mean(C_{t−n+1} … C_t); first n−1 values undefined | 5, 20, 50, 200 | n closes |
| EMA(n) | EMA_t = α·C_t + (1−α)·EMA_{t−1}, α = 2/(n+1). **Seeding:** the first value is the SMA of the first n closes, placed at the n-th close (no value before it) | 12, 26 (+20, 50 for charts) | n closes |
| RSI(14) | change_t = C_t − C_{t−1}. Wilder smoothing: the first average gain/loss is the simple mean of the first 14 gains/losses. Then avg_t = (avg_{t−1}·13 + x_t)/14. RS = avg_gain/avg_loss; RSI = 100 − 100/(1+RS). avg_loss = 0 → 100. Both 0 (flat prices) → 50, with a note | 14 | 15 closes |
| MACD | line = EMA12 − EMA26; signal = EMA9 of the line (seeded with the SMA of its first 9 values); histogram = line − signal | 12, 26, 9 | line 26, signal 34 closes |
| MACD crossovers | sign change of the histogram (zeros skipped), dated at the first bar with the new sign; bullish = line moves above the signal line | — | — |
| Historical volatility | r_t = ln(C_t/C_{t−1}); rolling stdev (ddof = 1) of the last w returns × √252 × 100 (% annualised). Also the full-period figure. **252 trading days** per year | 20, 60 days | w + 1 closes |
| Trend | **upward** if close > SMA50 AND SMA20 > SMA50 AND the OLS slope of the last 50 closes > 0. **downward** if all three are reversed. Otherwise **mixed**. With fewer than 50 bars: SMA5 vs SMA20 and the slope of the last 20 closes, stated in the finding. | 50 / 20 | 20 closes |

**Insufficient data.** Each indicator returns `status: "insufficient_data"` with
"needs N valid closes, has M". The chart series stays null before the warm-up; nothing is
back-filled.

**Conditions** (findings that state the values that triggered them):

| Condition | Rule |
| --- | --- |
| RSI zone | > **70** overbought zone, < **30** oversold zone, otherwise between (configurable 50–95 / 5–50) |
| MACD | line above/below signal; most recent crossover date and sessions ago |
| Price vs averages | close above/below SMA20, SMA50, EMA20 |
| Golden / death cross | SMA50 above/below SMA200; most recent crossing date |
| Trend | upward / downward / mixed (rule above) |
| Volatility regime | current 20-day HV vs the **median of the last 252** daily 20-day HV values: within **±10%** = similar, otherwise higher/lower. Needs **60** HV values |

**Configuration** (bounded):

| Setting | Allowed values |
| --- | --- |
| SMA and EMA periods | 2–250, up to 6 each |
| RSI | 2–50 |
| MACD | fast 2–50 < slow 3–100; signal 2–50 |
| Volatility windows | 5–252 |
| Trend window | 20–200, longer than the short window |
| Overbought / oversold | 50–95 / 5–50 |
| Volatility band | 0–50% |

**Chart data.** The output carries dates plus series arrays (close, volume, SMAs, EMAs, RSI,
MACD line/signal/histogram, HV) and markers (MACD crossovers, golden/death crosses). The
frontend draws the charts from these.

## News sentiment

Implementation: `backend/app/agents/news_sentiment/` (`analysis.py`, `events.py`,
`llm_tasks.py`). Tests: `backend/tests/unit/test_news_sentiment.py`.

| Item | Definition |
| --- | --- |
| Article value sᵢ | +1 positive, 0 neutral, −1 negative (articles without a label are excluded) |
| Recency weight | wᵢ = 0.5^(ageᵢ / 7), age in days from the window end (`as_of`) to `published_at` (or `retrieved_at` if undated); negative ages count as 0. **Half-life: 7 days** |
| Duplicate weighting | wᵢ is divided by the number of articles in its de-duplication cluster, so one story reported by several outlets counts once |
| Recency-weighted score | Σ wᵢ·sᵢ / Σ wᵢ, in [−1, 1]; `null` when nothing is scored |
| Counts / shares | articles per label; share = count / scored articles |
| Timeline | per UTC publication date: counts per label and the unweighted mean of sᵢ |
| FinBERT confidence | top class probability ≥ 0.80 high, ≥ 0.60 medium, else low |
| Final label | LLM label when its confidence is high/medium; else FinBERT; else low-confidence LLM label |
| Summary grounding | every number in a summary must equal (relative tolerance 0.1%) a number in the headline, description or snippet |
| Deal-value conflict (rule) | amounts with a currency marker ($, US$, ₹, Rs, INR, USD, €, £) are extracted with scale words (thousand, lakh, million, crore, billion, trillion); within one currency, two or more sources whose stated amounts share no common value (1% tolerance) conflict. Different currencies are never compared |
| Source reliability | official announcement / regulatory filing: high; news with relevance ≥ 0.8: medium; otherwise low |
| Corporate event | one per de-duplication cluster that has an official source or at least one taxonomy event other than `other`; type = most frequent such event (`other` if none). Media-only clusters with no detected event stay in the article list only |
| Event that could not be verified | sources disagree, or the only source is a low-reliability news item |

Worked example (unit test): ages 0, 7, 14 days with labels +1, −1, 0 → weights 1, 0.5, 0.25 →
score (1 − 0.5 + 0) / 1.75 = 0.2857.

## Risk metrics

Implementation: `backend/app/agents/risk/` — `risk_metrics.py` (pure functions),
`financial_risks.py`, `sector_risks.py` + `sector_risks.yaml`, `conflicts.py`,
`data_checks.py`, `scenarios.py`, `assessment.py`. Tests: `backend/tests/unit/test_risk.py`,
`backend/tests/unit/test_risk_module6.py`. Independent check: `backend/scripts/verify_risk.py`
(plain loops vs the agent on real INFY bars, tolerance 1e-9; results in
`docs/verification-report.md`). All metrics describe the past price series; none is a forecast.

### Quantitative

| Metric | Formula | Period / minimum |
| --- | --- | --- |
| Daily return | rₜ = Cₜ / Cₜ₋₁ − 1, using adjusted close when every bar has one, else close (a limitation is shown) | analysis period |
| Historical volatility | std(ln(Cₜ/Cₜ₋₁), ddof=1) × √252 × 100 — the Technical agent's implementation, reused | analysis period; 20-day rolling also shown |
| Maximum drawdown | peakₜ = max(C₀..Cₜ); ddₜ = Cₜ/peakₜ − 1; MDD = min ddₜ. Peak = running-peak date before the trough; recovery = first later close ≥ that peak, else "not recovered". Durations in trading days (bars) | ≥ 2 closes |
| Historical VaR (1-day, 95%) | VaR = −quantile(r, 0.05), linear interpolation (numpy default); reported as a positive loss % | ≥ 30 returns |
| Historical CVaR (95%) | −mean(r ∣ r ≤ quantile(r, 0.05)) | ≥ 30 returns |
| Beta | cov(r_s, r_b) / var(r_b), ddof=1, after an inner join of both close series on date | ≥ 60 overlapping returns; same currency only |
| Correlation | Pearson r of the same joined returns | as beta |
| Downside deviation | √(mean(min(r, 0)²)) × √252 × 100 (MAR = 0) | ≥ 2 returns |
| Worst day / week / month | minimum simple return between consecutive daily closes, Friday-ending week closes, calendar-month closes | — |
| Down days | share of daily returns < 0 × 100 | — |

Worked examples (unit tests): closes 100, 120, 90, 95, 130 → MDD = 90/120 − 1 = −25%, peak to
trough 1 trading day, recovered after 3. Returns −0.50, −0.49, …, 0.49 → 5% quantile −0.4505,
VaR 45.05%, CVaR 48%.

Benchmarks: NIFTY 50 (`^NSEI`, INR) for NSE/BSE; S&P 500 (`^GSPC`, USD) for NYSE/Nasdaq,
fetched through the provider registry with provenance.

### Historical volatility section (Module 6, A)

| Output | Formula |
| --- | --- |
| Log return (main figure) | ln(Cₜ / Cₜ₋₁) |
| Simple return (also reported) | Cₜ / Cₜ₋₁ − 1 |
| `daily_std` | sample std (ddof=1) of the daily log returns over the whole selected period |
| `annualised_hv` | daily_std × √252 × 100 (the Technical agent's `period_volatility`, imported, not re-implemented) |
| `daily_std_simple`, `annualised_hv_simple` | the same with simple returns |
| `rolling_20d`, `rolling_60d` | the same over the last 20 / 60 log returns (series kept for charting) |
| `benchmark_hv` | the benchmark's HV over the **same dates** (inner join of both close series on date); same currency only |
| `own_median_hv` | median of the 20-day rolling HV over the last 252 closes |

**Label rule** (`hv_high_ratio` 1.25, `hv_low_ratio` 0.75): ratio = HV / reference, where the
reference is the benchmark HV when available, otherwise the stock's own 1-year median rolling HV
(the output says which basis was used). ratio > 1.25 → "relatively high"; ratio < 0.75 →
"relatively low"; otherwise "moderate". No reference available → no label.

### Maximum drawdown section (Module 6, B)

MDD % = ((Trough − Previous Peak) / Previous Peak) × 100, where Previous Peak is the running
maximum close before the trough. Example (unit test): 1000 → 800 gives −20.00%.

- `recovery_date`: first close on or after the trough that is ≥ the previous peak; otherwise
  "not recovered within the period".
- `drawdown_duration_days`: calendar days from the peak to the recovery date (or to the last
  bar when not recovered).
- `current_drawdown_pct`: (latest close − highest close in the period) / highest close × 100.
- `underwater_pct`: the drawdown series in % for charting.
- **Historical downside risk level**: MDD below −30% (`mdd_high_pct`) → high; below −15%
  (`mdd_moderate_pct`) → moderate; otherwise low.

### Financial risks (Module 6, C)

Data: Module 2 annual statements (newest first; each value carries the statement's source and
retrieved_at), falling back to the Fundamental agent's history rows. Series stop at the first
missing year, so comparisons are always between adjacent fiscal years.

| Risk | Checks (any check firing = identified) | Severity |
| --- | --- | --- |
| Increasing debt | total debt rose in each of the last 2 years (3 periods needed); debt-to-equity > 2.0 | medium; high if D/E > 4.0 |
| Declining revenue or profitability | revenue YoY < 0; operating margin fell in each of the last 2 years; net margin fell in each of the last 2 years | medium; high if ≥ 2 checks fire |
| Reduced cash flow | operating cash flow lower than the prior year; latest free cash flow < 0 | medium |
| Weak financial stability | current ratio < 1; interest coverage (operating income / interest expense) < 1.5; total equity < 0 | medium; high if coverage < 1 or equity < 0 |
| Increasing operational expenses | operating expenses (revenue − operating income; no SG&A line is mapped) grew faster than revenue in the latest year | low; medium if revenue also fell |

Status: **identified** if any check fired; **not_identified** if none fired and at least one
check could be evaluated (unevaluated checks are listed); **cannot_confirm** if no check could
be evaluated, with the reason (e.g. "operating cash flow not available"). Never assumed. If the
Fundamental agent and statements are both unavailable: "Fundamental analysis unavailable;
financial risks could not be assessed."

### Sector risks (Module 6, D)

`sector_risks.yaml` lists, per sector profile (industry matched first, then sector), one theme
in each of five categories: regulation changes, competition, customer demand, economic
conditions, technology change. A theme is **supported_by_news** when a News-agent article has
one of the category's event types (regulation → `regulatory_legal`; customer demand →
`guidance`, `layoffs_restructuring`; economic conditions → `guidance`, `credit_rating`;
technology change → `product_launch`) or a whole-word keyword match in its headline/summary
(up to 3 article links kept). Otherwise **general_sector_consideration**, labelled as not
company-specific evidence. Unknown sector: "sector not available, sector risks cannot be
assessed".

### Thresholds (`RiskConfig`, all overridable per request)

| Setting / flag | Rule | Severity |
| --- | --- | --- |
| High historical volatility | annualised volatility > 40% | medium |
| Large peak-to-trough decline | MDD < −30% | medium; high below −60% |
| Larger moves than the benchmark | beta > 1.3 | low |
| Debt to equity | > 2.0 (`debt_to_equity_high`) | see financial risks |
| Interest coverage | < 1.5 (`interest_coverage_low`) | see financial risks |
| Stale prices | last bar more than 3 trading days (weekdays) before as-of | medium |
| Outdated statements | latest fiscal period end more than 15 months before as-of | medium |
| No news | the News agent found no relevant item | low |
| Failed / missing agent | an input agent failed or did not run | medium |

### Conflicting findings (Module 6, E: the Risk agent's view)

Rules compare structured fields only. Both findings are kept with their evidence; nothing is
resolved and no side is treated as correct. News thresholds: score > 0.2 positive, < −0.2
negative. RSI zones use the Technical agent's configured bands (70 / 30).

| Rule | Type | Finding A | Finding B |
| --- | --- | --- | --- |
| `trend_up_vs_profit_down` | divergent_signals | technical trend upward | operating and net margin both declining |
| `trend_down_vs_profit_up` | divergent_signals | technical trend downward | margins improving |
| `trend_up_vs_news_negative` | divergent_signals | trend upward | news score < −0.2 |
| `trend_down_vs_news_positive` | divergent_signals | trend downward | news score > 0.2 |
| `profit_up_vs_news_negative` | divergent_signals | margins improving | news score < −0.2 |
| `profit_down_vs_news_positive` | divergent_signals | margins declining | news score > 0.2 |
| `rsi_overbought_vs_negative_news` | divergent_signals | RSI ≥ overbought band | negative corporate events, or news score < −0.2 |
| `rsi_oversold_vs_news_positive` | divergent_signals | RSI ≤ oversold band | news score > 0.2 |
| `latest_price_mismatch` | contradiction | Technical latest close | Fundamental valuation price, same date, differing by > 1% |

"divergent_signals" = different aspects of the company point in different directions (normal,
not an error). "contradiction" is used only when the same fact differs, above a tolerance.

### Missing or outdated information (Module 6, F)

| Check | Rule |
| --- | --- |
| Upstream agent unavailable | its output is missing or failed (e.g. "Fundamental analysis unavailable; financial risks could not be assessed."; when the stored statements still allow the checks, it says they were assessed from the statements only) |
| Upstream data gaps | every `data_gaps` entry of the three agents (first 15 listed) |
| Incomplete history | bars < 90% of the period's trading days (1M 21, 3M 63, 6M 126, 1Y 252, 3Y 756, 5Y 1260) |
| Price gaps | more than 5 weekdays missing between consecutive bars |
| Low quality | price validation score < 80 |
| Stale prices | last bar > 3 trading days before as-of |
| Outdated statements | latest fiscal period end > 15 months before as-of → "Financial assessment is based on older information (FY ending …)" |
| Old news | no article in the last 30 days; articles older than 30 days listed |
| News without URL / date | articles with an empty URL or no publication date |
| Unverifiable | corporate events with verification "unverified", or with conflicting reports |

### Alternative scenarios (Module 6, G)

Always exactly three: Positive, Negative, Uncertain. Drivers are picked deterministically
(max 4 each), each citing the finding it comes from:

- Positive: financial risks not identified; upward trend; news score > 0.2; volatility
  relatively low.
- Negative: identified financial risks; downward trend; news score < −0.2; sector risks
  supported by news; high downside risk level.
- Uncertain: financial risks that cannot be confirmed; volatility relatively high; conflicting
  findings; unverified or unavailable information.
- No driver → "no company-specific evidence in the data points this way".

The LLM only phrases each scenario in 2–3 sentences. Its text is rejected (template used) if it
contains a number not in the drivers' evidence, a percentage, probability/likelihood words,
"will", forecast/prediction words, a price target, or buy/sell/hold language. Every scenario
carries "Hypothetical scenario, not a forecast."

### Uncertainty and limitations (Module 6, H)

`known` = computed facts with their source; `uncertain` = conflicts, unverifiable news,
financial risks that cannot be confirmed, sentiment-model disagreements, own-history-only
volatility label, general (unsupported) sector themes; `missing` = the missing / outdated items
above. Standard limitations always included: past prices do not guarantee future performance;
some financial data may be unavailable; news sentiment may not reflect the market's reaction;
agents may disagree; external conditions can change unexpectedly.

### Overall risk level (Module 6, I)

| Component | Points |
| --- | --- |
| Volatility label | relatively high 2, moderate 1, relatively low or not available 0 |
| Downside risk level (MDD) | high 2, moderate 1, low or not available 0 |
| Identified financial risks | high 2, medium 1, low 0 each; capped at 4 |
| Sector risks supported by news | 1 each; capped at 2 |

Total 0–10: ≥ 6 (`overall_high_points`) → **high**; ≥ 3 (`overall_moderate_points`) →
**moderate**; otherwise **low**. The breakdown is shown with the level. The LLM explanation
uses only the numbers in the structured output (numbers guardrail on); without an LLM a
template states the reason for every identified risk.

### Data confidence (0–100)

| Component | Points |
| --- | --- |
| Price validation quality score | 30 × score/100 (15 if unknown) |
| History length | 15 if ≥ 252 bars, 7 if ≥ 60, else 0 |
| Fundamental / Technical / News agent | 10 each if completed, 5 if partial, 0 if failed/missing |
| Price freshness | 10 unless prices are stale |
| Statement freshness | 5 unless statements are outdated or missing |
| Benchmark | 10 if beta could be computed |

Level: ≥ 75 high, ≥ 50 medium, otherwise low.

## Supervisor and report summary

Deterministic; no numbers are created.

- **Task status**: `completed` when every requested agent is valid, `partial` when at least one is unavailable and at least one is valid, `failed` when none is valid, or when the data stage found no prices **and** no statements.
- **Coverage**: `ratio = agents with a valid output / requested agents`.
- **Fundamental direction** (conflict rules): of total revenue, net income, operating margin and net margin, take those that changed versus the prior year. At least 2 are needed and all must have changed the same way, otherwise there is no direction.
- **News direction**: aggregate sentiment score below −0.2 is negative, above +0.2 positive, otherwise none (same thresholds as the Risk agent).
- **Conflict severity** (how much attention, not how risky the company is): contradiction = high; news sources disagreeing = high for the outcome of an event, otherwise medium; divergent signals = medium, or low when based on an RSI zone.
- **Themes** (report module): Fundamental → Financial Health, Technical → Price Trend & Momentum, News & Sentiment → News & Events, Risk → Risk (risk flags become findings `risk:flag:<id>`).
- **Dedupe**: findings with the same normalised title (lower-case, punctuation removed) within a theme are merged; their evidence lists are combined and the direction becomes `mixed` when they disagree.
- **Executive summary guardrail**: the LLM receives only the merged findings. Its text is rejected (and a template summary used) if it contains a number not present in the findings or words matching buy/sell/hold/recommend/price target/undervalued/overvalued/"will rise".

## Reports

Reports are renderings of stored task outputs. Every number in a report is a reference to a stored `MetricValue` (agent + name) or, for tabular fields, a JSON pointer into the stored agent output; a test walks the report model and checks each one. Static charts redraw stored series only (close and SMAs; drawdown with the peak and trough marked).

## Workspace dashboard and compare view

| Value | Definition |
| --- | --- |
| Last close | Close of the latest stored daily bar (raw basis) for the security |
| Change % | `(last close − previous stored close) / previous stored close × 100`; `null` with `insufficient_history` if only one bar is stored |
| Sparkline | The last 30 stored daily closes (no fetching, no filling) |
| Stale | The bar was retrieved before the most recent market close of its exchange (same rule as the price endpoint) |
| Rebased price | `adjusted close (or close when no adjusted close) / value on the first common trading day × 100`, using only dates on which **every** compared security has a value (inner join, no forward-fill) |
| Change over the window | `last rebased value − 100` |

The compare view accepts 2–4 securities that all share one currency; mixed currencies are rejected (`CURRENCY_MISMATCH`). Key metrics are read from each security's latest completed or partial research task (or, on request, an on-demand Technical + Risk agent run).
