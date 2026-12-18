# S-18 Forecast Evaluation Methodology and Synthetic Evidence

> **Provenance: SIMULATED DATA.** All PNG evidence in this document was
> generated from S-16 synthetic telemetry. No H-11 hardware telemetry was
> available in this workspace. Nothing here is a real-field accuracy claim.

## 1. Evidence workflow

Command:

```bash
.venv/Scripts/python.exe -m backend.app.forecast.evidence --date 2026-12-17
```

Generator: `backend/app/forecast/evidence.py`.

1. Loads `sim/data/synthetic_drought_seed101_60d.csv` (training seed 101) and
   `sim/data/synthetic_drought_seed202_60d.csv` (operating seed 202).
2. Seeds a temporary SQLite database with the last 72 hours of seed 101 for
   `farm_a` and `farm_b` (valid calibrated soil readings plus environment
   metrics; irrigation intervals recorded as completed commands).
3. Trains S-17 `ForecastService` artifacts (`hardware="sim"`, provenance
   `SIMULATED`, model version `v1`) on seed 101.
4. Seeds the operating window from seed 202 shifted one day after training,
   captured in five 30-minute forecast cycles. Each cycle:
   - seeds only observations up to the cycle time (no future data available);
   - calls `capture_snapshots(database, service, now=cycle_time, force=True)`;
   - produces +30 and +60 minute immutable forecast rows for both farms.
5. Exports overlay PNGs while the last input is fresh.
6. Seeds the remaining later observations through the end of the operating
   window, runs `match_snapshots(now=end+10 min, tolerance_s=300)` and exports
   accuracy and summary PNGs for `farm_a` at 30 and 60 minutes.
7. Writes `docs/evidence/s18_export_manifest.json` with matching counts,
   operational groups, offline validation items, and file dimensions.

The temporary database is deleted after export; PNG files and the manifest are
the persisted evidence.

## 2. Snapshot and matching results

- Forecast cycles: 5 per farm; snapshots captured: 20 total (2 farms x 2
  horizons x 5 cycles).
- Matching at `end + 10 min`, tolerance 300 s: `matched=20`,
  `awaiting_actual=0`, `unmatched=0`.
- Every row is labelled training provenance `SIMULATED`, observation source
  `simulation`.

## 3. Operational metrics (matched persisted snapshots)

These are **observed forecast performance** from the synthetic operating
window. They are separate from the S-17 held-out validation below.

| Farm | Horizon | Model / version | Samples | MAE (% pts) | R² | Provenance | Source |
| --- | --- | --- | --- | --- | --- | --- | --- |
| farm_a | +30 min | ridge / v1 | 5 | 0.3804 | -0.2993 | SIMULATED | simulation |
| farm_a | +60 min | ridge / v1 | 5 | 0.3037 | 0.0260 | SIMULATED | simulation |
| farm_b | +30 min | ridge / v1 | 5 | 0.8021 | -0.1463 | SIMULATED | simulation |
| farm_b | +60 min | ridge / v1 | 5 | 0.7556 | -0.0486 | SIMULATED | simulation |

The small synthetic operating window (five matched samples per farm/horizon)
makes R² unstable and often negative; this is expected and is not evidence of
real-field performance.

## 4. Offline validation (S-17 held-out; separate)

Offline validation is read from the trained artifact metadata and shown in a
separate dashboard card and separate `offline_validation` API field. It is
never merged with the operational metrics.

| Farm | Horizon | Model / version | Held-out samples | Offline MAE | Offline R² | Persistence baseline MAE | Evaluation source |
| --- | --- | --- | --- | --- | --- | --- | --- |
| farm_a | +30 min | ridge / v1 | 29 | 0.7349 | -0.1435 | 1.0345 | offline_synthetic_validation |
| farm_a | +60 min | ridge / v1 | 28 | 0.7314 | -0.1665 | 0.9536 | offline_synthetic_validation |
| farm_b | +30 min | ridge / v1 | 29 | 0.6931 | -0.0493 | 1.0466 | offline_synthetic_validation |
| farm_b | +60 min | ridge / v1 | 28 | 0.6562 | -0.0026 | 1.1196 | offline_synthetic_validation |

The shorter 72-hour training slice used for this evidence run differs from the
full 60-day S-17 benchmark in `docs/evidence/s17-model-results.md`; therefore
these offline numbers are not interchangeable with the S-17 60-day benchmark.
Both are labelled synthetic.

## 5. Evidence PNG files

All files are in `docs/evidence/` and were visually inspected after generation.

| File | Visualization | Farm / horizon | Dimensions | Export date |
| --- | --- | --- | --- | --- |
| `s18_overlay_farm_a_2026-12-17.png` | Historical observed + dashed forecast overlay | farm_a, +30/+60 min | 2100x1200 | 2026-12-17 |
| `s18_overlay_farm_b_2026-12-17.png` | Historical observed + dashed forecast overlay | farm_b, +30/+60 min | 2100x1200 | 2026-12-17 |
| `s18_accuracy_farm_a_30m_2026-12-17.png` | Predicted-vs-actual scatter with y=x diagonal | farm_a, +30 min | 1800x1350 | 2026-12-17 |
| `s18_summary_farm_a_30m_2026-12-17.png` | Compact evaluation summary with operational and offline metrics | farm_a, +30 min | 1800x1200 | 2026-12-17 |
| `s18_accuracy_farm_a_60m_2026-12-17.png` | Predicted-vs-actual scatter with y=x diagonal | farm_a, +60 min | 1800x1350 | 2026-12-17 |
| `s18_summary_farm_a_60m_2026-12-17.png` | Compact evaluation summary with operational and offline metrics | farm_a, +60 min | 1800x1200 | 2026-12-17 |

Each PNG includes title, axis labels and `%` units, farm, horizon, model/version,
sample count and metrics (or undefined R²), training provenance, observation
source, `SIMULATED DATA` banner and export date. Overlay PNGs also show model,
generation time, last input, input age, quality, critical threshold and the
forecast origin. Empty/unavailable charts are refused by the renderer.

The manifest `docs/evidence/s18_export_manifest.json` records these paths,
dimensions and exact metric payloads.

## 6. Dashboard screenshot

`docs/evidence/screenshots/s18-analytics-forecast-evaluation-2026-12-17.png`
shows the Charts page with the S-18 sections (Moisture Forecast, Prediction
Accuracy, Evaluation Context) rendered in the dark theme. It was captured from
a running dashboard backed by a temporary synthetic demo database (seed 101/202
data shifted to the current time and labelled `SIMULATED DATA`); it is not
hardware telemetry.

## 7. Reproducibility and limitations

- The workflow is deterministic for fixed synthetic inputs, model version and
  export date, except for the manifest `generated_at` wall-clock timestamp.
- The model selected for S-18 evidence depends on the 72-hour training slice;
  on another slice S-17 may fall back to persistence or exponential decay. This
  is reported honestly in model/version fields and exports.
- Real-field evaluation is blocked until real H-11 telemetry and a real
  training manifest exist; the dashboard and evidence pipeline will label them
  as hardware only when those records are present.
- Gradient boosting remains unavailable on this host (Application Control
  blocks scikit-learn compiled DLLs); S-17 ridge/exponential fallback remains in
  effect.
