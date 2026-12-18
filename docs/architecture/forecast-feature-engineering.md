# Forecast Feature Engineering (S-17)

Reusable feature extraction lives in `backend/app/forecast/features.py`. Every
feature uses only rows at or before the prediction timestamp; future data is
never read. Time-based windows use actual timestamps, not row counts.

## Features

| Feature | Definition | Missing behavior |
|---|---|---|
| `smoothed_moisture` | Causal exponential moving average of valid calibrated moisture (`alpha = 0.3`, gap reset after 2 hours) | `null`; never zero |
| `moisture_slope_15m` | Least-squares moisture rate over `[t - 15m, t]` in percentage points per hour | `null` if fewer than two distinct timestamps |
| `moisture_slope_30m` | Same over `[t - 30m, t]` | `null` when insufficient points |
| `moisture_slope_60m` | Same over `[t - 60m, t]` | `null` when insufficient points |
| `air_temperature_c` | Latest valid air temperature within 30 minutes of `t` | `null`; missing indicator in preprocessing |
| `humidity_pct` | Latest valid humidity within 30 minutes of `t` | `null`; missing indicator |
| `soil_temperature_c` | Latest valid soil temperature within 30 minutes of `t` | `null`; missing indicator |
| `hour_sin`, `hour_cos` | Cyclical UTC hour-of-day encoding | Always available |
| `minutes_since_watering` | Minutes since latest verified completed pump watering at or before `t` | `null` when no verified completion |
| `rain_probability_6h` | Future S-19 probability of precipitation over 6 hours | Not in active schema; always `null` until S-19 |

## Rules

- **Eligible moisture**: calibrated and `quality == "valid"` and in `[0, 100]`.
  Uncalibrated, invalid, stale, missing and superseded-calibration rows are
  excluded from model training and from prediction input.
- **Gaps**: excluded rows keep their timestamps in the source series; the EMA
  resets after a gap longer than two hours. Missing values are never filled
  with zero.
- **Smoothing**: causal EMA (`alpha = 0.3`). The value at time `t` depends only
  on observations at or before `t`, so there is no future leakage.
- **Slopes**: ordinary least squares over actual timestamps inside each
  window, multiplied by 3600 to report percentage points per hour. Duplicate
  timestamps collapse to the last value.
- **Environmental sensors**: only existing valid sensor metrics are used. The
  service aligns environment readings to each soil observation within 60
  seconds; extraction then applies the 30-minute freshness limit.
- **Watering**: derived only from trustworthy completed watering evidence
  (`CommandRecord.state == "done"` for pump `on`). Pending, requested or
  dispatched-only commands do not count. Future completions are ignored.
- **Farm separation**: each farm is processed and fitted independently. A model
  artifact is keyed by `farm_id` and horizon.
- **Rain probability**: schema-compatible variant `feature_names(True)` includes
  `rain_probability_6h`, but until S-19 exists the active no-rain schema is
  used. No 0% value is invented.

## Preprocessing

`FeaturePreprocessor` is fitted on training rows only:

1. Learn the median of each feature from training data.
2. Learn mean and standard deviation after median filling.
3. Transform rows into standardized values plus a `<name>__missing` indicator
   (1 when the value was missing).

The learned parameters and exact feature schema are serialized in model
metadata. Missing values are therefore explicit in the model input and are not
disguised as sensor readings.

## Diagram

```mermaid
flowchart TD
    A[Calibrated telemetry rows] --> B{Quality, calibration, range valid?}
    B -- No --> C[Exclude and preserve gap]
    B -- Yes --> D[Sort by timestamp]
    D --> E[Causal EMA moisture]
    D --> F[Least-squares slopes 15/30/60m]
    D --> G[Aligned environmental readings]
    D --> H[Verified watering completions]
    D --> I[UTC hour sin/cos]
    E --> J[FeatureRow / PredictionFeatures]
    F --> J
    G --> J
    H --> J
    I --> J
    J --> K[TrainingExamples with +30m/+60m targets]
    K --> L[Training-only median + scaling + missing indicators]
```
