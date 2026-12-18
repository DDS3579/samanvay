# S-19 Test Matrix

All automated S-19 tests use mocked HTTP and controllable clocks. No test calls
the live Open-Meteo service or writes the default runtime cache.

| Area | Requirement | Test coverage | Result |
| --- | --- | --- | --- |
| Provider request | Exact URL, hourly variables, `forecast_days=2`, `timezone=auto`, coordinates | `test_provider_builds_exact_open_meteo_request_and_normalizes` | Pass |
| Provider normalization | UTC conversion, timezone preserved, null preserved not zero | same test | Pass |
| Coordinates | Range validation in settings and provider; config rejects invalid env | `test_settings_and_provider_reject_invalid_coordinates`, `test_invalid_lat_lon_env_fail_configuration_validation` | Pass |
| Response validation | Units, array length, timestamps, ranges, missing variable, timezone | `test_normalization_rejects_malformed_schema_units_ranges_and_timestamps`, `test_non_hourly_increasing_timestamps_are_rejected` | Pass |
| Six-hour feature | Max not sum, six periods preserved, value/unit/method | `test_six_hour_feature_is_max_not_sum_and_preserves_hourly_values` | Pass |
| Feature unavailability | Fewer than six periods, null probability => unavailable not 0 | `test_six_hour_feature_unavailable_with_fewer_periods_or_null` | Pass |
| Cache | 30-minute cache hit without second request, persist/reload | `test_service_live_cache_persist_reload_and_events` | Pass |
| Fallback/states | LIVE, CACHED on failure, STALE after age, ERROR no cache | `test_provider_failure_uses_cache_then_stale_then_never_zero`, `test_no_cache_and_provider_failure_is_error_not_available` | Pass |
| Single-flight/retry | Concurrent callers share one refresh; bounded retries | `test_bounded_retry_and_single_inflight_refresh` | Pass |
| Events | `weather_update` only on material change; event type registered | `test_material_change_event_only_when_forecast_changes`, `backend/tests/test_event_bus.py` | Pass |
| API | `/api/weather` shape, offline unavailable, attribution, no traces; route lists updated | `test_weather_api_returns_unavailable_offline_without_traces`, `backend/tests/test_api.py`, `backend/tests/test_ws.py` | Pass |
| S-10 | Formula preserved, thresholds >60 and moisture > wilt+margin, unavailable reason | `test_s10_rain_discount_preserved_only_above_60_and_moisture_margin`, `test_urgency_service_reads_weather_feature_and_records_unavailable_reason`, `backend/tests/test_urgency.py` | Pass |
| S-17 schema | Old no-rain artifact compatible even with provider connected; rain schema trains/predicts and records provenance | `test_s17_old_model_ignores_weather_even_when_provider_connected`, `test_s17_training_uses_weather_schema_and_old_artifact_remains_compatible`, `backend/tests/test_forecast_s17.py` | Pass |
| Offline | Forecast and API stay available without weather; simulator untouched | `test_weather_api_returns_unavailable_offline_without_traces`, existing simulator tests | Pass |
| Dashboard | LIVE/CACHED/STALE/error/unavailable notices, attribution, six-hour max, expected mm, guard rejection, Nepali | `dashboard/src/components/weather/weather-card.test.tsx` | Pass |
| Regression | Existing backend/API/WS/urgency/forecast suites, dashboard suite and build | full backend pytest, dashboard `vitest run`, `tsc --noEmit`, `npm run build` | Pass |

## Check commands

```bash
.venv/Scripts/python.exe -m pytest backend/tests -q
cd dashboard && npx tsc --noEmit
cd dashboard && npx vitest run
cd dashboard && npm run build
```

## Mocked versus live

- **Mocked/automated:** all items in the table above. HTTP is replaced by a fake
  async client or fake provider and time is controlled by a fixed clock.
- **Live smoke:** a separate manual check calls the real Open-Meteo endpoint.
  Results are reported separately in the final report and are not part of the
  automated suite. If the network is unavailable, the smoke check reports that
  limitation rather than hiding it.
