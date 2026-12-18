# S-21 Benchmark Report — Samanvay vs Baseline Allocation Policies

- **Experiment identifier:** `bench-d3e4eb5ff131`
- **Status:** `completed`
- **Configuration version:** `bench-1.0.0`
- **Started:** 2026-12-18T14:30:33.910354+00:00
- **Ended:** 2026-12-18T14:36:44.088626+00:00
- **Provenance:** `SIMULATED`
- **Scenarios:** normal_week, drought, heatwave, rain_forecast, sensor_failure
- **Policies:** fixed_timer, equal_split, threshold_only, samanvay
- **Seeds:** 101, 202, 303, 404, 505
- **Expected runs:** 100
- **Completed runs:** 100
- **Failed runs:** 0

## Methodology

This benchmark uses one fresh isolated world for every scenario/seed/policy run.
A scenario and seed pair uses the same initial reservoir, initial soil moisture,
farm configuration, pump limits, weather model seed and duration for all four policies.
Exogenous weather and sensor random streams come from the seeded S-13 engine models.
Runs are independent and no reservoir, soil, command or sensor state carries between
policies. Each policy receives only information available at the decision time; truth
is used only by the evaluator after the run.

All ON requests pass through the shared S-14 safety gateway
(`backend.app.engine.safety.evaluate`) and the S-13 virtual actuator lifecycle.
Benchmark runs use no production MQTT broker, no hardware and no production telemetry
database. Decisions occur every 1800 virtual seconds; physics steps are 10 seconds.

### Policy definitions

- **Fixed Timer (A):** requests a configured 60 s dose every 7200 s for each farm,
  independent of urgency or moisture. Requested and delivered amounts are recorded separately.
- **Equal Split (B):** eligible farms with valid moisture below target split the available
  water equally, bounded by remaining demand, max pump delivery and the reserve floor.
  Leftover water is distributed alphabetically round-robin with one command per farm per cycle.
- **Threshold Only (C):** farms below the configured target threshold are served in
  deterministic farm-id first-come order while budget remains. No urgency ranking or forecast.
- **Samanvay (D):** real S-10 urgency scoring (`evaluate_urgency`) feeds the real S-11
  deterministic allocator (`allocate`). Drought mode sets the allocator critical-only
  restriction when the observed reservoir level is at/below the pack activation threshold.
  S-17 exponential forecasts provide prediction snapshots; S-14 safety gates every command.

### Metric definitions

- **Water used (litres):** authoritative simulator delivered farm litres summed once;
  per-farm requested, dispatched and delivered totals are kept in the JSON.
- **Crop-stress hours:** time-weighted integration of ground-truth moisture below critical
  or wilt. Time below both thresholds is counted once. Farm-hours = stress seconds / 3600.
- **Jain fairness:** demand-normalized service ratios
  `x_i = min(1, delivered_l / eligible_cumulative_demand_l)` for farms with positive
  eligible demand; `J = (sum(x_i)^2) / (n * sum(x_i^2))`. All-zero ratios are undefined
  (N/A). A high fairness value does not imply low crop stress or good efficiency.
- **Response time to critical:** ground-truth critical crossing to first confirmed pump
  start acknowledgement. Unanswered episodes stay `NO_RESPONSE`; responder coverage is reported.
- **Prediction error:** S-17 exponential forecast MAE for 30-minute and 60-minute
  horizons against later simulator ground truth. Only Samanvay uses a forecast model;
  baselines are N/A by design. Missing/unmatched predictions are counted, never zero error.

### Scenario coverage

- `normal_week`: 20 completed policy runs
- `drought`: 20 completed policy runs
- `heatwave`: 20 completed policy runs
- `rain_forecast`: 20 completed policy runs
- `sensor_failure`: 20 completed policy runs

## Overall comparison across scenarios

| Scenario | Policy | Water used L (mean ± sd, n) | Crop-stress farm-h (mean ± sd, n) | Jain fairness (mean ± sd, n) | Response time to critical | 30m forecast MAE | 60m forecast MAE |
| --- | --- | --- | --- | --- | --- | --- | --- |
| overall | Equal Split | 174.81 ± 103.43 (n=25) | 47.82 ± 58.82 (n=25) | 0.91 ± 0.16 (n=20) | 61.21 min ± 15.67 (n=5, responders 5/25, coverage 0.200) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) |
| overall | Fixed Timer | 162.86 ± 101.99 (n=25) | 49.90 ± 61.34 (n=25) | 0.92 ± 0.09 (n=20) | N/A — NO_RESPONSE (responders 0/20, coverage 0.000) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) |
| overall | Samanvay | 149.23 ± 94.64 (n=25) | 37.22 ± 51.84 (n=25) | 0.94 ± 0.10 (n=20) | 135.53 min ± 54.63 (n=10, responders 82/100, coverage 0.820) | 2.678 ± 1.336 pp (n_seeds=25, matched=2828, unmatched=0) | 4.609 ± 3.055 pp (n_seeds=25, matched=2812, unmatched=16) |
| overall | Threshold Only | 174.81 ± 103.43 (n=25) | 47.82 ± 58.82 (n=25) | 0.91 ± 0.16 (n=20) | 61.21 min ± 15.67 (n=5, responders 5/25, coverage 0.200) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) |

