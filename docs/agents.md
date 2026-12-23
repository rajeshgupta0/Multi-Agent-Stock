# Agents

| Agent | Package | Endpoint |
| --- | --- | --- |
| Fundamental | `backend/app/agents/fundamental/` | `POST /api/v1/agents/fundamental/run` |
| Technical | `backend/app/agents/technical/` | `POST /api/v1/agents/technical/run` |
| News & Sentiment | `backend/app/agents/news_sentiment/` | `POST /api/v1/agents/news/run` |
| Risk | `backend/app/agents/risk/` | `POST /api/v1/agents/risk/run` |

The Supervisor (`backend/app/supervisor/`) is not an agent: it is the LangGraph workflow that
runs these four (`POST /api/v1/research`). See "LangGraph Supervisor" below.

## The contract

Every agent follows the same contract (`backend/app/agents/common/`):

1. **Typed input and output.** Its own Pydantic models live in
   `backend/app/agents/<agent>/schemas.py`. The input extends `AgentInputBase`
   (`security {symbol, exchange, currency}`, `analysis_period`). The output extends
   `AgentOutputBase`, and **every extra field must have a default**, so a failed output can
   always be built.
2. **Numbers come from Python.** Every number an agent reports is a `MetricValue` computed with
   pandas/numpy. The formula is documented in `docs/calculations.md`.
3. **The LLM only explains.** `summary_text` (and optional finding text) may be written by the
   LLM, from the computed values only. The guardrail rejects any number that is not in the data.
4. **It works without an LLM.** With no `LLM_API_KEY`, the agent produces deterministic template
   text and `llm_used: false`.
5. **It never raises.** `BaseAgent.run()` catches any exception and returns `status: "failed"`
   with `error` and a warning, so the Supervisor can carry on with the other agents.
6. **It is descriptive of the past.** No predictions, buy/sell/hold language or price targets.
   The output always carries the disclaimer.

### Output fields (`AgentOutputBase`)

| Field | Meaning |
| --- | --- |
| `agent_name`, `agent_version` | Which agent and version produced this |
| `security` | `{symbol, exchange, currency}` |
| `analysis_period` | `1M` … `5Y` |
| `generated_at` | UTC timestamp |
| `inputs_summary` | Free-form description of the inputs used (e.g. number of bars, periods) |
| `metrics[]` | `MetricValue`: `name, value (float or null), unit, period, formula, inputs{}, status, reason` |
| `findings[]` | `Finding`: `id, title, detail, direction (positive/negative/neutral/mixed), evidence[] (metric names or source URLs), confidence (high/medium/low)` |
| `summary_text` | Plain-language explanation (LLM or template) |
| `data_gaps[]` | `DataGap`: `field, reason, impact` |
| `warnings[]` | Non-fatal problems (e.g. "template text used") |
| `provenance[]` | `Provenance`: `source, source_url, retrieved_at, as_of_date` |
| `status` | `completed` / `partial` / `failed` |
| `llm_used` | Whether `summary_text` came from the LLM |
| `duration_ms`, `error` | Timing; error message when failed |
| `disclaimer` | "For research and educational purposes only. Not investment advice." |

`MetricValue.status` is one of `ok`, `unavailable`, `insufficient_data` or `invalid_input`.
Whenever `value` is null, `reason` says why.

## Writing an agent

```python
from app.agents.common.base import BaseAgent
from app.agents.registry import register_agent
from app.llm.guardrails import narrate
from app.llm.prompts import load_prompt

@register_agent
class TechnicalAgent(BaseAgent[TechnicalInput, TechnicalOutput]):
    name = "technical"
    version = "1.0.0"
    description = "Describes past price behaviour with indicators."
    input_model = TechnicalInput
    output_model = TechnicalOutput

    def __init__(self, llm: LLMClient | None) -> None:
        self.llm = llm

    async def _run(self, agent_input: TechnicalInput) -> TechnicalOutput:
        metrics = compute_metrics(agent_input)          # pandas/numpy only
        narration = await narrate(
            self.llm,
            system=load_prompt("technical"),
            user=render_values(metrics),                 # the computed values, as text
            allowed_numbers=[m.value for m in metrics] + [50, 200],  # + periods/thresholds used
            template_text=template_summary(metrics),     # deterministic fallback
        )
        return TechnicalOutput(..., summary_text=narration.text, llm_used=narration.llm_used,
                               warnings=narration.warnings)
```

