# S-20 Test Matrix

Test file: `backend/tests/test_reservoir_s20.py`.
Dashboard tests: `dashboard/src/components/overview/resource-overview.test.tsx`.

| Area | Case | Test |
|---|---|---|
| Measurement | Valid calibrated readings, formula and percentage basis | `test_positive_depletion_forecast_formula_and_units` |
| Measurement | Missing observations | `test_missing_observations_unavailable` |
| Measurement | Stale observations | `test_stale_observation_unavailable` |
| Measurement | Invalid, out-of-range, uncalibrated | `test_invalid_and_out_of_range_and_uncalibrated` |
| Measurement | Irregular timestamps and noisy levels | `test_irregular_timestamps_and_noisy_levels` |
| Forecast | Stable reservoir, no countdown | `test_stable_reservoir_has_no_countdown` |
| Forecast | Increasing reservoir, no countdown | `test_increasing_reservoir_has_no_countdown` |
| Forecast | Reserve floor reached | `test_reserve_floor_reached` |
| Forecast | Beyond-horizon reported separately | `test_beyond_horizon_reported_separately` |
| Forecast | Insufficient history | `test_insufficient_history_unavailable` |
| Forecast | Unstable trend | `test_unstable_trend_unavailable` |
| Forecast | Invalid configuration / floor | `test_invalid_configuration_unavailable` |
| Net flow | Completed vs incomplete pumps, attribution, no double counting | `test_pump_attribution_completed_only_and_no_double_count` |
| Net flow | Cross-check with mapping; refill-aware decision | `test_pump_crosscheck_with_mapping_and_refill_aware_decision` |
| Net flow | Unknown flow calibration explicit | `test_unknown_flow_calibration_explicit` |
| Net flow | No consumption gives no false countdown | `test_no_consumption_no_false_countdown` |
| Volume | Piecewise interpolation, extrapolation rejected, version kept | `test_volume_mapping_interpolation_and_extrapolation_rejected` |
| Volume | Active pack has no mapping | `test_active_pack_default_has_no_volume_mapping` |
| Volume | Invalid geometry rejected | `test_invalid_mapping_config_rejected` |
| Volume | Percentage-only never yields litres | `test_percentage_only_never_has_litres` |
| S-15 | Valid early forecast activates before 30% fallback | `test_s15_valid_forecast_triggers_early_drought_before_refill` |
| S-15 | Invalid/stale forecast is UNKNOWN, no fallback, no commands | `test_s15_invalid_forecast_does_not_masquerade_valid` |
| S-15 | Manual release rules | `test_s15_manual_release_rules_preserved` |
| S-15 | No-known-refill conservative decision | `test_s15_no_known_refill_conservative_decision` |
| Events/API | Change-only event publishing | `test_websocket_events_change_only` |
| Events/API | GET /api/forecast/reservoir fields and no exception leak | `test_reservoir_forecast_api_equivalent` |
| Simulator | Normal depletion forecast | `test_sim_scenario_normal_depletion_forecast` |
| Simulator | Drought early S-15 activation before 30% | `test_sim_scenario_drought_activates_s15_before_30_fallback` |
| Simulator | Refill changes net trend | `test_sim_scenario_refill_changes_trend` |
| Simulator | Stable no countdown | `test_sim_scenario_stable_no_countdown` |
| Simulator | Sensor failure stale unavailable | `test_sim_scenario_sensor_failure_stale_unavailable` |
| Simulator | Deterministic repeated runs | `test_sim_scenarios_deterministic_repeated_runs` |
| Dashboard | Valid estimate, percentage basis, reserve floor not empty | `ResourceOverview` forecast tests |
| Dashboard | Unavailable reason, stale freshness | `ResourceOverview` unavailable test |
| Dashboard | Drought notice, reason, unknown refill, floor | `ResourceOverview` drought test |
| Regression | Existing S-15 drought/control tests | `backend/tests/test_control_s15.py` |
| Regression | Event type exact set | `backend/tests/test_event_bus.py` |
| Regression | API route exact list | `backend/tests/test_api.py` |

## Commands run

```bash
.venv/Scripts/python.exe -m pytest backend/tests/test_reservoir_s20.py backend/tests/test_control_s15.py backend/tests/test_event_bus.py backend/tests/test_api.py -q
.venv/Scripts/python.exe -m pytest backend/tests -q
cd dashboard && npx tsc --noEmit && npx vitest run
```

## Coverage limitations

- Validated litre-mode tests use an injected fixture mapping. The active
  `irrigation` pack has no validated volume mapping, so production defaults to
  percentage estimates.
- No hardware reservoir exists in this workspace; all end-to-end simulator
  results are SIMULATED and isolated in temporary test databases.
- S-19 weather integration is unavailable; refill remains UNKNOWN unless an
  explicit test provider is supplied.
- Screenshot verification is limited to the captured Home view described in the
  evidence document; every breakpoint was not screenshotted.
