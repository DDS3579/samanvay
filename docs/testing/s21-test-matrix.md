# S-21 Test Matrix

Test file: `backend/tests/test_bench_s21.py` (backend/harness/API/isolation) and
`dashboard/src/components/benchmark/benchmark-view.test.tsx` (dashboard).

| Requirement | Test | What it proves |
| --- | --- | --- |
| Fixed Timer follows configured schedule | `test_fixed_timer_follows_schedule_and_ignores_moisture` | Doses at t=0 regardless of moisture; no dose at an off-schedule decision |
| Equal Split respects demand and equal allocation | `test_equal_split_divides_equally_and_respects_demand_and_budget` | Equal shares under tight budget, no invalid-demand allocation, no water above target |
| Threshold Only deterministic FCFS | `test_threshold_only_uses_sorted_first_come_priority` | farm_a served first, budget exhausted, no urgency/forecast |
| Samanvay uses real S-10/S-11 | `test_samanvay_invokes_real_s10_and_s11_pipeline` | Spy confirms real `evaluate_urgency` (twice) and `allocate` (once) are called |
| Common resource/actuator constraints | `test_all_policies_respect_common_resource_and_actuator_limits` | Runtime 1..60 s, per-command litres capped at 3.6 L |
| Every ON passes shared safety gateway | `test_every_on_request_uses_shared_safety_gateway` | Spy on `safety_engine.evaluate` sees exactly every safety request |
| Safety not disabled under faults | `test_sensor_failure_safety_blocks_without_disabling_rules` | Outcomes add up to requests; blocks/rejections accounted honestly |
| Paired identical initial state and weather | `test_paired_runs_share_initial_conditions_and_weather` | Same scenario/seed yields identical initial moisture, reservoir, limits and weather; other seed differs |
| No state leakage between policies | `test_policies_cannot_inherit_previous_reservoir_or_soil_state` | Fresh world resets reservoir, soil, pump and litres |
| Reproducibility and seed distinction | `test_same_seed_configuration_is_reproducible_and_other_seed_differs` | Identical metrics for same config; other seed changes run output |
| No future information in decisions | `test_future_weather_does_not_change_current_policy_decision` | Changing future rain probability does not change baseline decisions |
| Water requested/dispatched/delivered | `test_water_metric_distinguishes_requested_dispatched_delivered` | Units, totals, per-farm sum, mass balance cross-check |
| Time-weighted crop stress, no double count | `test_crop_stress_is_time_weighted_and_not_double_counted` | 1 hour below critical/wilt counted once |
| Jain values and undefined handling | `test_jain_fairness_values_and_undefined_cases` | 1.0 equal, 0.5 uneven, all-zero and empty undefined |
| Response time and NO_RESPONSE | `test_response_time_uses_confirmed_start_and_keeps_no_response` | Coverage 0.5, no-response kept, all-none unavailable |
| Prediction MAE and missing handling | `test_prediction_error_horizons_missing_and_unmatched` | MAE 2.5 pp, unmatched counts, missing 60m unavailable |
| Baseline prediction N/A | `test_baseline_prediction_metric_is_explicitly_unavailable` | No fabricated baseline forecast or zero error |
| Aggregation denominators | `test_aggregate_metric_and_runs_use_correct_denominators` | n excludes missing/failed; std computed; failed run not counted |
| JSON persistence, report, PNG regeneration | `test_experiment_persistence_reproducibility_and_chart_regeneration` | experiment.json + runs.jsonl, six PNG+JSON sources, reuse, data unchanged after regeneration |
| Argument validation and deterministic ID | `test_experiment_id_deterministic_and_args_validated` | Unknown scenarios/policies, duplicate seeds, duration, speed rejected; seeds parsing |
| CLI errors | `test_cli_rejects_invalid_arguments_and_lists_experiments` | Invalid scenario exits 2 with message; list works |
| Partial failure is not complete | `test_partial_failed_run_is_not_presented_as_complete` | Injected failed policy yields partial, failed aggregate n=0, report lists failure |
| Background API, filters, isolation | `test_benchmark_api_runs_in_background_filters_and_never_writes_telemetry` | POST returns immediately; duplicate reuses ID; GET filters and aggregates; 404/400; readings unchanged; no Reading rows added |
| Request model single/list selection | `test_bench_run_request_model_accepts_single_or_lists` | scenario/policy/seed and list fields accepted |
| Dashboard stored results | `benchmark-view.test.tsx` `renders stored policy and scenario comparisons...` | Policy cards, scenario inspector, mean±std, n, coverage, matched counts, N/A |
| Dashboard run controls | `starts a benchmark with selected scenarios...` | Scenario/policy/seed selection sent to API |
| Dashboard status states | `shows partial and failed...` / `unavailable empty...` | Complete/partial/failed labels, failure count, empty state |
| Translation parity | `validates Bengali/Nepali translation parity...` | Every `benchmark.*` English key has a Nepali translation |

## Commands

```bash
.venv/Scripts/python.exe -m pytest backend/tests/test_bench_s21.py -q
.venv/Scripts/python.exe -m pytest backend/tests -q
cd dashboard && npx tsc --noEmit && npx vitest run && npm run build
```

## Evidence

- Stored experiment JSON: `bench_runs/<experiment-id>/experiment.json`
- Charts and source data: `docs/evidence/benchmarks/`
- Report: `sim/reports/benchmark_report.md`
- Chart regeneration: `python -m sim.bench charts --experiment <experiment-id>`