## LLM client (`backend/app/llm/client.py`)

- `LLMClient.complete_structured(system, user, response_model, temperature=0.2)` asks for a
  single JSON object matching the model's JSON Schema and validates it with Pydantic. On
  invalid JSON or a schema mismatch it **retries once**, showing the model its reply and the
  validation error. A second failure raises `LLMValidationError`. A refusal raises
  `LLMRefusalError`; provider failures raise `LLMTransportError`. All of these are `LLMError`.
- Token usage is recorded for each call (`StructuredResult.usage`) and in total
  (`LLMClient.usage`).
- The provider sits behind the `LLMTransport` protocol. `AnthropicTransport` is implemented.
  It uses the official `anthropic` SDK with model `LLM_MODEL` (default `claude-opus-5-5`).
  - For models that support it, the request enables the server-side refusal fallback
    (`fallbacks: "default"`): if the model declines on safety grounds, the API re-runs the
    request on a fallback model instead of failing.
  - `temperature` is part of the interface but is not sent to current Claude models, which
    reject sampling parameters.
- `get_llm_client()` returns `None` when no key is set or the provider is unsupported. Agents
  then use template text.

## Guardrails (`backend/app/llm/guardrails.py`)

`assert_no_new_numbers(text, allowed_numbers, tolerance=0.01)` extracts every number from the
text and compares it to the allowed values.

- It understands `1,23,456.5`, `12.5%`, `−3`, and scale words (`lakh`, `crore`, `million`,
  `billion`, `trillion`, `k/m/bn/cr`).
- A percentage matches either `x` or `x/100`. Signs are ignored. The relative tolerance (1%)
  allows for rounding.
- These are not treated as numbers: ISO dates, month-name dates ("Dec 2025", "31 March 2025"),
  period tokens (`1Y`, `3M`, `50d`), fiscal labels (`FY2025`, `Q3 2025`), and identifiers
  (`SMA50`).
- **Bare years are checked like any other number**; otherwise "could reach 2000" would pass as
  a year. Pass the years you mean in `allowed_numbers`, or set `allow_years=True`.

`narrate()` generates, checks, regenerates once with the offending numbers named, then falls
back to the template.

## Prompts (`backend/app/llm/prompts/*.md`)

There is one system prompt per agent (`fundamental`, `technical`, `news`, `risk`,
`supervisor`), loaded at runtime with `load_prompt(name)`. Every prompt states the rules (a
test enforces this):

- Use only the data provided; no outside knowledge.
- Do not calculate; every number must appear in the data.
- Do not predict prices.
- No buy, sell or hold language, recommendations or targets.
- Say "not available" for missing data.

## API

`GET /api/v1/agents` (auth required) returns `{"agents": [{name, version, description,
input_schema, output_schema}]}`. The schemas are the Pydantic JSON Schemas of each agent's
input and output models.

- `POST /api/v1/agents/fundamental/run` with `{exchange, symbol, period?, peers?: [{exchange,
  symbol}], fx?}` returns `FundamentalOutput`: metrics, `history[]`, `peer_comparison`,
  `currency_check`. The input is assembled from the Module 2 services; an unavailable source
  becomes a data gap, not an error.
- `POST /api/v1/agents/technical/run` with `{exchange, symbol, period?, config?}` returns
  `TechnicalOutput`: metrics, findings (conditions), `macd_crossovers[]`, `chart_data`,
  `methodology[]`, `trend`, `config`. Short periods are computed on 3 years of closes for
  warm-up and displayed for the requested period.

- `POST /api/v1/agents/news/run` with `{exchange, symbol, days: 7|30|90}` returns
  `NewsSentimentOutput`: `articles[]` (headline, grounded summary, url, source, source type,
  published/retrieved times, sentiment, confidence, rationale, events, entities, flags),
  `corporate_events[]` (one per story cluster, "Confirmed by official announcement" or
  "Reported by media only", verified/unverified), `conflicts[]`, `aggregate`, `timeline[]`.
  Article analyses are saved on `news_articles` and reused while the engines are unchanged.
