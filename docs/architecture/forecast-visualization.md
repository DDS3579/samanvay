# Forecast Visualization Architecture (S-18)

## 1. Scope and S-17 dependency

S-18 extends the existing S-17 forecasting pipeline and the existing Charts
page (`/analytics`). It does not add a second forecasting engine or a separate
dashboard.

The overlay consumes only the S-17 `GET /api/forecast` response. A forecast is
drawn only when the S-17 response reports `status` `valid` or `out_of_range`
with finite `predicted_moisture_30m` / `predicted_moisture_60m` values and a
current observed moisture value. S-17 produces point forecasts only: no
validated prediction intervals exist, so S-18 draws no confidence intervals and
extrapolates no point beyond the engine's +30 and +60 minute targets.

The S-17 model metadata (`model_version`, selected model per horizon,
`training_provenance`, `model_training_timestamp`) and freshness fields
(`forecast_timestamp`, `last_input_timestamp`, `data_quality`) are displayed
next to the chart.

## 2. Dashboard components

| Component | File | Role |
| --- | --- | --- |
| `AnalyticsView` | `dashboard/src/components/analytics/analytics-view.tsx` | Existing Charts page. Keeps farm/metric/range controls and places S-18 sections for farm nodes before the historical chart. |
| `MoistureForecastSection` | `dashboard/src/components/analytics/forecast-overlay.tsx` | Section A: calibrated observed solid line plus dashed +30/+60 forecast from the forecast origin; provenance/model/freshness; overlay PNG export. |
| `PredictionAccuracySection` | `dashboard/src/components/analytics/prediction-accuracy.tsx` | Sections B and C: predicted-versus-actual scatter, separate 30/60 selector, operational metrics, separate S-17 offline validation, evaluation context, accuracy/summary PNG export. |
| `ForecastProvenanceBadge` | `dashboard/src/components/analytics/forecast-provenance-badge.tsx` | Reused S-16/S-17 training-provenance badge. |
| API client | `dashboard/src/lib/api.ts` | `fetchForecastSnapshots`, `fetchForecastEvaluation`, `fetchForecastExport`, `downloadForecastExport`. |
| Translations | `dashboard/src/i18n/en.json`, `ne.json` | All new `s18.*` keys in English and Nepali, key parity 1014/1014. |

Farm selection uses the existing node selector. When the reservoir node is
selected, the farm-only S-18 sections are not rendered. The existing time-range
buttons control the historical window passed to the overlay (`seriesStart`,
`seriesEnd`, `groups`) and the normal series request. The forecast horizon and
accuracy query are independent of the selected display range.

## 3. Overlay data flow

```mermaid
flowchart LR
    DB[(SQLite readings)] --> A[GET /api/analytics/series]
    Art[models/forecast artifacts] --> S17[ForecastService.forecast_node]
    DB --> S17
    S17 --> F[GET /api/forecast]
    A --> V[AnalyticsView]
    F --> O[MoistureForecastSection]
    V -->|groups, start, end, farmId| O
    O --> G1[Observed calibrated segments]
    O --> G2[Forecast origin + target points]
    G1 --> SVG[SVG overlay chart]
    G2 --> SVG
    SVG --> UI[Charts page /analytics]
    O -->|kind=overlay| E[GET /api/forecast/export]
    E --> PNG[Poster PNG download]
```

### Overlay rendering rules

- **Observed line**: calibrated soil-moisture groups only (`calibrated=true`,
  `unit="%"`); solid line in the brand colour. Raw ADC and non-calibrated groups
  are never used as observed moisture.
- **Gaps**: segments split at recorded gaps and at jumps that are wider than the
  normal cadence. Normal sampling intervals (for example 30-minute S-16
  telemetry) stay connected; a gap that skips samples stays disconnected.
- **Forecast segment**: starts at the forecast origin (`forecast_timestamp`) at
  the latest observed `current_moisture` and connects only to actual target
  timestamps (`origin + 1800 s`, `origin + 3600 s`) with finite predicted values.
  It is dashed and uses a distinct colour and marker. Missing horizons are
  omitted, never extrapolated.
