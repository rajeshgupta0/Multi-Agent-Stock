# Supervisor workflow (Module 7)

How one research task runs, from the request to the hand-off to the report. Code:
`backend/app/supervisor/`. The Supervisor coordinates, validates, retries, detects conflicts and
consolidates. It never analyses data itself and never writes report text.

## Graph

Generated from the code. Regenerate after changing the graph (from `backend/`):
`python -m app.supervisor.workflow --mermaid`. A test fails when this copy is out of date.
Solid arrows are fixed edges, dotted arrows are conditional ones.

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	understand_request(understand_request)
	fundamental_analysis(fundamental_analysis)
	technical_analysis(technical_analysis)
	news_analysis(news_analysis)
	validate_results(validate_results)
	retry_failed_agents(retry_failed_agents)
	mark_unavailable(mark_unavailable)
	risk_analysis(risk_analysis)
	identify_conflicts(identify_conflicts)
	prepare_consolidated_output(prepare_consolidated_output)
	generate_report(generate_report)
	__end__([<p>__end__</p>]):::last
	__start__ --> understand_request;
	fundamental_analysis --> validate_results;
	identify_conflicts --> prepare_consolidated_output;
	mark_unavailable --> risk_analysis;
	news_analysis --> validate_results;
	prepare_consolidated_output -.-> __end__;
	prepare_consolidated_output -.-> generate_report;
	retry_failed_agents --> validate_results;
	risk_analysis -.-> identify_conflicts;
	technical_analysis --> validate_results;
	understand_request -.-> __end__;
	understand_request -.-> fundamental_analysis;
	understand_request -.-> news_analysis;
	understand_request -.-> technical_analysis;
	validate_results -.-> mark_unavailable;
	validate_results -.-> retry_failed_agents;
	validate_results -.-> risk_analysis;
	generate_report --> __end__;
	risk_analysis -.-> risk_analysis;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

## Nodes

| Node | Reads | Writes |
| --- | --- | --- |
| `understand_request` | the request | `security`, `requested_agents`, `agent_status` (`pending` / `skipped`), `retry_count` 0. If the company cannot be identified: `final_data` with status `failed` and the reason |
| `fundamental_analysis`, `technical_analysis`, `news_analysis` | `security` | one attempt each: `<agent>_result`, `agent_status`, `validation`, and on failure `errors` |
| `validate_results` | the three results | `validation`, `warnings` for partial outputs |
| `retry_failed_agents` | `errors`, `retry_count` | the same keys as an attempt, only for the agents that are retried |
| `mark_unavailable` | `errors` | `agent_status` = `unavailable`, result `None`, one warning per agent |
| `risk_analysis` | the available results | `risk_result`, `agent_status`, `errors`, `retry_count` |
| `identify_conflicts` | the four results | `conflicts`, `warnings` for comparisons that were not possible |
| `prepare_consolidated_output` | everything | `final_data` |
| `generate_report` | `final_data` | `report_result`. Calls Module 8 through the registry, only when the run is `completed` or `partial`. If it fails, the results are already stored: the task ends as `partial` and the page offers "Regenerate report" |

A node returns only the keys it changes and never raises.

## Edges

- **Fan-out:** `understand_request` starts the three analysis nodes at once. They are independent,
  so the wait is as long as the slowest one. The node of an agent that was not requested returns
  immediately without calling the agent.
- **Join:** `validate_results` waits for all three.
- **Risk after the others:** Module 6 compares the other agents' findings, so Risk needs their
  validated outputs. An unavailable agent is passed as `None` and Risk reports the gap.

| Conditional edge | Decision |
| --- | --- |
| after `understand_request` | company identified: start the agents. Otherwise: end |
| after `validate_results` | an agent failed and may be retried: `retry_failed_agents`. Failed with no retry left: `mark_unavailable`. All fine: `risk_analysis` |
| after `risk_analysis` | failed and may be retried: `risk_analysis` again. Otherwise: `identify_conflicts` |
| after `prepare_consolidated_output` | overall status `completed` or `partial`: `generate_report`. `failed`: end |

The retry limits end both loops. `recursion_limit` (25) is only a safety net: the longest possible
run takes 23 steps, with the highest retry setting allowed (5).

## State

`ResearchState` in `state.py`:

| Fields | Meaning |
| --- | --- |
| `task_id`, `user_id`, `company_name`, `ticker`, `market`, `analysis_period`, `requested_agents` | the request |
| `security` | the resolved listing: symbol, exchange, currency, provider symbol |
| `company_profile`, `data_snapshot` | collected before the graph starts, passed through to the result |
| `fundamental_result`, `technical_result`, `news_result`, `risk_result` | validated output, or `None`. Never a placeholder |
| `agent_status`, `errors`, `retry_count`, `validation` | tracking per agent (merged) |
| `warnings` | messages for the user (appended) |
| `conflicts`, `final_data`, `started_at`, `finished_at` | the outcome |

### Why reducers are needed

The three analysis nodes run in the same step and all write `agent_status`, `errors` and
`validation`. By default LangGraph keeps one value per key and raises `InvalidUpdateError` when two
nodes write the same key in one step. A **reducer** tells it how to combine the updates:

```python
agent_status: Annotated[dict[str, AgentStatus], merge_dicts]  # {**left, **right}
warnings: Annotated[list[str], operator.add]                  # left + right
```

`tests/unit/test_supervisor_foundation.py` runs the same parallel graph with and without reducers:
it works with them and fails without them.

## Retry policy

