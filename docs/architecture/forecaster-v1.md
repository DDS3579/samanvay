# Forecaster v1 (S-17)

S-17 extends the existing SAMANVAY analytics, calibration and urgency stack with
per-farm soil-moisture prediction and time-to-critical (TTC). It predicts only:
the deterministic urgency engine evaluates, the allocator allocates, and the
safety engine gates commands. The forecaster has no MQTT publisher and cannot
write command rows.

## Components

| Component | Responsibility |
|---|---|
| `backend/app/forecast/features.py` | Timestamp-aware feature extraction, causal smoothing, training-only preprocessing |
| `backend/app/forecast/exponential.py` | Per-farm exponential dry-down baseline using pack `m_min` |
| `backend/app/forecast/training_data.py` | Causal 30/60-minute training examples and target-gap checks |
| `backend/app/forecast/evaluation.py` | Chronological splits, MAE, R², persistence baseline |
| `backend/app/forecast/models.py` | Ridge (NumPy closed-form) and optional HistGradientBoosting ladder |
| `backend/app/forecast/ttc.py` | Five-minute threshold-crossing projection with a 48-hour horizon |
| `backend/app/forecast/artifacts.py` | Filesystem metadata/artifact persistence and attempt log |
| `backend/app/forecast/service.py` | History loading, retraining lifecycle, forecast payloads, provenance |
| `backend/app/forecast/synthetic_eval.py` | Reproducible seed-101 train / seed-202 held-out evaluation |
| `backend/app/api/routes_forecast.py` | `GET /api/forecast` and `GET /api/forecast/provenance` |

Model artifacts live on disk under `data/forecast_models/` (not in the
telemetry database). The S-16 `sim/data/training_manifest.json` is written only
after a successful training run, so a fresh repository remains honestly
"not trained".

## Forecast states

Every farm response carries an explicit overall `status` and `reasons` codes.
No plausible number is emitted when inputs do not support one:

| Status | Meaning |
|---|---|
| `valid` | All supported outputs are inside physical bounds |
| `out_of_range` | A prediction was clipped to `[0, 100]`; `clipping_warning` and `warnings` expose it |
| `insufficient_data` | No usable calibrated history or insufficient drying history |
| `stale_input` | Latest calibrated telemetry is older than the freshness threshold |
| `invalid_input` | Latest moisture is missing, uncalibrated or out of range |
| `model_unavailable` | No validated direct model and no valid exponential fallback |
| `reserved` | Farm is not configured/deployed; included with explicit reserved status |

TTC has a separate `ttc_status`: `available`, `already_critical`,
`beyond_horizon` or `unavailable`, with `ttc_reason` and `ttc_source` metadata.
Predictions are bounded to `[0, 100]` percentage points by `bound_moisture`;
clipping is reported, not hidden.

## Pipeline diagrams

### Telemetry to feature engineering

```mermaid
flowchart LR
    T[Readings in SQLite] --> C[Calibration revision and quality checks]
    C -->|valid calibrated only| O[Timestamped observations]
    C -->|invalid, uncalibrated, stale| G[Preserved gap / exclusion marker]
    O --> S[Causal EMA smoothing]
    O --> L[15/30/60 minute timestamp slopes]
    O --> E[Latest air temp, humidity, soil temp]
    O --> W[Verified completed watering]
    S --> F[Feature vector]
    L --> F
    E --> F
    W --> F
    O --> H[Cyclical hour sin/cos]
    H --> F
    R[Rain probability S-19] -. unavailable before S-19 .-> F
```

### Per-farm model ladder and fallback

```mermaid
flowchart TD
    V[Validation MAE on chronological held-out window] --> P{Beats persistence?}
    P -- No --> N[No numerical model: explicit reason]
    P -- Yes --> R{Boosting eligible and beats Ridge?}
    R -- Yes --> GB[Gradient Boosting]
    R -- No --> RI[Ridge]
    GB --> OUT[Direct 30/60m prediction]
    RI --> OUT
    N --> EX{Valid exponential decay fit?}
    EX -- Yes --> E[Exponential fallback]
    EX -- No --> U[Unavailable output with reason]
    E --> OUT
```

### Training and retraining lifecycle

```mermaid
sequenceDiagram
    participant M as ForecastRetrainMonitor (30 min)
    participant S as ForecastService
    participant DB as Telemetry DB
    participant FS as data/forecast_models
    M->>S: retrain_if_due(now)
    S->>S: non-blocking training lock
    S->>DB: load last 3 days of readings and completed watering
    S->>S: chronological split + purge gap
    S->>S: Ridge / optional Boosting + validation selection
    alt success
        S->>FS: write versioned metadata.json (+ boosting pickle)
        S->>FS: update training_attempts.json
        S->>FS: write training_manifest.json
    else failure or no validated model
        S->>FS: append failed attempt
        S-->>S: preserve previous valid artifact
    end
```