- **Future axis**: the time domain extends to the last forecast target plus a
  small margin for labels; the current observation time is marked as the
  forecast origin.
- **Unavailable state**: a non-valid forecast status or missing horizon shows an
  explicit `Forecast unavailable` notice with the S-17 reason and no forecast
  path. Export is disabled. Historical observations may still be drawn.
- **Provenance**: model, model version, generation time, input freshness, source
  (`Simulator`, `Hardware`, `Unknown`), the training badge and an explicit
  `SIMULATED DATA` label appear beside the chart when the provenance is
  synthetic. `HARDWARE DATA` appears only when provenance is real and not mixed.
- **Legend**: `Observed`, `Forecast` and `Forecast origin`.
- **Accessibility**: descriptive `aria-label`, title tooltips on forecast points,
  keyboard-focusable controls and existing theme tokens for dark/light modes.

## 4. API additions

All routes are under the existing forecast router; `/api/forecast` is
unchanged.

| Route | Purpose |
| --- | --- |
| `GET /api/forecast/snapshots` | Bounded snapshot history by `farm_id`, `horizon_minutes` (30/60), target `start`/`end`, `limit` (1..2000). |
| `GET /api/forecast/evaluation` | Operational matches and metrics by `farm_id`, `horizon_minutes`, target range, `limit` (1..5000), optional `as_of` and `tolerance_s` (0..3600). Returns `offline_validation` separately. |
| `GET /api/forecast/export` | PNG export for `kind=overlay|accuracy|summary`, required `farm_id`, required `horizon_minutes` for accuracy/summary, optional range and `as_of`. |

Unknown farms return `404`, invalid horizons/ranges/limits return `422`, and
unavailable evidence returns `409` with an API error code (`NO_MATCHED_OBSERVATIONS`,
`FORECAST_UNAVAILABLE`, etc.). Raw model objects and stack traces are never
returned.

## 5. Poster-ready PNG export workflow

```mermaid
flowchart TD
    U[User clicks export or evidence workflow runs] --> Q{kind}
    Q -->|overlay| OV[build_overlay_data]
    Q -->|accuracy / summary| EV[build_evaluation_payload + match_snapshots]
    OV --> VAL1{observed points + valid forecast?}
    EV --> VAL2{matched groups for farm/horizon?}
    VAL1 -->|no| REF[ExportError -> HTTP 409 / CLI failure]
    VAL2 -->|no| REF
    VAL1 -->|yes| M1[matplotlib Agg 150 dpi overlay]
    VAL2 -->|yes| M2[accuracy scatter or summary text]
    M1 --> OUT[PNG bytes + Content-Disposition filename]
    M2 --> OUT
    OUT --> DASH[Dashboard blob download]
    OUT --> EVID[docs/evidence/s18_*.png + manifest]
```

The backend renderer is `backend/app/forecast/export.py` using the installed
`matplotlib` Agg backend at 150 dpi, consistent with `sim/plotting.py`. No new
charting dependency was added.

Export requirements enforced by the renderer:

- resolution: overlay 2100x1200, accuracy 1800x1350, summary 1800x1200;
- white background, readable titles, axis labels with `%` units, farm, horizon,
  model/version, sample count, MAE/R² (or `undefined`), training provenance and
  source, and export date;
- explicit `SIMULATED DATA` banner for synthetic provenance; real hardware label
  only when both training provenance and observation source are real hardware;
- empty or unavailable charts raise `ExportError` and are never written as
  evidence;
- overlay annotation spacing and axis margins avoid clipped or overlapping
  labels at poster dimensions.

The evidence generator is `python -m backend.app.forecast.evidence`; it writes
PNG files and `docs/evidence/s18_export_manifest.json` without overwriting
unrelated files.

## 6. Known limitations

- Real H-11 hardware telemetry is not present in this workspace; all evidence
  PNGs and screenshots come from S-16 synthetic data and are labelled
  `SIMULATED DATA`.
- No validated prediction intervals exist in S-17, so none are drawn.
- The overlay displays only the horizon targets (+30 and +60 minutes) returned
  by S-17; it does not interpolate a continuous forecast curve between them.
- Browser screenshots use a temporary synthetic demo database, not production
  telemetry.