- `POST /api/v1/agents/risk/run` with `{exchange, symbol, period?, news_days?, config?}` runs the
  Fundamental, Technical and News agents (any may fail; failures become data gaps), fetches the
  benchmark (NIFTY 50 `^NSEI` for NSE/BSE, S&P 500 `^GSPC` for NYSE/Nasdaq) through the provider
  registry, and returns `RiskOutput`: metrics, `drawdown`, `drawdown_chart`, `return_histogram`,
  `risk_flags[]`, `cross_agent_conflicts[]`, `scenarios[]`, `data_confidence`, `limitations[]`.

Formulas: docs/calculations.md → "Fundamental metrics", "Technical indicators", "News
sentiment" and "Risk metrics".

## News & Sentiment agent (`backend/app/agents/news_sentiment/`)

Per article (only articles without a cached analysis from the same engines):

1. **FinBERT** (`ProsusAI/finbert`, CPU, optional extra `.[ml]`) on headline + description →
   label + probabilities.
2. **LLM** (batches of 10) judges the impact on *this* company, not word polarity:
   label, confidence, one-sentence rationale, event types (taxonomy only), counterparty / deal
   value / dates **copied from the text** (anything not found verbatim is dropped) and a 1–3
   sentence summary.
3. **Final label**: LLM label if its confidence is high or medium, else FinBERT, else a
   low-confidence LLM label; `model_disagreement` when both ran and differ. Without an LLM,
   FinBERT alone (the output says so in `methods` and data gaps).
4. **Summary guardrail**: every number in the summary must appear in the headline, description
   or snippet. A failing summary is regenerated once; then the headline is used
   (`summary_fallback`). Without an LLM the summary is the first sentences of the description.

Per story cluster: an event entry with all source links and the earliest publication time.
**Conflicts**: amounts stated in each source's text are compared by rule (same currency only);
with an LLM, facts (deal value, date, counterparty, outcome) are also compared, and every value
must be quoted from that source. An event is *unverified* when sources disagree or a single
low-reliability source reports it (news matched only by an ambiguous alias or company feed).

## Risk agent (`backend/app/agents/risk/`)

- `risk_metrics.py`: pure functions (volatility reused from the Technical agent, drawdown,
  historical VaR/CVaR, beta/correlation, downside deviation, worst day/week/month, down days).
- `financial_risks.py`: five rule-based checks (debt, revenue and profitability, cash flow,
  stability, operating expenses). Each is `identified`, `not_identified` or `cannot_confirm`, with
  its evidence. They use the Module 2 statements, so they still work when the Fundamental agent is
  unavailable, and the output then says so.
- `sector_risks.py` + `sector_risks.yaml`: sector themes, marked "supported by news" (with links) or
  "general sector consideration".
- `conflicts.py`: the Risk agent's own comparison of the other agents. Both sides are kept.
- `data_checks.py`: missing, incomplete, outdated or unverifiable information.
- `scenarios.py`: exactly three scenarios (Positive, Negative, Uncertain), built from cited
  findings and labelled "Hypothetical scenario, not a forecast." The LLM may only rephrase them.
- `assessment.py`: data confidence, known / uncertain / missing, and the overall risk level with
  its points breakdown.
- `qualitative.py`: the older risk flags, kept for compatibility.

Input: `AgentRequest` plus `UpstreamOutputs`, where `None` means that agent is unavailable. Every
formula and threshold: [calculations.md](calculations.md), "Risk metrics".

## Tests

- `tests/unit/test_news_sentiment.py`: grounding guardrail and regeneration, quoted entities,
  sentiment combination, aggregation maths (hand-computed), cluster weighting, rule and LLM
  conflicts, official-vs-media labelling, caching (LLM and FinBERT mocked).
- `tests/unit/test_risk.py`: MDD on 100, 120, 90, 95, 130 (−25%), VaR/CVaR on a known
  distribution, beta of a 2× copy, conflict rules, missing agents, flags, scenarios.
- `tests/integration/test_news_risk_agents.py`: both endpoints end to end with mocked sources.

- `tests/unit/test_agents_foundation.py`: schema round-trip, failure capture, template fallback,
  registry.
- `tests/unit/test_llm.py`: client retry on invalid JSON (scripted fake transport), refusal and
  transport errors, guardrail extraction, invented-number detection, narration fallback,
  prompt rules.
- `tests/integration/test_agents_endpoint.py`: `/agents` listing and auth.

## Checks on the agents' text and labels

- `tests/unit/test_agent_text.py` compares every "above/below its average", RSI zone and MACD
  sentence with the calculated values, on the stored INFY and AAPL prices and on generated series.
