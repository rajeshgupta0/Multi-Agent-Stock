# Supervisor workflow

Generated from the code. Regenerate after changing the graph (from `backend/`):
`python -m app.supervisor.workflow --mermaid`. A test fails when this copy is out of date.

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
	__end__([<p>__end__</p>]):::last
	__start__ --> understand_request;
	fundamental_analysis --> validate_results;
	identify_conflicts --> prepare_consolidated_output;
	mark_unavailable --> risk_analysis;
	news_analysis --> validate_results;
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
	prepare_consolidated_output --> __end__;
	risk_analysis -.-> risk_analysis;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc

```
