# S-18 Test Matrix

## 1. Test commands and exact results

Workspace: `C:\Projects\NSS\samanvay` (Git Bash, Windows, Python 3.15.1 venv).

| Check | Command | Result |
| --- | --- | --- |
| S-18 backend tests | `.venv/Scripts/python.exe -m pytest backend/tests/test_forecast_s18.py -q` | **19 passed** |
| S-17 regression + S-18 | `.venv/Scripts/python.exe -m pytest backend/tests/test_forecast_s17.py backend/tests/test_forecast_s18.py -q` | **44 passed** |
| Full backend regression (S-08..S-18) | `.venv/Scripts/python.exe -m pytest backend/tests -q --tb=short` | **806 passed, 2 skipped** (existing intentional skips: allocator/urgency blueprint PDF absent) |
| Dashboard typecheck | `cd dashboard && npx tsc --noEmit` | **exit 0** |
| Dashboard S-18 + analytics tests | `cd dashboard && npx vitest run src/components/analytics/s18-forecast-evaluation.test.tsx src/components/analytics/analytics-view.test.tsx` | **12 passed (2 files)** |
| Dashboard full suite | `cd dashboard && npx vitest run` | **256 passed (46 files)** |
| Dashboard production build | `cd dashboard && npm run build` | **exit 0** (static pages generated) |
| Python lint | `.venv/Scripts/python.exe -m ruff check <S-18 files>` | **All checks passed** |
| Evidence generator | `.venv/Scripts/python.exe -m backend.app.forecast.evidence --date 2026-12-17` | **exit 0**, 6 PNGs + manifest written |

Note: after the full dashboard suite (256 passed), the scatter axis domain in
`prediction-accuracy.tsx` was changed from fixed 0–100 to a data-padded zoom for
readability; `tsc --noEmit` and the 12 S-18/analytics tests were rerun and passed
after that edit, and the production build was rerun successfully.

## 2. Backend test coverage (`backend/tests/test_forecast_s18.py`)

| Requirement | Test(s) |
| --- | --- |
| Snapshots captured once per forecasting cycle; deterministic IDs | `test_snapshot_capture_is_deterministic_and_idempotent`, `test_monitor_tick_captures_snapshots_from_forecast_cycle` |
| Dashboard/forecast reads do not create duplicate snapshots | `test_dashboard_forecast_reads_do_not_create_snapshots` |
| Model/version/provenance persist across restart | `test_snapshot_provenance_and_models_survive_restart` |
| Original prediction immutable; actual attached later | `test_matching_uses_target_time_and_attaches_actual_without_rewriting_prediction` |
| Invalid/uncalibrated/out-of-range/far readings excluded | `test_matching_excludes_invalid_uncalibrated_out_of_range_and_far_readings` |
| Matching tolerance configurable and enforced | `test_matching_tolerance_is_configurable_and_enforced` |
| Awaiting/unmatched states; no future-data leakage | `test_awaiting_and_unmatched_are_preserved_and_no_future_data_leaks`, `test_eligible_readings_filters_future_timestamps` |
| One actual reading not reused across snapshots | `test_one_actual_reading_is_not_reused_across_snapshots` |
| MAE, R², sample counts, 30/60 separation | `test_evaluation_metrics_mae_r2_samples_and_horizon_separation` |
| Empty evaluation has no fabricated zero metrics | `test_empty_evaluation_period_does_not_fabricate_zero_metrics` |
| Undefined R² for constant actual values | `test_r2_is_undefined_for_constant_actual_values` |
| Simulator vs hardware/source groups never combined | `test_source_and_provenance_groups_are_never_combined` |
| Offline validation separate from operational metrics | `test_offline_validation_is_separate_from_operational_metrics` |
| API validation, filtering, unavailable states, separate offline fields | `test_api_snapshots_evaluation_validation_and_separation` |
| PNG exports valid, poster dimensions, provenance, empty refusal | `test_png_exports_are_valid_poster_resolution_and_refuse_empty`, `test_export_functions_refuse_unavailable_overlay` |
| Store rejects invalid tolerance/limit | `test_snapshot_store_rejects_negative_tolerance` |
| S-08..S-17 regression | Full suite 806 passed / 2 skipped; API/WS route lists updated for new forecast routes |

