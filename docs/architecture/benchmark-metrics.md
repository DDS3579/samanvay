# S-21 Benchmark Metrics

## Metric calculation pipeline

```mermaid
flowchart TD
    A[Isolated run: truth samples, commands, acks, safety records, predictions, fault observations] --> B[Water used: authoritative farm irrigated litres]
    A --> C[Crop stress: sort truth samples, integrate dt]
    A --> D[Eligible cumulative demand at each decision + delivered litres]
    A --> E[Critical crossings and first confirmed pump starts]
    A --> F[Pending 30m/60m predictions and exact/near truth match]
    C --> G[Per-farm and total stress hours; critical and wilt hours]
    D --> H[Service ratios x_i = min 1 delivered/demand; Jain J]
    E --> I[Episodes with responded flag and NO_RESPONSE kept]
    F --> J[Pooled MAE, seed spread, matched and unmatched counts]
    B --> K[aggregate_runs]
    G --> K
    H --> K
    I --> K
    J --> K
    K --> L[Mean, population std, min, max, n per scenario/policy and overall]
```

All metrics are calculated from actual recorded run data and kept at run level before
aggregation. Averages of run-level averages are not used where pooled denominators exist:
prediction MAE is pooled from `sum_abs_error / matched_samples`, and response coverage is
computed from total responded episodes / total eligible episodes. Standard deviation is the
population standard deviation across seed runs. Undefined metrics return `available: false`
with an explicit reason.

## A. Water used (litres)

- Source of truth: simulator `FarmSimulator.irrigated_litres` delta per farm, using pump
  flow rate times effective pump-active seconds. Total water used is the sum of delivered
  farm litres once.
- `requested_total_l`: policy ON requests before S-14 evaluation.
- `dispatched_total_l`: S-14 approved/clamped commands sent to the virtual actuator.
- `delivered_total_l`: actual farm-irrigated litres (the metric value).
- Reservoir pumped total is stored only as a cross-check; it is not added to delivered litres,
  so pump flow and tank depletion are never double-counted.
- Per-farm records keep the same requested/dispatched/delivered split and eligible demand.
- If a run cannot produce authoritative litres, water is marked `available: false` with a
  reason rather than inventing litres.

## B. Crop-stress hours

- Truth samples are recorded for each farm on the simulation timeline (10 s physics steps)
  from the simulator's ground-truth `moisture_pct`, not noisy controller telemetry.
- For each adjacent sample pair `(t_i, m_i)` to `(t_{i+1}, m_{i+1})`, the interval
  `dt = t_{i+1} - t_i` is counted once when `m_i < critical` or `m_i < wilt`.
  This is time-weighted integration, not a raw sample count.
- Time below both thresholds is counted once in stress hours; below-critical and
  below-wilt hours are also reported separately. Farm-hours = stress seconds / 3600.
- Controller decisions still use the noisy raw telemetry, calibration and quality pipeline.

## C. Jain's fairness index

- `x_i = min(1, delivered_l_i / eligible_cumulative_demand_l_i)`, where eligible cumulative
  demand accumulates the ground-truth target deficit converted to litres at each policy
  decision interval for farms below target.
- `J = (sum(x_i)^2) / (n * sum(x_i^2))`, bounded 0..1.
- The denominator `n` counts only farms with positive eligible demand. Zero-demand farms
  are excluded and listed in `zero_demand_farms_excluded`.
- If all service ratios are zero, fairness is undefined (`ALL_SERVICE_RATIOS_ZERO`), never 0.
  If no farm has positive demand, it is undefined (`NO_FARMS_WITH_POSITIVE_DEMAND`).
- Per-farm service ratios, demand and delivered litres are preserved in each run JSON.
- Caveat: a high fairness score does not automatically mean low crop stress or efficient
  water use. It only says service ratios were distributed evenly among farms with demand.

## D. Response time to critical

- A critical episode starts when ground-truth moisture crosses from `>= critical` to
  `< critical`; the crossing timestamp is linearly interpolated inside the 10 s step.
- A response is confirmed only by a virtual actuator acknowledgement with state `started`
  after the crossing. Dispatch or request time alone is not proof of response.
- Episodes keep farm, crossing timestamp, first confirmed pump-start timestamp, response
  time and `responded` bool. Unanswered episodes remain in the list as `NO_RESPONSE`
  (`responded: false`, `response_time_s: null`).
- Run summary reports eligible episodes, responded episodes, no-response episodes, coverage,
  mean/min/max/std response seconds. If no episodes responded, the metric is unavailable
  (`NO_RESPONSE_EPISODES`) but episodes are preserved.

## E. Prediction error

- Uses the real S-17 exponential-decay fit (`fit_exponential_decay`) on observed valid
  moisture history and `predict_exponential` at 30-minute and 60-minute horizons.
- Each snapshot stores predicted moisture, creation time, target time, horizon and model.
  Target truth is matched at the exact target timestamp or within 600 s tolerance; missing
  targets are counted as unmatched, never as zero error.
- Report separately per horizon: MAE in percentage points, seed spread (`std`, n_seeds),
  pooled matched sample count, unmatched count, model and version, provenance.
- Only Samanvay uses a forecast model. Fixed Timer, Equal Split and Threshold Only are
  marked `available: false` with `BASELINE_POLICY_NO_FORECAST_MODEL`; their missing forecast
  is never treated as zero error.

## S-20 reservoir forecast limitation

S-20 reservoir forecasting is not integrated into benchmark policy decisions because no
validated reservoir volume mapping/refill provider is configured for the offline scenario
world. Each run records `s20_reservoir_forecast.available: false` with
`S20_VOLUME_MAPPING_AND_REFILL_SOURCE_UNAVAILABLE_IN_BENCHMARK`. No fabricated reservoir
prediction is used or scored.