| Error kind | Examples | Retries |
| --- | --- | --- |
| `transient` | timeout, network error, HTTP 429 or 5xx, provider down | up to `SUPERVISOR_MAX_RETRIES` (2), so 3 attempts |
| `invalid_output` | output fails the agent's schema | 1 |
| `empty_output` | nothing returned, or no metrics and no findings | 1 |
| `invalid_input` | unknown ticker or market | 0 |
| `data_unavailable` | the provider has no data for this company | 0 |
| `internal` | a bug or unexpected exception | 0 |

`invalid_output` and `empty_output` share their single retry. Waits before retries: 1 s, then 3 s
(`SUPERVISOR_BACKOFF_SECONDS`). Each attempt may take 120 s (`AGENT_TIMEOUT_SECONDS`). Only the
failed agents run again.

## Conflict types

| Type | Meaning | Example |
| --- | --- | --- |
| `divergent_signals` | different aspects of the company point in different directions | upward price trend, declining margins |
| `contradiction` | the same fact has two different values | two agents report different closing prices for one date |
| `data_conflict` | news sources report different values for one event | two deal values |

Both findings are always kept and no winner is chosen. The rules are in
[agents.md](agents.md#conflicts-conflictspy).

## Consolidated output

`ConsolidatedResearch` in `consolidate.py`; full JSON Schema:
[schemas/consolidated_research.schema.json](schemas/consolidated_research.schema.json).

`overall_status` is `completed` when every requested agent is valid, `partial` when at least one is
unavailable and at least one is valid, and `failed` when none is valid.

Example from a real run (INFY on NSE, 2026-12-22, data from yfinance), shortened where marked `...`:

```json
{
  "task_id": "bacd5fa7-6a93-4ae5-ada2-e749dbaa2880",
  "company": "Infosys Limited",
  "ticker": "INFY",
  "market": "NSE",
  "currency": "INR",
  "analysis_period": "1Y",
  "generated_at": "2026-12-22T19:04:05.073259Z",
  "overall_status": "completed",
  "reason": null,
  "agent_status": {
    "news": "completed",
    "risk": "completed",
    "technical": "completed",
    "fundamental": "completed"
  },
  "agent_errors": {},
  "retry_count": {
    "news": 0,
    "risk": 0,
    "technical": 0,
    "fundamental": 0
  },
  "fundamental": {
    "...": "same shape"
  },
  "technical": {
    "agent_name": "technical",
    "agent_version": "1.0.0",
    "status": "completed",
    "metrics": [
      {
        "name": "close",
        "unit": "INR",
        "value": 1115.0,
        "inputs": {
          "as_of": "2026-12-21",
          "valid_closes": 738
        },
        "period": "1d",
        "reason": null,
        "status": "ok",
        "formula": "latest valid close"
      }
    ],
    "...": "the agent's other output fields, unchanged"
  },
  "news": {
    "...": "same shape"
  },
  "risk": {
    "...": "same shape"
  },
  "conflicts": [],
  "warnings": [],
  "unavailable_sections": [],
  "provenance": [
    {
      "source": "yfinance",
      "used_by": [
        "fundamental",
        "technical",
        "risk"
      ],
      "as_of_date": "2026-12-21",
      "source_url": "https://finance.yahoo.com/quote/INFY.NS",
      "retrieved_at": "2026-12-22T18:43:02.504500Z"
    },
    {
      "source": "InvestorsHub",
      "used_by": [
        "news"
      ],
      "as_of_date": "2026-12-08",
      "source_url": "https://investorshub.advfn.com/market-news/article/41409/infosys-and-titan-group-sign-long-term-ai-and-digital-transformation-agreement",
      "retrieved_at": "2026-12-22T18:43:05.154680Z"
    }
  ],
  "company_profile": {
    "sector": "Technology",
    "source": "yfinance",
    "country": "India",
    "website": "https://www.infosys.com",
    "industry": "Information Technology Services",
    "description": "...",
    "retrieved_at": "2026-12-22T18:43:03.329512Z"
  },
  "data_snapshot": {
    "prices": {
      "end": "2026-12-23",
      "bars": 247,
      "start": "2025-12-22",
      "source": "yfinance",
      "interval": "1d",
      "security_id": "a2a7919f-c068-4d6b-9e89-6d2aa673b2c8",
      "retrieved_at": "2026-12-22T18:43:02.504500+00:00"
    },
    "...": "statement and article row ids"
  },
  "disclaimer": "For research and educational purposes only. Not investment advice."
}
```

## How it is tested

| Scenario | Expected | Test in `tests/integration/test_supervisor_workflow.py` |
| --- | --- | --- |
| All four agents succeed | `completed`, no retries | `test_all_four_agents_succeed` |
| News fails once | retried once, `completed`, error kept | `test_news_fails_once_then_succeeds` |
| News keeps failing | `unavailable` after 3 attempts, `partial`, Risk reports the gap | `test_news_fails_repeatedly` |
| Empty output | `empty_output`, one retry | `test_empty_output_is_detected_and_retried_at_most_once` |
| Invalid structure | `invalid_output`, never stored as completed | `test_invalid_structure_is_rejected_and_never_stored_as_completed` |
| Agents disagree | `divergent_signals`, both findings kept | `test_different_findings_are_recorded_side_by_side` |
| One agent has no data | no retry, the others continue, `partial` | `test_one_agent_without_data_is_not_retried` |

The live check with real data runs INFY (NSE) and AAPL (NASDAQ):
`LIVE_TESTS=1 python -m pytest tests/integration/test_live_research.py -s`.