## Results by scenario and policy

| Scenario | Policy | Water used L (mean ± sd, n) | Crop-stress farm-h (mean ± sd, n) | Jain fairness (mean ± sd, n) | Response time to critical | 30m forecast MAE | 60m forecast MAE |
| --- | --- | --- | --- | --- | --- | --- | --- |
| drought | Equal Split | 0.00 ± 0.00 (n=5) | 132.96 ± 0.21 (n=5) | N/A | N/A — NO_RESPONSE (responders 0/10, coverage 0.000) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) |
| drought | Fixed Timer | 0.00 ± 0.00 (n=5) | 132.96 ± 0.21 (n=5) | N/A | N/A — NO_RESPONSE (responders 0/10, coverage 0.000) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) |
| drought | Samanvay | 0.00 ± 0.00 (n=5) | 132.96 ± 0.21 (n=5) | N/A | N/A — NO_RESPONSE (responders 0/10, coverage 0.000) | 0.640 ± 0.045 pp (n_seeds=5, matched=263, unmatched=0) | 0.697 ± 0.058 pp (n_seeds=5, matched=263, unmatched=0) |
| drought | Threshold Only | 0.00 ± 0.00 (n=5) | 132.96 ± 0.21 (n=5) | N/A | N/A — NO_RESPONSE (responders 0/10, coverage 0.000) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) |
| heatwave | Equal Split | 224.30 ± 1.91 (n=5) | 0.00 ± 0.00 (n=5) | 1.00 ± 0.00 (n=5) | N/A (no critical episodes) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) |
| heatwave | Fixed Timer | 172.80 ± 0.00 (n=5) | 0.00 ± 0.00 (n=5) | 0.97 ± 0.00 (n=5) | N/A (no critical episodes) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) |
| heatwave | Samanvay | 152.90 ± 1.65 (n=5) | 0.00 ± 0.00 (n=5) | 1.00 ± 0.01 (n=5) | N/A (no critical episodes) | 2.649 ± 0.105 pp (n_seeds=5, matched=420, unmatched=0) | 5.631 ± 0.144 pp (n_seeds=5, matched=412, unmatched=8) |
| heatwave | Threshold Only | 224.30 ± 1.91 (n=5) | 0.00 ± 0.00 (n=5) | 1.00 ± 0.00 (n=5) | N/A (no critical episodes) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) |
| normal_week | Equal Split | 317.20 ± 1.41 (n=5) | 105.10 ± 2.22 (n=5) | 1.00 ± 0.00 (n=5) | N/A — NO_RESPONSE (responders 0/10, coverage 0.000) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) |
| normal_week | Fixed Timer | 321.12 ± 3.53 (n=5) | 116.55 ± 1.40 (n=5) | 1.00 ± 0.00 (n=5) | N/A — NO_RESPONSE (responders 0/10, coverage 0.000) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) |
| normal_week | Samanvay | 299.02 ± 3.44 (n=5) | 51.70 ± 2.81 (n=5) | 1.00 ± 0.00 (n=5) | 184.94 min ± 10.17 (n=5, responders 77/85, coverage 0.906) | 2.530 ± 0.051 pp (n_seeds=5, matched=1602, unmatched=0) | 3.650 ± 0.032 pp (n_seeds=5, matched=1595, unmatched=7) |
| normal_week | Threshold Only | 317.20 ± 1.41 (n=5) | 105.10 ± 2.22 (n=5) | 1.00 ± 0.00 (n=5) | N/A — NO_RESPONSE (responders 0/10, coverage 0.000) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) |
| rain_forecast | Equal Split | 171.01 ± 1.81 (n=5) | 0.00 ± 0.00 (n=5) | 1.00 ± 0.00 (n=5) | N/A (no critical episodes) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) |
| rain_forecast | Fixed Timer | 172.80 ± 0.00 (n=5) | 0.00 ± 0.00 (n=5) | 0.94 ± 0.00 (n=5) | N/A (no critical episodes) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) |
| rain_forecast | Samanvay | 151.52 ± 1.48 (n=5) | 0.00 ± 0.00 (n=5) | 1.00 ± 0.00 (n=5) | N/A (no critical episodes) | 3.718 ± 0.068 pp (n_seeds=5, matched=298, unmatched=0) | 7.988 ± 0.099 pp (n_seeds=5, matched=297, unmatched=1) |
| rain_forecast | Threshold Only | 171.01 ± 1.81 (n=5) | 0.00 ± 0.00 (n=5) | 1.00 ± 0.00 (n=5) | N/A (no critical episodes) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) |
| sensor_failure | Equal Split | 161.52 ± 1.83 (n=5) | 1.02 ± 0.26 (n=5) | 0.64 ± 0.00 (n=5) | 61.21 min ± 15.67 (n=5, responders 5/5, coverage 1.000) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) |
| sensor_failure | Fixed Timer | 147.60 ± 0.00 (n=5) | 0.00 ± 0.00 (n=5) | 0.77 ± 0.01 (n=5) | N/A (no critical episodes) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) |
| sensor_failure | Samanvay | 142.72 ± 1.89 (n=5) | 1.44 ± 0.52 (n=5) | 0.76 ± 0.02 (n=5) | 86.13 min ± 31.39 (n=5, responders 5/5, coverage 1.000) | 4.616 ± 0.174 pp (n_seeds=5, matched=245, unmatched=0) | 9.235 ± 0.152 pp (n_seeds=5, matched=245, unmatched=0) |
| sensor_failure | Threshold Only | 161.52 ± 1.83 (n=5) | 1.02 ± 0.26 (n=5) | 0.64 ± 0.00 (n=5) | 61.21 min ± 15.67 (n=5, responders 5/5, coverage 1.000) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) | N/A (BASELINE_POLICY_NO_FORECAST_MODEL) |