- `python -m scripts.sentiment_accuracy` measures FinBERT on 24 hand-labelled headlines. Result:
  24 of 24. The headlines are invented and deliberately clear, so real news will be harder; this
  is a sanity check, not a benchmark.
- `python -m scripts.check_links <task_id>` opens every source link of a report and stores the
  result. Sites that refuse automated requests are "blocked", not "broken".
- `app/reports/support_check.py` asks the LLM whether a cited article supports a statement. It is
  labelled as an automated check and needs `LLM_API_KEY`.

## Running an agent on its own (runners)

Every agent can be run without the Supervisor through one plain async function with the same
shape. The common envelope lives in `backend/app/agents/common/schemas.py`:

- `AgentRequest(company_name, ticker, market: NSE|BSE|NYSE|NASDAQ, analysis_period, user_id, task_id | None)`
- `UpstreamOutputs(fundamental | None, technical | None, news | None)`, where `None` means that agent is unavailable.

| Runner | Returns |
| --- | --- |
| `app.agents.fundamental.runner.run_fundamental_agent(req)` | `FundamentalOutput` |
| `app.agents.technical.runner.run_technical_agent(req)` | `TechnicalOutput` |
| `app.agents.news_sentiment.runner.run_news_agent(req)` | `NewsSentimentOutput` |
| `app.agents.risk.runner.run_risk_agent(req, upstream)` | `RiskOutput` |

A runner resolves the request to a listed security (unknown symbol: `AgentInputError`,
code `SECURITY_NOT_FOUND`) and builds the agent's input with the same Module 2 services the
API uses. Then it calls the agent. Runners hold no analysis logic of their own. Dependencies
(DB sessions, providers, news sources, FinBERT, LLM) come from `RunnerDeps`: by default the
application's real ones, while tests pass their own.

`python -m scripts.check_agents [--ticker INFY --market NSE --period 1Y]` (from `backend/`)
runs each agent alone with real provider data and prints a status table.

## LangGraph Supervisor: errors, state and validation (Module 7)

Package `backend/app/supervisor/` (langgraph 1.3.3, pinned). The Supervisor only coordinates,
validates, retries, detects conflicts and consolidates; it never analyses data or writes the report.

**Error kinds** (`errors.py`, `classify_exception`):

| kind | typical cause | retried? |
| --- | --- | --- |
| transient | timeout, network error, HTTP 429/5xx, provider unavailable, LLM transport error | yes, up to `SUPERVISOR_MAX_RETRIES` (2) |
| invalid_output | output fails Pydantic validation / bad LLM JSON / required content missing | once |
| empty_output | no output, or "completed" with no metrics and no findings | once |
| invalid_input | unknown symbol (`SECURITY_NOT_FOUND`), bad market, HTTP 400/422 | no |
| data_unavailable | provider has no data (HTTP 404, `ProviderNoDataError`) | no, reported as unavailable |
| internal | any other exception (a bug) | no |

Messages are reduced to one line, secrets redacted, max 300 characters.

**Timing:** each agent attempt is limited to `AGENT_TIMEOUT_SECONDS` (120 s). Backoff before retry
1 and 2: `SUPERVISOR_BACKOFF_SECONDS` = 1 s, 3 s (the last value repeats).

**State** (`state.py`, `ResearchState`): keys written by the parallel Fundamental / Technical /
News nodes have reducers (`agent_status`, `errors`, `retry_count`, `validation` merge per agent;
`warnings` concatenate), so parallel updates do not raise `InvalidUpdateError`.

**Validation** (`validation.py`, `validate_agent_output`): empty → `empty_output`; wrong type or
schema error → `invalid_output` with field paths; agent-reported `failed` is not valid; then
per-agent content: Fundamental needs an `ok` metric or explained gaps; Technical needs SMA, EMA,
RSI and MACD entries (`ok`, or `insufficient_data` with a reason) and a trend (or an explained
trend_slope); News needs articles (or a data gap explaining none), each with source_name, url and
published_at; Risk needs historical_volatility and maximum_drawdown (value or explained null) and
exactly 3 scenarios. A `partial` output is valid with a warning.

## LangGraph Supervisor: the workflow (Module 7)

Diagram, state, retry policy, example output and scenario tests:
[supervisor-workflow.md](supervisor-workflow.md).

