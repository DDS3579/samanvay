# S-21 Benchmark Methodology

## Research question

Compare Samanvay's integrated urgency/allocation pipeline with three simpler allocation
policies under identical scenario, resource, weather and safety conditions. The benchmark
measures water use, crop stress, service fairness, response time to critical moisture and
forecast accuracy; it does not assume Samanvay wins every metric.

## Experiment design

- **Scenarios:** the five existing S-13 scenarios `normal_week`, `drought`, `heatwave`,
  `rain_forecast`, `sensor_failure`, loaded from `sim/scenarios/*.yaml`. No replacement or
  invented scenario is used.
- **Policies:** Fixed Timer, Equal Split, Threshold Only, Samanvay.
- **Seeds:** five distinct deterministic seeds `101, 202, 303, 404, 505`.
- **Paired runs:** 5 scenarios x 5 seeds x 4 policies = 100 independent runs. Every
  scenario/seed/policy uses a fresh world with the same scenario initial reservoir volume,
  initial soil moisture, farm configuration, actuator limits, seed and duration.
- **Exogenous inputs:** the seeded S-13 weather model supplies temperature, humidity, rain,
  heatwave and forecast probability. Faults come from the scenario YAML.
- **Duration and timebase:** each scenario uses its own existing YAML duration:
  `normal_week` 604800 s (7 days), `drought` 259200 s (3 days), and `heatwave`,
  `rain_forecast`, `sensor_failure` 172800 s (2 days). Policy decisions occur every 1800 s and
  physics micro-steps are 10 s. CLI flags can override duration and speed for quick checks;
  the stored config records the override.
- **Isolation:** no production MQTT, broker, hardware transport, production database or
  telemetry history is used. Results are JSON files under `bench_runs/`.
- **Information boundary:** policies receive only current observed moisture quality/value,
  history up to the decision time, current reservoir observation, configured thresholds and
  current rain probability. Truth is used only by the evaluator after the run.
- **Safety parity:** every ON request is evaluated by the real S-14 gateway
  (`backend.app.engine.safety.evaluate`) with the irrigation pack configuration. Blocks,
  clamps and rejected/no-ack actuator outcomes are recorded per run and farm.
- **Initial watering history:** all policies start 24 h after a documented prior watering so
  S-10 wait time and S-14 soak evidence are defined at t = 0.
- **Drought:** Samanvay passes `critical_only=True` to the real S-11 allocator when observed
  reservoir level is at/below the pack drought activation percentage (30%). Other policies
  use the same reserve floor and safety constraints without the drought restriction.

## Policy definitions

- **Fixed Timer:** 60 s dose every 7200 s per farm, independent of moisture and urgency.
- **Equal Split:** equal split of usable budget among eligible farms with valid moisture
  below target, bounded by demand and actuator limit; leftover distributed alphabetically
  round-robin.
- **Threshold Only:** farms below target served in ascending farm-id FCFS order while budget
  remains; no urgency ranking or forecast.
- **Samanvay:** real S-10 `evaluate_urgency` + real S-11 `allocate`, using S-17 exponential
  forecasts for TTC when valid, observed telemetry quality pipeline and S-14 safety.

## Metric definitions

- **Water used (L):** authoritative delivered farm litres summed once; requested, dispatched
  and delivered totals kept separately per farm and total; reservoir pumped total kept only
  as a cross-check.
- **Crop-stress hours (farm-hours):** time-weighted ground-truth moisture integration below
  critical or wilt; time below both thresholds is counted once; critical-only and wilt-only
  hours are also reported.
- **Jain fairness:** demand-normalized service ratios `x_i = min(1, delivered_l / demand_l)`
  over farms with positive eligible demand; `J = (sum x_i)^2 / (n * sum x_i^2)`. Undefined
  all-zero ratios stay undefined. High fairness does not imply low stress or efficiency.
- **Response time to critical (s):** interpolated ground-truth crossing from >= critical to
  < critical, measured until the first confirmed actuator `started` acknowledgement. Unanswered
  episodes stay `NO_RESPONSE`; responder coverage is reported alongside response statistics.
- **Prediction error (pp MAE):** S-17 exponential predictions at 30 and 60 minutes matched
  to later truth samples; matched and unmatched counts stored; baselines N/A by design.

## Aggregation and reporting

Each scenario/policy cell preserves all seed runs and reports mean, population standard
deviation, min, max, n. Overall policy rows aggregate all completed runs for that policy
without hiding scenario-specific results. Prediction MAE pools absolute error over matched
samples and also reports seed spread. Response statistics include episode totals, responder
coverage and no-response count. Failed runs are excluded from metric denominators and keep
failures explicit.

## Seed strategy and reproducibility

The deterministic experiment ID is the first 12 hex characters of SHA-256 over the canonical
JSON config (scenario list, policy list, seed list, duration override, speed, config version, pack).
Repeating the command with the same config reuses the completed experiment unless `--rerun`
is supplied. A rerun produces identical metrics for the same scenario/seed/policy because
all random streams, timestep and decision cadence are deterministic. Chart and report
generation read stored JSON and never mutate experiment data.

## JSON and PNG generation

```mermaid
flowchart LR
    A[Run metrics and provenance] --> B[bench_runs/ID/experiment.json]
    B --> C[aggregate_runs by scenario/policy and overall]
    C --> D[01 water used bar chart + JSON]
    C --> E[02 crop stress bar chart + JSON]
    C --> F[03 Jain fairness bar chart + JSON]
    C --> G[04 response time bar chart + JSON]
    C --> H[05 prediction error by horizon + JSON]
    C --> I[06 scenario-by-policy summary + JSON]
    B --> J[Markdown report + benchmark_results.json]
```

## Known limitations

- S-20 reservoir forecast is unavailable in the benchmark because no validated volume
  mapping and refill provider are configured for the offline world.
- Forecast accuracy uses the real S-17 exponential fit on in-memory observed histories;
  persisted model artifacts/retraining are covered by S-17/S-18 suites, not created per run.
- Prediction error exists only for Samanvay; baseline forecast error is N/A, not zero.
- Weather is the seeded simulator weather, not live Open-Meteo (S-19); offline simulation is
  required for identical paired exogenous inputs and reproducibility.
- The two-day scenarios do not include a long-term seasonal analysis or field calibration.
- Results describe simulated scenarios and must not be read as field performance guarantees.