## 3. Dashboard test coverage (`dashboard/src/components/analytics/s18-forecast-evaluation.test.tsx`)

| Requirement | Test |
| --- | --- |
| Observed solid segments, dashed forecast, +30/+60 target timestamps, title/model/provenance/freshness | `draws observed solid segments with gaps and a dashed forecast at +30/+60 timestamps` |
| Missing readings preserved as separate observed path segments | `keeps disconnected observed runs as separate paths` |
| Invalid forecast shows unavailable notice, no forecast path, export disabled | `shows an honest unavailable state and refuses export when forecast is invalid` |
| Overlay PNG download request | `downloads a PNG from the export route` |
| Scatter points, diagonal, MAE/R²/samples, separate offline validation and synthetic label | `renders scatter points, diagonal, metrics and separate offline validation` |
| No matches => empty state, no zero metrics, export disabled, offline unavailable | `shows empty state and no fabricated zero metrics when no matches exist` |
| Undefined R² and switching 30/60 horizons sends separate requests/results | `shows undefined R-squared for one sample and switches 30/60 horizons separately` |
| Accuracy PNG export includes farm and horizon | `requests an accuracy PNG export with farm and horizon` |

Existing `analytics-view.test.tsx` was extended so its fetch stub handles
`/api/forecast` and `/api/forecast/evaluation`; all four pre-existing analytics
tests still pass.

## 4. Evidence and interface verification status

| Artifact | Verification |
| --- | --- |
| `docs/evidence/s18_overlay_farm_a_2026-12-17.png` | Generated from persisted synthetic records; visually inspected: connected solid observed line, dashed +30/+60 forecast, non-overlapping labels, `SIMULATED DATA`, model/freshness/footer; 2100x1200 PNG. |
| `docs/evidence/s18_overlay_farm_b_2026-12-17.png` | Generated; 2100x1200 PNG. |
| `docs/evidence/s18_accuracy_farm_a_30m_2026-12-17.png` | Generated; visually inspected: scatter points, dashed y=x, zoomed readable axes, metrics/footer, `SIMULATED DATA`; 1800x1350 PNG. |
| `docs/evidence/s18_summary_farm_a_30m_2026-12-17.png` | Generated; visually inspected: no title/badge overlap, operational and offline sections separate, evaluation interval, tolerance, export date; 1800x1200 PNG. |
| `docs/evidence/s18_accuracy_farm_a_60m_2026-12-17.png` | Generated and visually inspected; 1800x1350 PNG. |
| `docs/evidence/s18_summary_farm_a_60m_2026-12-17.png` | Generated and visually inspected; 1800x1200 PNG. |
| `docs/evidence/s18_export_manifest.json` | Matching counts (20 matched / 0 awaiting / 0 unmatched), metrics, dimensions. |
| `docs/evidence/screenshots/s18-analytics-forecast-evaluation-2026-12-17.png` | Captured from the running dashboard + backend on 127.0.0.1 with a temporary synthetic demo database (dark theme, 1440px viewport, full page); shows all three S-18 sections. Not hardware telemetry. |

## 5. Limitations and blocked criteria

- Real H-11 telemetry is absent; hardware-provenance live evaluation and real
  hardware PNG exports cannot be produced. Tests verify hardware labelling with
  persisted fixture/model records, not real sensors.
- Gradient Boosting remains unavailable because host Application Control blocks
  scikit-learn compiled DLLs; ridge/exponential fallback tested.
- Dashboard UI was verified with component fixtures and one live screenshot
  backed by synthetic persisted records. Nepali translations exist with key
  parity but a full Nepali visual regression screenshot was not captured.
- Mobile/tablet responsive layout relies on existing responsive Tailwind utility
  classes and was not separately screenshot-verified at every breakpoint.