### 30/60-minute prediction pipeline

```mermaid
flowchart LR
    Q[GET /api/forecast] --> L[Load 3-day history per configured farm]
    L --> Q1{Latest input fresh, valid, calibrated?}
    Q1 -- No --> U[Unavailable response with status and reasons]
    Q1 -- Yes --> F[Extract prediction features at now]
    F --> A{Artifact has validated direct model?}
    A -- Yes --> D[Predict and clip to 0..100]
    A -- No or failure --> X{Valid exponential fit?}
    X -- Yes --> P[Predict exponential and clip]
    X -- No --> U2[Unavailable output with reason]
    D --> R[30m and 60m outputs + metadata]
    P --> R
```

### Five-minute TTC projection

```mermaid
flowchart TD
    C[Latest valid calibrated moisture] --> T{Already at or below critical?}
    T -- Yes --> Z[ttc_hours = 0, already_critical]
    T -- No --> M{Stable recursive model available?}
    M -- No --> V[ttc unavailable with reason]
    M -- No model fit --> U[No supported trajectory: unavailable]
    M -- Valid exponential fit --> S[Start 5-minute steps, no future irrigation]
    S --> P[moisture = m_min + (m - m_min) exp(-k * dt)]
    P --> K{moisture <= critical?}
    K -- Yes --> H[Return elapsed hours]
    K -- No --> B{Steps reach 48-hour horizon?}
    B -- No --> S
    B -- Yes --> BH[beyond_horizon, no invented number]
```

Direct Ridge/Boosting models are not treated as recursive. When a direct model
is selected, TTC uses the validated exponential fallback and labels the source
`exponential_decay_fallback`.

### Forecast-to-S-10 integration

```mermaid
flowchart LR
    F[ForecastService /api/forecast] --> A{Valid fresh forecast TTC?}
    A -- Yes --> E[Urgency engine: forecast_ttc component]
    A -- No --> I[Explicit TTC_UNAVAILABLE reason path]
    E --> U[Deterministic urgency score and bands]
    I --> U
    U --> AL[S-11 allocator]
    AL --> S14[S-14 safety gateway]
```

`UrgencyService` consumes only forecast entries with `status` `valid` or
`out_of_range` and a supported TTC. Unavailable TTC never becomes zero; it
follows the existing insufficient-data handling and preserves the formula and
weights. When no forecast provider is supplied (legacy unit fixtures), the
original `linear_30m_fallback` behavior remains unchanged.

## API example

`GET /api/forecast` on a fresh database returns every configured farm,
including reserved ones:

```json
{
  "generated_at": 1767268800,
  "active_pack": "irrigation",
  "forecast_version": "1.0.0",
  "model_name": "samanvay-forecaster-v1",
  "weather_available": false,
  "rain_probability_available": false,
  "count": 4,
  "farms": [
    {
      "farm_id": "farm_a",
      "status": "insufficient_data",
      "reasons": ["INSUFFICIENT_DATA", "NO_MOISTURE_OBSERVATIONS"],
      "forecast_timestamp": 1767268800,
      "predicted_moisture_30m": null,
      "predicted_moisture_60m": null,
      "ttc_hours": null,
      "ttc_status": "unavailable",
      "selected_model": {
        "moisture_30m": "none",
        "moisture_60m": "none",
        "ttc": "none"
      },
      "training_provenance": {
        "provenance": "NONE",
        "badge": "not_trained"
      }
    },
    {
      "farm_id": "farm_c",
      "status": "reserved",
      "reasons": ["RESERVED"],
      "predicted_moisture_30m": null,
      "predicted_moisture_60m": null,
      "ttc_status": "unavailable"
    }
  ]
}
```

A valid response includes `predicted_moisture_30m`, `predicted_moisture_60m`,
`forecast_30m`, `forecast_60m`, `ttc_hours`, `critical_threshold`, `m_min`,
`data_quality`, `model_training_timestamp`, `model_version`,
`validation_metrics`, `training_provenance`, `prediction_bounds` and
`warnings`. Internal stack traces and raw model objects are never returned.

## Provenance and limits

- Synthetic S-16 datasets are available for validation.
- No real H-11 field readings with calibration were available, so no real-data
  evaluation is reported.
- Synthetic validation metrics are not real-world forecasting accuracy.
- Rain probability remains `null` and is excluded from the active feature
  schema until S-19 supplies a trustworthy weather provider.
- HistGradientBoosting import is attempted lazily. On this Windows runtime the
  Application Control policy blocks scikit-learn compiled DLLs
  (`_random`, `_argkmin`), so training records
  `GRADIENT_BOOSTING_UNAVAILABLE` and falls back to validated Ridge. The
  implementation and selection rule are present for environments where the
  library loads.
- Dashboard support adds forecast cards and provenance only; S-18 overlay
  charts and poster PNG exports are not part of this milestone.