### Design decision: why three agents in parallel and Risk after them

- Fundamental, Technical and News are **independent**: none reads another's output. Running them
  in parallel makes the wait as long as the slowest one, not the sum of all three.
- Risk **depends** on them: Module 6 requires it to compare their findings. So it runs **after**
  their outputs are validated, with whatever is available.
- An agent that is unavailable is passed to Risk as `None`, and Risk reports the gap. Nothing is
  filled in.

### Nodes

| Node | What it does |
| --- | --- |
| `understand_request` | Checks the market, resolves the company with the search service, sets each agent to `pending` or `skipped`. Not resolved: `failed` with the reason, no agent runs. |
| `fundamental_analysis`, `technical_analysis`, `news_analysis` | One attempt: runner + timeout + validation. Never raises; a failure is recorded in `errors`. |
| `validate_results` | Join: waits for all three, records the validation summary and partial-output warnings. |
| `retry_failed_agents` | Waits the backoff and re-runs only the agents that can still be retried, concurrently. |
| `mark_unavailable` | Limit reached or not retryable: `unavailable`, result `None`, one warning. |
| `risk_analysis` | Same attempt logic; loops back to itself for its own retries. |
| `identify_conflicts` | Compares the structured outputs (rules below). |
| `prepare_consolidated_output` | Builds `ConsolidatedResearch`. |

All three analysis branches are always started, because a LangGraph join waits for every branch in
its list. The node of an agent that was not requested returns at once without calling it.

The retry limits bound both loops. `recursion_limit` (25) is only a safety net: the longest legal
run is `7 + 3 x SUPERVISOR_MAX_RETRIES` steps, 22 at the largest allowed setting (5). Invalid and
empty outputs share one retry.

**Overall status**: `completed` when every requested agent is valid, `partial` when at least one is
unavailable and at least one is valid, `failed` when none is valid. Agents the user did not request
count neither way and are listed as "not requested".

### Data stage

Before the graph starts, `data_stage.py` loads prices, profile and statements through the Module 2
services. The parallel agents then read stored rows instead of each calling the providers. The task
stops here only when there is no price data and no statements and the provider answered; if the
provider was down, the graph still runs so its retries apply.

### Conflicts (`conflicts.py`)

| Topic | Compared | Type |
| --- | --- | --- |
| `trend_vs_profitability` | trend vs direction of operating and net margin | divergent_signals |
| `trend_vs_news` | trend vs aggregate sentiment beyond ±0.2 | divergent_signals |
| `fundamentals_vs_news` | direction of revenue, net income and margins (at least 2 changed, all the same way) vs sentiment | divergent_signals |
| news event fields | sources reporting different values for one event | data_conflict |
| Risk agent findings | its own `conflicting_findings`, merged by agents + topic | as Risk labelled them |

Different aspects that disagree are **divergent signals**. **Contradiction** is only for the same
fact with two values. Both findings are always kept. If an agent is unavailable the run carries the
warning "comparison not possible: <agent> unavailable" instead of a conflict.

### Hand-off to the reports (Module 8)

Report generation is the last node of the graph (`generate_report`). It runs only after the
results are consolidated, and its failure keeps them. `ConsolidatedResearch` (`consolidate.py`, schema in `docs/schemas/consolidated_research.schema.json`)
is stored in `research_tasks.supervisor_output` and is the report module's only input. It has no
summary text. `app/reports/summary.py` writes the executive summary with the report and stores it in
`research_tasks.report_summary`. A missing agent's section reads "Not available: <reason>".

### Live progress and audit

`service.py` consumes `graph.astream(stream_mode=["updates", "custom"])` and saves
`research_tasks.progress` after each node update. `GET /api/v1/research/{id}/status` and the SSE
stream both return the same status object, built from it by `progress.status_view`. The `custom`
events are needed because an update only arrives when a node *ends*: they report that an agent
started or is being retried. `agent_results` gets one row per **attempt**.

### Checkpointer

`SUPERVISOR_CHECKPOINTER` = `memory` (default), `postgres` or `none`, keyed by
`thread_id = task_id`. `postgres` needs `pip install -e ".[checkpoint]"`; on Windows its driver does
not work with the default event loop, so use it on Linux. Checkpoints are deleted when the run
ends. An interrupted task is not resumed: it is marked as failed after 25 minutes and the user re-runs it.
