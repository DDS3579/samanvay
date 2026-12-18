# Predicted-versus-Actual Evaluation Architecture (S-18)

## 1. Snapshot persistence

S-17 did not persist historical forecast snapshots. S-18 adds the minimal
persistence extension in the existing SQLite database: table
`forecast_snapshots` via the `ForecastSnapshot` SQLAlchemy model in
`backend/app/models.py` (created by `Database.initialize()`).

Stored fields:

| Field | Meaning |
| --- | --- |
| `id` | Deterministic ID `fs-<sha256(farm_id|origin_epoch|horizon_s|target_epoch)[:40]>` |
| `farm_id` | Farm identifier |
| `forecast_created_at` | Forecast cycle/origin timestamp |
| `target_timestamp` | Origin + horizon |
| `horizon_s` | 1800 or 3600 seconds |
| `predicted_moisture` | Original forecast value (immutable) |
| `model_name`, `model_version` | Model selected by S-17 for that horizon |
| `training_provenance` | Provenance token from S-17 (for example `SIMULATED`, `REAL`) |
| `source_reading_timestamp` | Timestamp of the latest input reading used |
| `forecast_status`, `quality_status` | S-17 validity/quality status at capture |
| `source` | `simulation`, `hardware`, `mixed` or `unknown` |
| `match_status`, `match_reason` | `AWAITING_ACTUAL`, `MATCHED`, `UNMATCHED` and reason |
| `actual_moisture`, `actual_timestamp`, `match_distance_s`, `matched_at` | Attached later by matching only |

Uniqueness constraints: unique deterministic `id`, unique
`(farm_id, horizon_s, target_timestamp)` and unique
`(farm_id, horizon_s, actual_timestamp)`. Duplicate inserts from retries or
concurrent cycles are ignored and counted as duplicates.

### Capture lifecycle

```mermaid
flowchart LR
    M[ForecastRetrainMonitor.tick every poll] --> R[retrain_if_due]
    R --> C[capture_snapshots database, service]
    C --> T{latest snapshot age >= 1800 s or force?}
    T -->|no| SKIP[skipped_not_due]
    T -->|yes| FC[forecast_service.forecast_all now]
    FC --> E{active farm and valid/out_of_range status and finite value?}
    E -->|no| X[skipped_unavailable / reserved]
    E -->|yes| ID[deterministic ID + target uniqueness check]
    ID -->|new| INS[INSERT immutable prediction row AWAITING_ACTUAL]
    ID -->|exists| DUP[duplicate skipped]
    INS --> DB[(forecast_snapshots table)]
```

Key properties:

- Capture happens only from a forecasting cycle (`capture_snapshots()` called
  by `ForecastRetrainMonitor.tick` and by explicit service calls/tests).
- `GET /api/forecast`, opening `/analytics`, and dashboard refreshes never call
  capture and therefore cannot create snapshots.
- The capture interval is 30 minutes, aligned with S-17 retraining/telemetry
  cadence; a cycle with no new valid forecast records zero rows.
- Original predicted values, model/version, provenance and source fields are
  never rewritten after insert.

## 2. Forecast-to-actual matching lifecycle

Matching is implemented in `backend/app/forecast/snapshot_store.py` and runs
only when evaluation is requested with `match=True` (the evaluation API route)
or by the evidence workflow. It attaches actual columns only to predictions
whose target time has passed.

```mermaid
stateDiagram-v2
    [*] --> AWAITING_ACTUAL: snapshot captured
    AWAITING_ACTUAL --> AWAITING_ACTUAL: now <= target (TARGET_NOT_REACHED)
    AWAITING_ACTUAL --> MATCHED: target <= now and eligible calibrated reading within tolerance
    AWAITING_ACTUAL --> AWAITING_ACTUAL: target passed but now <= target+tolerance and no reading yet
    AWAITING_ACTUAL --> UNMATCHED: now > target+tolerance and no eligible reading
    MATCHED --> MATCHED: idempotent re-run (actual kept)
    UNMATCHED --> UNMATCHED: no later retroactive match
```

### Matching policy

- Default tolerance: **300 s** (`DEFAULT_MATCH_TOLERANCE_S`), configurable per
  query with `tolerance_s` (0..3600) and documented here. This is consistent
  with the 5-minute monitoring cadence and 30-minute S-16 synthetic telemetry
  (targets align exactly or within one sample interval).
