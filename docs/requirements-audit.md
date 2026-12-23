# Requirements audit

Checked on 2026-12-23 against the code on `feature/module-8-10-report-dashboard-deploy`. Every
requirement of Modules 1 to 10 has one row, with the code that implements it and the test that
covers it. All cited tests were run on that day; the results are [below](#test-runs).

**89 requirements: 84 done (2 of them fixed during this audit), 3 partial, 2 missing.**

The 3 partial and 2 missing rows cannot be finished in the code alone:

| Open point | What it needs |
| --- | --- |
| Deployed frontend and backend, HTTPS on a live site | Hosting accounts, which only the project owner may create. Steps: [deployment.md](deployment.md#steps) |
| AI sentiment, source support check, AI cost | An `LLM_API_KEY`. The code is tested with a fake model only; no real LLM has been used in this project yet |

## Fixed during this audit

- **Peer comparison** never appeared in a real report. It needed two stored companies of the same
  industry, and normally none were stored. The app now also has a short, named list of comparable
  companies and says in the report how the peers were chosen. Their figures come from the data
  provider like all others.
- The same company on another exchange, or a company in another currency, could count as a peer.
  Neither can now.
- **"Could not be verified"** was worded "Unverified" in the app, and the label was missing on
  events whose sources contradict each other.

## Requirements

| Module | Requirement | Status | Evidence: code · test | Fix needed |
| --- | --- | --- | --- | --- |
| 1 Accounts | Registration with validation | Done | [auth.py:78](../backend/app/api/v1/auth.py#L78) · [test_register_success](../backend/tests/integration/test_auth_register_login.py#L12), [test_weak_passwords_rejected](../backend/tests/unit/test_auth_schemas.py#L21) | – |
| 1 Accounts | Hashed passwords | Done | [security.py:28](../backend/app/core/security.py#L28) · [test_password_stored_hashed](../backend/tests/integration/test_auth_register_login.py#L38), [test_password_hash_is_argon2_and_verifies](../backend/tests/unit/test_security.py#L19) | – |
| 1 Accounts | Login with error messages | Done | [auth.py:93](../backend/app/api/v1/auth.py#L93) · [test_login_wrong_password_and_unknown_email_look_identical](../backend/tests/integration/test_auth_register_login.py#L77), [wrong password shows an error](../frontend/e2e/auth.spec.ts#L35) | – |
| 1 Accounts | JWT and protected endpoints | Done | [deps.py:28](../backend/app/api/v1/deps.py#L28) · [test_protected_route_without_token](../backend/tests/integration/test_auth_tokens.py#L37), [test_expired_token](../backend/tests/integration/test_auth_tokens.py#L49) | – |
| 1 Accounts | Research history per user | Done | [user_data_service.py:149](../backend/app/services/user_data_service.py#L149) · [test_research_history_isolation](../backend/tests/integration/test_user_data.py#L210) | – |
| 1 Accounts | Saved stocks / watchlist | Done | [user_data.py:38](../backend/app/models/user_data.py#L38) · [test_watchlist_isolation](../backend/tests/integration/test_user_data.py#L130), [add a company to the watchlist](../frontend/e2e/watchlist.spec.ts#L4) | – |
| 1 Accounts | Preferences: markets and analysis period | Done | [user_data_service.py:130](../backend/app/services/user_data_service.py#L130) · [test_preferences_update_and_isolation](../backend/tests/integration/test_user_data.py#L174), [first-login onboarding](../frontend/e2e/preferences.spec.ts#L4) | – |
| 1 Accounts | Users table: user_id, email, password_hash, created_at | Done | [user.py:14](../backend/app/models/user.py#L14) · [test_password_stored_hashed](../backend/tests/integration/test_auth_register_login.py#L38) | – |
| 2 Market data | Search by name or ticker | Done | [search_service.py:160](../backend/app/services/search_service.py#L160) · [test_infosys_by_name_returns_each_listing_separately](../backend/tests/integration/test_search.py#L32), [test_reliance_exact_ticker_first](../backend/tests/integration/test_search.py#L45) | – |
| 2 Market data | Messages for invalid input | Done | [search_service.py:59](../backend/app/services/search_service.py#L59) · [test_invalid_ticker_returns_empty_with_message](../backend/tests/integration/test_search.py#L113) | – |
| 2 Market data | Historical prices, OHLCV | Done | [prices.py:364](../backend/app/services/prices.py#L364) · [test_prices_fetch_validate_store_and_serve](../backend/tests/integration/test_market_data.py#L55) | – |
| 2 Market data | Company profile | Done | [fundamentals.py:119](../backend/app/services/fundamentals.py#L119) · [test_profile_fetch_cache_and_nulls](../backend/tests/integration/test_market_data.py#L268) | – |
| 2 Market data | Income statement, balance sheet, cash flow | Done | [fundamentals.py:329](../backend/app/services/fundamentals.py#L329) · [test_financials_balance_sheet](../backend/tests/integration/test_market_data.py#L326), [test_financials_derived_free_cash_flow](../backend/tests/integration/test_market_data.py#L356) | – |
| 2 Market data | Source and retrieval time separate from trade date | Done | [market_data.py:35](../backend/app/models/market_data.py#L35) · [test_retrieved_at_is_separate_from_trade_dates](../backend/tests/integration/test_market_data.py#L100) | – |
| 2 Market data | Missing values, duplicate dates, inconsistent data | Done | [ohlcv.py:142](../backend/app/validation/ohlcv.py#L142) · [test_duplicates_identical_and_conflicting](../backend/tests/unit/test_ohlcv_validation.py#L38), [test_missing_values_are_flagged_never_filled](../backend/tests/unit/test_ohlcv_validation.py#L57), [test_inconsistencies](../backend/tests/unit/test_ohlcv_validation.py#L75) | – |
| 2 Market data | NSE, BSE, NYSE, Nasdaq with the right currency | Done | [markets.py:12](../backend/app/core/markets.py#L12) · [test_us_listing_is_usd](../backend/tests/integration/test_market_data.py#L132), [test_currency_mismatch_from_provider_is_refused](../backend/tests/integration/test_market_data.py#L137) | – |
| 3–4 Agents | Four separate agents | Done | [runner.py:37](../backend/app/agents/risk/runner.py#L37) · [test_fundamental_runner](../backend/tests/integration/test_agent_runners.py#L56), [test_technical_runner](../backend/tests/integration/test_agent_runners.py#L64), [test_news_runner_reports_missing_sources](../backend/tests/integration/test_agent_runners.py#L71), [test_risk_runner_alone_and_with_upstream](../backend/tests/integration/test_agent_runners.py#L78) | – |
| 3–4 Agents | Revenue, earnings, profitability, debt, P/E, P/B, ROE | Done | [calculations.py:700](../backend/app/agents/fundamental/calculations.py#L700) · [test_every_ratio_matches_hand_computed_values](../backend/tests/unit/test_fundamental.py#L157) | – |
| 3–4 Agents | Historical comparison | Done | [analysis.py:113](../backend/app/agents/fundamental/analysis.py#L113) · [test_history_table](../backend/tests/unit/test_fundamental.py#L296) | – |
| 3–4 Agents | Peer comparison | Done (fixed) | [agent_inputs.py:175](../backend/app/services/agent_inputs.py#L175) · [test_fixed_list_is_used_when_no_industry_peers_are_stored](../backend/tests/integration/test_peers.py#L41), [test_peer_comparison](../backend/tests/unit/test_fundamental.py#L362) | Fixed in this audit: real reports always said "not available" because no peers were stored |
| 3–4 Agents | SMA 5/20/50 and EMA 12/26 | Done | [indicators.py:26](../backend/app/agents/technical/indicators.py#L26) · [test_sma_module_example](../backend/tests/unit/test_indicators.py#L40), [test_sma_ema_hand_computed](../backend/tests/unit/test_indicators.py#L49) | – |
| 3–4 Agents | RSI with 70/30 | Done | [conditions.py:34](../backend/app/agents/technical/conditions.py#L34) · [test_rsi_hand_computed](../backend/tests/unit/test_indicators.py#L69), [test_overbought_condition_text](../backend/tests/unit/test_technical_agent.py#L148) | – |
| 3–4 Agents | MACD with crossovers | Done | [indicators.py:120](../backend/app/agents/technical/indicators.py#L120) · [test_macd_hand_computed](../backend/tests/unit/test_indicators.py#L61), [test_histogram_crossovers](../backend/tests/unit/test_indicators.py#L146) | – |
| 3–4 Agents | Volatility | Done | [indicators.py:148](../backend/app/agents/technical/indicators.py#L148) · [test_volatility_matches_statistics_stdev](../backend/tests/unit/test_indicators.py#L132) | – |
| 3–4 Agents | Charts | Done | [schemas.py:97](../backend/app/agents/technical/schemas.py#L97) · [technical tab runs the analysis](../frontend/e2e/stock.spec.ts#L51) | – |
| 3–4 Agents | Conditions explained | Done | [agent.py:517](../backend/app/agents/technical/agent.py#L517) · [test_text_matches_values_on_real_prices](../backend/tests/unit/test_agent_text.py#L63) | – |
| 3–4 Agents | Insufficient data handled | Done | [indicators.py:19](../backend/app/agents/technical/indicators.py#L19) · [test_insufficient_data_states](../backend/tests/unit/test_technical_agent.py#L117) | – |
| 3–4 Agents | No predictions | Done | [agent.py:127](../backend/app/agents/technical/agent.py#L127) · [test_template_text_passes_guardrail](../backend/tests/unit/test_technical_agent.py#L109), [test_llm_text_with_a_new_number_or_advice_is_replaced](../backend/tests/unit/test_report_traceability.py#L544) | – |
| 3–4 Agents | Pydantic input and output | Done | [schemas.py:118](../backend/app/agents/technical/schemas.py#L118) · [test_agent_output_validates_against_its_schema](../backend/tests/contract/test_agent_contracts.py#L100) | – |
| 3–4 Agents | Calculations in Python only | Done | [guardrails.py:78](../backend/app/llm/guardrails.py#L78) · [test_guardrail_catches_invented_numbers](../backend/tests/unit/test_llm.py#L161) | – |
| 3–4 Agents | Checked against reference values | Done | [verify_calculations.py](../backend/scripts/verify_calculations.py) · [test_every_metric_matches_the_reference_within_tolerance](../backend/tests/verification/test_verify_calculations.py#L17) | – |
| 5 News | Headline, symbol, description, date, source, URL | Done | [market_data.py:176](../backend/app/models/market_data.py#L176) · [test_news_items_with_provenance_relevance_and_clusters](../backend/tests/integration/test_news.py#L83) | – |
| 5 News | Relevance filtering | Done | [news_text.py:172](../backend/app/services/news_text.py#L172) · [test_ambiguous_ticker_false_positives_rejected](../backend/tests/integration/test_news.py#L198) | – |
| 5 News | Official announcements kept apart from news | Done | [news_text.py:291](../backend/app/services/news_text.py#L291) · [test_official_vs_media_labelling](../backend/tests/unit/test_news_sentiment.py#L393) | Official feeds are built but not configured here, so live runs contain media only |
| 5 News | Grounded summaries | Done | [analysis.py:87](../backend/app/agents/news_sentiment/analysis.py#L87) · [test_summary_numbers_must_appear_in_source](../backend/tests/unit/test_news_sentiment.py#L92) | – |
| 5 News | Sentiment from context | **Partial** | [analysis.py:58](../backend/app/agents/news_sentiment/analysis.py#L58) · [test_sentiment_accuracy_on_the_labelled_set](../backend/tests/unit/test_agent_text.py#L74), [test_combination_rules](../backend/tests/unit/test_news_sentiment.py#L198) | FinBERT works live. The LLM's second opinion is tested only with a fake model: needs `LLM_API_KEY` |
| 5 News | Events | Done | [events.py:68](../backend/app/agents/news_sentiment/events.py#L68) · [test_keyword_events](../backend/tests/unit/test_news_sentiment.py#L429) | – |
| 5 News | Conflicting reports with links | Done | [analysis.py:211](../backend/app/agents/news_sentiment/analysis.py#L211) · [test_rule_conflict_on_different_deal_values](../backend/tests/unit/test_news_sentiment.py#L326), [shows each conflict as a table](../frontend/src/features/news/NewsTab.test.tsx#L240) | – |
| 5 News | "Could not be verified" | Done (fixed) | [analysis.py:252](../backend/app/agents/news_sentiment/analysis.py#L252) · [runs the agent and renders events](../frontend/src/features/news/NewsTab.test.tsx#L203), [test_the_seven_sections_are_mapped_from_the_outputs](../backend/tests/unit/test_report_traceability.py#L382) | Fixed in this audit: the app said "Unverified", and nothing at all when sources conflicted |
| 6 Risk | Volatility: std of daily returns × √252, high/low label | Done | [risk_metrics.py:209](../backend/app/agents/risk/risk_metrics.py#L209) · [test_hv_hand_computed_10_day_series](../backend/tests/unit/test_risk_module6.py#L69), [test_volatility_label](../backend/tests/unit/test_risk_module6.py#L99) | – |
| 6 Risk | Maximum drawdown formula | Done | [risk_metrics.py:293](../backend/app/agents/risk/risk_metrics.py#L293) · [test_mdd_1000_to_800_is_minus_20_pct](../backend/tests/unit/test_risk_module6.py#L118) | – |
| 6 Risk | Financial risks with reasons | Done | [financial_risks.py:459](../backend/app/agents/risk/financial_risks.py#L459) · [test_increasing_debt_rule](../backend/tests/unit/test_risk_module6.py#L183), [test_reduced_cash_flow_rule](../backend/tests/unit/test_risk_module6.py#L227) | – |
| 6 Risk | Sector risks with reasons | Done | [sector_risks.py:77](../backend/app/agents/risk/sector_risks.py#L77) · [test_sector_risks_general_and_unknown](../backend/tests/unit/test_risk_module6.py#L299) | – |
| 6 Risk | Conflicts across agents | Done | [conflicts.py:259](../backend/app/agents/risk/conflicts.py#L259) · [test_conflict_types_and_no_winner](../backend/tests/unit/test_risk_module6.py#L363) | – |
| 6 Risk | Missing or outdated information | Done | [data_checks.py:67](../backend/app/agents/risk/data_checks.py#L67) · [test_outdated_statements_detected](../backend/tests/unit/test_risk_module6.py#L445) | – |
| 6 Risk | Positive, Negative, Uncertain scenarios | Done | [scenarios.py:71](../backend/app/agents/risk/scenarios.py#L71) · [test_always_three_scenarios](../backend/tests/unit/test_risk_module6.py#L507) | – |
| 6 Risk | Uncertainty and limitations | Done | [assessment.py:111](../backend/app/agents/risk/assessment.py#L111) · [test_uncertainty_always_has_standard_limitations](../backend/tests/unit/test_risk_module6.py#L661) | – |
| 6 Risk | Overall risk summary | Done | [assessment.py:39](../backend/app/agents/risk/assessment.py#L39) · [test_overall_risk_level_rule](../backend/tests/unit/test_risk_module6.py#L648) | – |
| 7 Supervisor | LangGraph workflow: nodes, edges, conditional edges | Done | [workflow.py:37](../backend/app/supervisor/workflow.py#L37) · [test_published_diagram_matches_the_graph](../backend/tests/unit/test_supervisor_workflow.py#L353) | – |
| 7 Supervisor | Shared state | Done | [state.py:32](../backend/app/supervisor/state.py#L32) · [test_reducers_allow_parallel_writes](../backend/tests/unit/test_supervisor_foundation.py#L140) | – |
| 7 Supervisor | Agents run in parallel | Done | [nodes.py:84](../backend/app/supervisor/nodes.py#L84) · [test_analysis_agents_overlap_in_time_and_risk_runs_last](../backend/tests/integration/test_supervisor_workflow.py#L290) | – |
| 7 Supervisor | Pydantic validation | Done | [validation.py:158](../backend/app/supervisor/validation.py#L158) · [test_schema_error_lists_fields](../backend/tests/unit/test_supervisor_foundation.py#L233) | – |
| 7 Supervisor | Bounded retries for temporary errors | Done | [nodes.py:56](../backend/app/supervisor/nodes.py#L56) · [test_news_fails_repeatedly](../backend/tests/integration/test_supervisor_workflow.py#L194), [test_non_retryable_failure_is_not_retried](../backend/tests/unit/test_supervisor_workflow.py#L229) | – |
| 7 Supervisor | Unavailable agents handled | Done | [nodes.py:267](../backend/app/supervisor/nodes.py#L267) · [test_failed_agents_leave_nulls_and_no_invented_values](../backend/tests/integration/test_supervisor_workflow.py#L313) | – |
| 7 Supervisor | Conflicts preserved | Done | [conflicts.py:262](../backend/app/supervisor/conflicts.py#L262) · [test_different_findings_are_recorded_side_by_side](../backend/tests/integration/test_supervisor_workflow.py#L226) | – |
| 7 Supervisor | Consolidated output for Module 8 | Done | [consolidate.py:149](../backend/app/supervisor/consolidate.py#L149) · [test_report_is_generated_after_consolidation](../backend/tests/unit/test_supervisor_workflow.py#L157) | – |
| 7 Supervisor | Status endpoint | Done | [research.py:92](../backend/app/api/v1/research.py#L92) · [test_module7_body_returns_202_and_the_status_shape](../backend/tests/integration/test_research.py#L283) | – |
| 7 Supervisor | Seven test scenarios | Done | [nodes.py:84](../backend/app/supervisor/nodes.py#L84) · [test_all_four_agents_succeed](../backend/tests/integration/test_supervisor_workflow.py#L172), [test_news_fails_once_then_succeeds](../backend/tests/integration/test_supervisor_workflow.py#L183), [test_news_fails_repeatedly](../backend/tests/integration/test_supervisor_workflow.py#L194), [test_empty_output_is_detected_and_retried_at_most_once](../backend/tests/integration/test_supervisor_workflow.py#L207), [test_invalid_structure_is_rejected_and_never_stored_as_completed](../backend/tests/integration/test_supervisor_workflow.py#L215), [test_different_findings_are_recorded_side_by_side](../backend/tests/integration/test_supervisor_workflow.py#L226), [test_one_agent_without_data_is_not_retried](../backend/tests/integration/test_supervisor_workflow.py#L250) | – |
| 7 Supervisor | Two companies, real data | Done | [evaluate.py](../backend/scripts/evaluate.py) · [test_live_research](../backend/tests/integration/test_live_research.py#L40), [complete workflow for](../frontend/e2e/workflow.spec.ts#L21) | – |
| 8 Reports | Sections A–G | Done | [builder.py:672](../backend/app/reports/builder.py#L672) · [test_the_seven_sections_are_mapped_from_the_outputs](../backend/tests/unit/test_report_traceability.py#L382) | – |
| 8 Reports | Actual data only | Done | [models.py:65](../backend/app/reports/models.py#L65) · [test_no_text_contains_a_number_that_is_not_stored](../backend/tests/unit/test_report_traceability.py#L356) | – |
| 8 Reports | Sources with URL, publication date, retrieval time | Done | [sources.py:23](../backend/app/reports/sources.py#L23) · [test_every_fact_is_cited_and_every_source_is_listed](../backend/tests/unit/test_report_traceability.py#L456) | – |
| 8 Reports | Limitations and conflicts shown | Done | [builder.py:596](../backend/app/reports/builder.py#L596) · [test_conflicts_are_always_shown_with_both_sides](../backend/tests/unit/test_report_traceability.py#L441) | – |
| 8 Reports | PDF and Markdown download | Done | [render_pdf.py:230](../backend/app/reports/render_pdf.py#L230) · [test_download_is_the_stored_file_with_a_clear_name](../backend/tests/integration/test_reports.py#L69), [test_pdf_opens_and_contains_headings_sources_and_disclaimer](../backend/tests/unit/test_report_traceability.py#L496) | – |
| 8 Reports | Report saved in the database | Done | [service.py:146](../backend/app/reports/service.py#L146) · [test_the_run_stores_report_and_sources](../backend/tests/integration/test_reports.py#L44) | – |
| 9 Dashboard | Search | Done | [GlobalSearch.tsx](../frontend/src/features/search/GlobalSearch.tsx) · [shows results with symbol](../frontend/src/features/search/GlobalSearch.test.tsx#L47) | – |
| 9 Dashboard | Status: Pending, In Progress, Completed, Failed | Done | [labels.ts](../frontend/src/features/research/labels.ts) · [shows one row per agent with its status](../frontend/src/features/research/ResearchTaskPage.test.tsx#L337) | – |
| 9 Dashboard | Price and indicator charts | Done | [TechnicalPlot.tsx](../frontend/src/features/technical/TechnicalPlot.tsx) · [renders header, chart](../frontend/src/features/stock/StockPage.test.tsx#L170) | – |
| 9 Dashboard | Fundamental, news and risk sections | Done | [ResearchTaskPage.tsx](../frontend/src/features/research/ResearchTaskPage.tsx) · [keeps every section of the run in tabs](../frontend/src/features/research/ResearchTaskPage.test.tsx#L234) | – |
| 9 Dashboard | Consolidated report view | Done | [ReportViewer.tsx](../frontend/src/features/reports/ReportViewer.tsx) · [viewer shows section status](../frontend/src/features/reports/reports.test.tsx#L176) | – |
| 9 Dashboard | Saved stocks | Done | [WatchlistPage.tsx](../frontend/src/features/watchlist/WatchlistPage.tsx) · [add a company to the watchlist](../frontend/e2e/watchlist.spec.ts#L4) | – |
| 9 Dashboard | Previous reports | Done | [ResearchHistoryPage.tsx](../frontend/src/features/research/ResearchHistoryPage.tsx) · [reports page lists reports](../frontend/src/features/reports/reports.test.tsx#L145) | – |
| 9 Dashboard | Downloads | Done | [DownloadButtons.tsx](../frontend/src/features/reports/DownloadButtons.tsx) · [run full research](../frontend/e2e/research.spec.ts#L10) | – |
| 9 Dashboard | Users see only their own data | Done | [research.py:104](../backend/app/api/v1/research.py#L104) · [test_another_users_resources_answer_404](../backend/tests/integration/test_api_matrix.py#L102), [one user cannot see](../frontend/e2e/isolation.spec.ts#L4) | – |
| 9 Dashboard | Six tables connected | Done | [user_data.py:262](../backend/app/models/user_data.py#L262) · [complete workflow for](../frontend/e2e/workflow.spec.ts#L21) | – |
| 10 Testing and deployment | API tests | Done | [StockSage.postman_collection.json](../docs/postman/StockSage.postman_collection.json) · [test_valid_invalid_and_unauthorised](../backend/tests/integration/test_api_matrix.py#L61) | – |
| 10 Testing and deployment | Calculation validation | Done | [verify_calculations.py](../backend/scripts/verify_calculations.py) · [test_every_metric_matches_the_reference_within_tolerance](../backend/tests/verification/test_verify_calculations.py#L17) | – |
| 10 Testing and deployment | Agent tests | Done | [sentiment_accuracy.py](../backend/scripts/sentiment_accuracy.py) · [test_agent_output_validates_against_its_schema](../backend/tests/contract/test_agent_contracts.py#L100) | – |
| 10 Testing and deployment | Supervisor tests | Done | [workflow.py:37](../backend/app/supervisor/workflow.py#L37) · [test_report_is_generated_after_consolidation](../backend/tests/unit/test_supervisor_workflow.py#L157) | – |
| 10 Testing and deployment | Error-handling tests | Done | [errors.py:126](../backend/app/core/errors.py#L126) · [test_provider_down](../backend/tests/integration/test_error_handling.py#L49), [test_database_down](../backend/tests/integration/test_error_handling.py#L93), [shows a banner while the database is down](../frontend/src/features/polish/service.test.tsx#L14) | – |
| 10 Testing and deployment | Citation checks | **Partial** | [link_check.py](../backend/app/services/link_check.py), [support_check.py:61](../backend/app/reports/support_check.py#L61) · [test_link_statuses](../backend/tests/integration/test_evaluation.py#L35), [test_support_check_counts_the_answers](../backend/tests/integration/test_evaluation.py#L134) | Links are checked live. "Does the source support the statement" needs `LLM_API_KEY` |
| 10 Testing and deployment | Full-workflow integration | Done | [e2e_server.py](../backend/tests/e2e_server.py) · [complete workflow for](../frontend/e2e/workflow.spec.ts#L21) | – |
| 10 Testing and deployment | Eight evaluation metrics documented | **Partial** | [evaluate.py](../backend/scripts/evaluate.py) · [test_metrics_count_failed_agents_and_real_coverage](../backend/tests/integration/test_evaluation.py#L85) | All eight are in the [report](evaluation-report.md). Support check "not measured" and AI cost $0 until there is an `LLM_API_KEY` |
| 10 Testing and deployment | API keys protected | Done | [scan_secrets.py](../scripts/scan_secrets.py) · [test_redaction_masks_credentials_but_keeps_token_counts](../backend/tests/unit/test_hardening_units.py#L103) | – |
| 10 Testing and deployment | Deployed frontend and backend | **Missing** | [render.yaml](../render.yaml), [vercel.json](../frontend/vercel.json) · [smoke_test_deployed.py](../backend/scripts/smoke_test_deployed.py) | Prepared only. The owner creates the hosting accounts: [steps](deployment.md#steps) |
| 10 Testing and deployment | HTTPS | **Missing** | [nginx.conf](../deploy/nginx/nginx.conf) · [matches the Vercel headers](../frontend/src/lib/csp.test.ts#L23) | HSTS and secure cookies are configured. HTTPS itself can be shown only on a live site |
| 10 Testing and deployment | CORS | Done | [config.py:167](../backend/app/core/config.py#L167) · [test_cors_only_for_the_configured_origin](../backend/tests/integration/test_hardening.py#L49), [test_wildcard_and_loose_origins_are_refused](../backend/tests/unit/test_config.py#L47) | – |
| 10 Testing and deployment | Logging | Done | [logging.py:58](../backend/app/core/logging.py#L58) · [test_third_party_log_lines_are_redacted](../backend/tests/unit/test_hardening_units.py#L212), [test_request_id_generated_and_echoed](../backend/tests/integration/test_health_and_errors.py#L13) | – |
| 10 Testing and deployment | Access controls | Done | [admin.py](../backend/app/api/v1/admin.py) · [test_admin_metrics_is_admin_only](../backend/tests/integration/test_evaluation.py#L101), [test_user_b_cannot_read_or_stream_user_a_task](../backend/tests/integration/test_research.py#L420) | – |

## Known limits of "Done"

- Official company and exchange announcements are implemented and tested, but no such feed is
  configured. Section D of every live report is therefore marked "Partial".
- The labelled sentiment set has 24 headlines that were invented for the test and are deliberately
  clear. The result on it says little about real news.
- The production Docker images, nginx and the backup have not been run yet: the development PC has
  no Docker.

## Test runs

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
