# S-22A Test Matrix

This matrix maps the S-22A acceptance requirements to automated tests.
All backend tests listed below run offline with mocked S-19 payloads or the
deterministic simulator; dashboard tests run with Vitest and Testing Library.

## Weather intelligence

| Requirement | Test |
| --- | --- |
| Six-hour probability aggregation | `test_six_hour_probability_and_multi_horizon_precipitation_aggregation` |
| Six-, twelve- and twenty-four-hour precipitation aggregation | same test |
| Probability and amount stay separate | `test_high_probability_does_not_imply_precipitation_amount` |
| High precipitation probability forecast insight | `test_high_probability_forecast_insight_is_structured_and_evidence_backed` |
| Low precipitation probability / low rainfall outlook | `test_low_rainfall_outlook_is_not_a_drought_declaration` |
| Rainfall-window identification | `test_rainfall_window_identification_and_approaching_window` |
| Temperature trend calculations | `test_temperature_intelligence_and_significant_trends` |
| Nearest valid temperature and null handling | `test_temperature_uses_nearest_valid_hour_when_current_missing_and_nulls` |
| Configurable thresholds | `test_configurable_heat_thresholds`, `test_config_from_mapping_and_pack_configuration_are_used` |
| Missing and null precipitation values | `test_missing_and_null_precipitation_values_are_not_zero`, `test_null_only_precipitation_fields_do_not_create_rainfall_amounts` |
| Stale, unavailable and provider error handling | `test_stale_unavailable_and_error_weather_return_explicit_unavailable`, `test_missing_weather_service_payload_is_unavailable_without_fabricating_values` |
| Invalid units | `test_invalid_units_are_rejected` |
| Invalid timestamps and values | `test_invalid_hourly_values_and_timestamps_rejected` |
| Insight expiry, deduplication and forbidden types | `test_insight_expiry_deduplication_and_forbidden_types` |
| Determinism and traceable evidence | `test_insights_are_deterministic_and_traceable_and_differ_when_forecast_changes` |
| Live/cached/simulated provenance distinction | `test_provenance_distinguishes_live_cached_and_simulated_weather` |
| Weather API explicit unavailable result | `test_weather_api_exposes_explicit_unavailable_intelligence_offline` |

## Climate Agent

| Requirement | Test |
| --- | --- |
| Structured valid output | `test_climate_agent_produces_system_and_farm_specific_proposals_for_rainfall` |
| Valid weather evidence and provenance included | same test |
| Invalid schema rejected | `test_climate_weather_proposal_schema_rejects_unsupported_or_unknown_targets` |
| Unsupported recommendations/evidence rejected | same test |
| Farm association validation | `test_climate_agent_farm_specific_heat_context_requires_soil_evidence`, schema unknown target test |
| Missing/stale weather handled honestly | `test_climate_agent_handles_missing_or_stale_weather_honestly` |
| Deterministic identical inputs | `test_climate_agent_produces_system_and_farm_specific_proposals_for_rainfall` |
| No command generation / no arbiter bypass | same test, full graph test, schema command rejection test |

## Decision integration

| Requirement | Test |
| --- | --- |
| S-10 rain formula unchanged (>60%, moisture > wilt+10, factor 0.5) | `test_weather_adjustment_status_records_all_s10_outcomes_without_changing_formula` plus existing `backend/tests/test_urgency.py` |
| S-10 adjustment status recorded | same test; full graph test asserts record/explanation status |
| S-17 feature schema/version unchanged | `test_weather_service_consumes_s19_payload_once_and_keeps_six_hour_feature` plus existing `test_forecast_s17.py` |
| Climate insights do not directly alter S-11 allocation | full graph test and existing `test_s22_agents.py` allocator/safety tests |
| S-14 safety cannot be bypassed | full graph assertion on advisory flags and existing `test_s22_agents.py` safety tests |
| No direct kill-switch or drought-mode modifications | existing S-22 control tests and drought restriction test |

## Simulation

| Requirement | Test |
| --- | --- |
| All five scenarios produce deterministic simulated insights | `test_all_five_scenarios_produce_deterministic_simulated_forecast_insights` |
| Upcoming rainfall window | `test_rain_forecast_scenario_high_probability_approach_and_changes_over_time` |
| High precipitation probability | same test |
| Low precipitation probability | `test_drought_scenario_is_low_rainfall_outlook_not_drought_declaration` |
| Increasing temperatures | `test_heatwave_scenario_produces_rising_temperature_and_heat_conditions` |
| Heatwave conditions | same test |
| No valid weather forecast | `test_sensor_failure_scenario_simulates_stale_and_unavailable_forecasts` |
| Stale forecast | same test |
| Forecast changes during simulation | `test_rain_forecast_scenario_high_probability_approach_and_changes_over_time` |
| Simulated vs provider weather distinct | `test_provenance_distinguishes_live_cached_and_simulated_weather`, simulator tests |
| Same seed reproducibility | `test_all_five_scenarios_produce_deterministic_simulated_forecast_insights` |
| Simulated weather consumed by existing graph | `test_full_graph_consumes_simulated_rain_forecast_and_does_not_issue_commands` |

## Dashboard

| Requirement | Test |
| --- | --- |
| Weather intelligence rendering: outlook, 6 h probability, mm, trend, window, source/update | `weather-card.test.tsx`: "renders weather intelligence outlook, expected mm, temperature trend, window, source and insights" |
| Active insights evidence, source, freshness, expiry and dedupe | same test and "deduplicates, expires and clears insights when a new forecast replaces them" |
| Provider failures separate from weather risks | `weather-card.test.tsx`: "shows provider failures separately from weather risks and translates weather intelligence" |
| Climate Agent proposal rendering with recommendation, evidence, farms, source/freshness | `agents-view.test.tsx`: "shows Climate Agent weather insights, evidence, recommendation and weather contribution separately" |
| Decision explanation weather contribution without allocation/command implication | same test |
| English and Nepali translations | `i18n.test.ts` key parity/empty-value checks; weather-card Nepali assertions |
| Responsive and accessibility | Components use existing responsive Tailwind grids (`sm`, `md`, `lg`), semantic sections/headings, `aria-label`, `role="status"` and data-testid hooks; verified by typecheck/build and component render tests (no browser visual check claimed) |

## Regression commands

```text
.venv/Scripts/python.exe -m pytest backend/tests/test_s22a_weather_intelligence.py -q
.venv/Scripts/python.exe -m pytest backend/tests/test_s22_agents.py backend/tests/test_weather_s19.py -q
cd dashboard && npx tsc --noEmit
cd dashboard && npx vitest run src/components/weather/weather-card.test.tsx src/components/agents/agents-view.test.tsx src/i18n/i18n.test.ts
```