- Candidate readings: same farm, metric `soil_raw`, timestamp inside
  `[target - tolerance, min(target + tolerance, now)]`, `calibrated = true`,
  `quality = valid`, finite `calibrated_value` in `[0, 100]`.
- Excluded: uncalibrated readings, non-valid quality states, missing values,
  out-of-range calibrated values, readings after the evaluation time `now`, and
  readings outside tolerance. No interpolation across gaps or between readings is
  performed.
- Selection: the eligible reading closest to the target timestamp (ties broken
  by timestamp). A per-`(farm_id, horizon_s)` used-timestamp set prevents one
  actual reading from being counted again for another snapshot of the same
  horizon. Snapshots whose target is more than tolerance in the past without an
  eligible reading become `UNMATCHED`; they are unavailable for evaluation.
- Actual columns are the only mutated fields. The original predicted value,
  model and provenance columns never change.
- `MATCHED` rows are not rematched; repeated evaluations are idempotent.

## 3. Evaluation metrics

Metrics reuse the S-17 functions `mean_absolute_error` and `r_squared` from
`backend/app/forecast/evaluation.py`.

For paired predictions `p_i` and matched actual observations `a_i`:

- **MAE** = `(1/n) * sum(|a_i - p_i|)` in percentage points.
- **R²** = `1 - sum((a_i - p_i)^2) / sum((a_i - mean(a))^2)`.
- R² is **undefined** (`null` in JSON, `Undefined` in the UI) when `n < 2` or
  when all actual values are constant.
- No matched samples produce `status = "unavailable"`, `reason =
  "NO_MATCHED_OBSERVATIONS"`, empty `groups` and no MAE/R² values; the UI never
  shows zero error for an empty evaluation.

```mermaid
flowchart LR
    S[Matched snapshots] --> G[Group by farm, horizon, training provenance, source, model, version]
    G --> A[Actual values a_i]
    G --> P[Predicted values p_i]
    A --> MAE[MAE = mean abs a_i - p_i]
    A --> R2[R2 = 1 - SSE / SST]
    P --> MAE
    P --> R2
    A --> N[sample_count, interval start/end]
    R2 --> U{n < 2 or constant a_i?}
    U -->|yes| UNDEF[null / Undefined]
    U -->|no| NUM[numeric R2]
    MAE --> OUT[operational evaluation metrics]
    N --> OUT
    UNDEF --> OUT
    NUM --> OUT
```

- Horizons are always separate groups (`horizon_s = 1800` and `3600`); the
  dashboard switches between 30 and 60 minutes with dedicated controls.
- Groups are keyed by farm, horizon, training provenance, observation source,
  model and version, so simulator and hardware records are never merged.
- **Operational metrics** come from persisted snapshots matched to later actual
  observations and appear in `groups` and `matches`.
- **Offline validation metrics** come from the S-17 artifact metadata
  (`validation_metrics`, selected model, persistence baseline) and appear only
  in the separate `offline_validation` field and a separate UI card. They are
  never combined with operational results. Synthetic evaluation sources are
  labelled `Synthetic offline validation data`.

## 4. API contract and bounds

`GET /api/forecast/evaluation` params: `farm_id`, `horizon_minutes` (30/60),
`start`, `end` (target range), `limit` (1..5000), `as_of`, `tolerance_s`
(0..3600). It runs matching (cheap SQL reads/writes) and reads stored artifacts
for offline validation; it never retrains or recalculates model predictions.
`GET /api/forecast/snapshots` is bounded to 2000 rows and returns counts even
when no rows exist. Both return explicit `status`/`reason` unavailable states.

The dashboard predicted-versus-actual scatter uses the same `matches` and
`groups` from `/api/forecast/evaluation`, so chart points and metric cards
represent the same underlying records. The scatter X-axis is actual calibrated
moisture (%), Y-axis is predicted moisture (%), with a dashed `y = x` reference
diagonal; axis limits zoom to the data range with padding so clusters remain
readable.

## 5. Known limitations

- No real H-11 observations exist; operational evidence uses synthetic persisted
  records labelled `SIMULATED` with source `simulation`.
- The matching policy is nearest-within-tolerance and does not model sensor
  response lag beyond the configured tolerance.
- R² is reported as `Undefined` for single-sample and constant-actual groups;
  MAE is still shown for single samples.
- S-18 does not implement retroactive matching of previously `UNMATCHED` rows;
  once a target and tolerance window pass without data, the row stays unmatched.
