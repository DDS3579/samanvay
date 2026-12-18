# Model Selection and Fallback (S-17)

The ladder is fixed: validated Gradient Boosting → validated Ridge →
exponential decay baseline → explicit unavailable. A more complex model is
never selected only because it trained.

## Models

### Model 1: per-farm exponential decay

For each farm and pack `m_min`:

```text
m(t) = m_min + (m0 - m_min) * exp(-k * t)
ln(m - m_min) = ln(m0 - m_min) - k * t
```

- Uses valid calibrated observations from approximately the preceding 2 hours.
- Uses actual elapsed time in hours.
- Excludes watering and rain-affected intervals and invalid readings.
- Rejects fits with fewer than 4 samples, span under 10 minutes, moisture
  within 1 percentage point of `m_min`, non-drying slopes, `k` outside
  `[1e-4, 2.0]` per hour, or residual R² below `0.3`.
- Exposes `k_per_hour`, fit window, sample count, residual R² and a reason when
  invalid. A failed fit never invents a coefficient.
- `m_min` comes from the active pack (`packs/irrigation.yaml`, default 15.0 for
  configured farms). `m_min` must be below critical moisture.

### Model 2: per-farm Ridge regression

- Separate artifact per farm and horizon (`1800 s`, `3600 s`).
- Pipeline: `FeaturePreprocessor` (training median imputation, standard
  scaling, missing indicators) then closed-form Ridge with unpenalised
  intercept and `alpha = 1.0`, solved with NumPy normal equations.
- Training window: last 3 days of eligible cleaned data.
- Minimum 5 samples per horizon.
- Refit every 30 minutes by `ForecastRetrainMonitor`; no overlapping jobs; no
  retraining on dashboard page load.
- Metadata records model version, trained timestamp, window, sample count,
  exact feature schema, preprocessor parameters, validation metrics and data
  provenance.

NumPy is used for Ridge because the runtime's Application Control policy blocks
scikit-learn compiled DLLs. The objective matches scikit-learn
`Ridge(alpha=1.0, fit_intercept=True)`.

### Model 3: gradient boosting

- Uses scikit-learn `HistGradientBoostingRegressor` with deterministic
  parameters: `max_iter=60`, `max_depth=3`, `learning_rate=0.1`,
  `random_state=0`, `early_stopping=False`, `l2_regularization=0.0`.
- Eligible only with at least 80 samples and a training span of at least 2
  days per horizon.
- Imported lazily. If unavailable or fitting fails, training records
  `GRADIENT_BOOSTING_UNAVAILABLE` or `GRADIENT_BOOSTING_FIT_FAILED` and falls
  back to Ridge.
- **Environment blocker:** on the current Windows host, importing
  `sklearn.linear_model` or `sklearn.ensemble` fails with
  `ImportError: DLL load failed ... blocked by an Application Control policy`
  (`_random`, `_argkmin`). Ridge is therefore implemented without scikit-learn
  and gradient boosting falls back to Ridge. Selection logic is implemented and
  tested with injected estimators.

## Validation and selection

- Split examples chronologically (80% train / 20% validation) with a purge gap:
  training examples whose target horizon reaches the validation boundary are
  removed. No shuffling and no overlapping target windows.
- Evaluate MAE, R² and sample count with the persistence baseline
  (`prediction = current moisture`) on the same validation rows.
- Selection per farm and horizon:
  1. Boost if it is eligible and its validation MAE is lower than Ridge.
  2. Otherwise Ridge if its validation MAE is lower than persistence.
  3. Otherwise `selected_model = "none"`; serving uses the valid exponential
     baseline when available, otherwise explicit unavailable.
- A failed or unvalidated training attempt preserves the previous valid
  artifact and is recorded in `training_attempts.json`.

## TTC selection

- Start from the latest valid calibrated moisture and the farm critical
  threshold (not wilt threshold).
- Step in 300-second increments with no future irrigation.
- A direct 30/60-minute model is not recursive, so TTC uses the validated
  exponential fallback and reports `ttc_model = "exponential_decay_fallback"`.
- If no stable trajectory exists, return `ttc_status = "unavailable"`.
- Maximum horizon is 48 hours. No crossing inside the horizon returns
  `beyond_horizon`, never a fabricated number.

## Diagrams

```mermaid
flowchart TD
    A[Chronological training examples] --> B[80/20 split + purge gap]
    B --> C[Fit Ridge per farm and horizon]
    B --> D{Boosting eligible: >=80 samples and >=2 days?}
    D -- No --> E[Ridge only]
    D -- Yes --> F[Fit HistGradientBoosting]
    F -->|unavailable or failed| E
    C --> G[Validate on future window]
    E --> G
    F --> G
    G --> H{Boosting MAE < Ridge MAE?}
    H -- Yes --> I[Select boosting]
    H -- No --> J{Ridge MAE < persistence MAE?}
    J -- Yes --> K[Select Ridge]
    J -- No --> L[No direct model; exponential fallback or unavailable]
```

```mermaid
flowchart LR
    A[Valid artifact vN] --> B[Retraining attempt]
    B -->|success| C[Write vN+1 metadata + attempt success]
    B -->|failure or no validated model| D[Keep vN artifact + log failed attempt]
    C --> E[Restart loads latest artifacts]
    D --> E
```