Response time is shown in minutes (JSON stores seconds). Prediction MAE is shown in
percentage points with matched and unmatched sample counts. Undefined fairness runs
are excluded from fairness spread and counted in the aggregate JSON.

## Interpretation and trade-offs

Read water use, crop stress, fairness, response time and prediction error together.
A fixed schedule can deliver high total water while still missing critical periods.
Equal Split spreads water across eligible farms but does not rank urgency, and it can
spend equal shares on late or less urgent demand. Threshold Only reacts to low moisture
in deterministic order without forecast look-ahead, so its first-come order can affect
which farm receives water when budget is tight. Samanvay uses the real integrated
urgency/allocation pipeline and is constrained by the same safety gateway, but this
does not guarantee that it wins every metric or every scenario. Check the measured
tables above before drawing a conclusion; high Jain fairness alone is not proof of
low crop stress or efficient water use.

Observed patterns in this experiment (measured above; not a claim of universal superiority):
- `normal_week`: Samanvay delivered 299.02 ± 3.44 L vs 317.20 ± 1.41 L (Equal Split/Threshold)
  and 321.12 ± 3.53 L (Fixed Timer), with 51.70 ± 2.81 crop-stress farm-hours vs
  105.10 ± 2.22 and 116.55 ± 1.40. Samanvay confirmed 77/85 critical responses
  (coverage 0.906, mean 184.9 min) while each baseline had 0/10 responses (coverage 0).
- `sensor_failure`: Equal Split and Threshold Only had lower stress (1.02 ± 0.26 vs
  1.44 ± 0.52 farm-hours) and faster confirmed response (61.2 vs 86.1 min, both 5/5)
  than Samanvay, while Samanvay used less water (142.72 vs 161.52 L) and had higher
  mean Jain fairness (0.76 vs 0.64). This is a measured trade-off, not a clean sweep.
- `drought`: the scenario starts at 60 L of 500 L (12%), below the S-14 minimum level
  of 15%. Every policy's ON requests were safety-blocked, so all delivered 0 L, had
  0/10 critical responses, identical 132.96 farm-hours stress and undefined fairness
  (N/A for all 5 seeds). This scenario demonstrates fail-closed safety parity.
- `heatwave` and `rain_forecast`: no policy accumulated crop-stress farm-hours in these
  seeds; Samanvay used less water than the baselines and kept high mean fairness.
- Prediction error is measured only for Samanvay: overall 30-minute MAE 2.678 pp
  (matched 2828) and 60-minute MAE 4.609 pp (matched 2812, unmatched 16). Baseline
  prediction cells are N/A by design.

## Limitations and unavailable measurements

- S-20 reservoir forecasting is not available in the benchmark because no validated
  volume mapping/refill provider is configured. The metric is explicitly marked
  unavailable in each run's `forecast_provenance`.
- S-17 benchmark predictions use the real S-17 exponential-decay fit and prediction
  functions on in-memory observed histories. Full persisted model artifacts and
  retraining are exercised by the S-17/S-18 test suites, not created per benchmark run.
- Prediction error is unavailable for Fixed Timer, Equal Split and Threshold Only
  because they do not use a forecast model. This is reported as N/A, not zero.
- No external Open-Meteo weather is used in benchmark runs; weather is the seeded
  simulator weather so paired policies face identical exogenous conditions offline.
- Scenario faults, sensor noise and telemetry quality are simulated, not field data.

## Reproducibility

Re-run the same experiment configuration with `python -m sim.bench run ...`;
the deterministic experiment identifier reuses the stored results unless `--rerun` is set.
Regenerate charts and this report from stored JSON without simulation using:

```bash
python -m sim.bench charts --experiment bench-d3e4eb5ff131
python -m sim.bench report --experiment bench-d3e4eb5ff131
```
