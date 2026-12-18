# S-21 Benchmark Policies

## Shared interface

All four policies implement the same pure function:

```python
decide(policy_name: str, ctx: DecisionContext, config: PolicyConfig) -> list[WaterCommand]
```

`WaterCommand` carries `node_id`, bounded `duration_s` (1..60 s from the pack actuator),
a reason, requested litres and optional priority/allocated metadata. Every command is
still subject to the shared S-14 safety gateway and the simulator actuator lifecycle, so a
policy cannot bypass safety, pump flow, runtime concurrency, reservoir reserve floor or
the 60 s actuator limit.

## Policy adapter architecture

```mermaid
flowchart TD
    A[DecisionContext: current observations only] --> B{Benchmark policy name}
    B -->|fixed_timer| C[FixedTimer adapter: schedule from elapsed time]
    B -->|equal_split| D[EqualSplit adapter: valid demand, budget split, alphabetical remainder]
    B -->|threshold_only| E[ThresholdOnly adapter: sorted farm_id FCFS while budget remains]
    B -->|samanvay| F[S-10 evaluate_urgency per farm]
    F --> G[S-11 allocate priority-greedy]
    G --> H[Drought critical_only when observed level <= activation pct]
    C --> I[WaterCommand list]
    D --> I
    E --> I
    H --> I
    I --> J[S-14 safety evaluate per ON request]
    J --> K[Simulated actuator handle_command and telemetry life cycle]
```

## Policy A — Fixed Timer

- Default schedule: every farm receives a 60 s dose every 7200 s, with optional
  per-farm offsets configured in `PolicyConfig.fixed_timer_offsets_s`.
- Independent of soil moisture, urgency and forecast.
- Commands still pass through S-14; requested and delivered litres are recorded separately.
  A safety or actuator block remains visible in `safety_outcomes`.

## Policy B — Equal Split

- Eligible farms must be connected, calibrated, have valid moisture quality and moisture
  below target (`consumer_need > 0`).
- Usable budget = min(observed volume, observed volume − reserve floor), where reserve floor
  is the pack reserve ratio applied to the scenario tank.
- Each eligible farm receives `budget / n_eligible`, bounded by its remaining demand and
  actuator maximum delivery (`flow_lps * 60 s`).
- Leftover water (including water returned by capped farms) is distributed in deterministic
  alphabetical `farm_id` round-robin order while capacity and budget remain.
- Commands are integer-second bounded; no water is allocated to farms without valid demand.

## Policy C — Threshold Only

- Eligible farms are farms with valid calibrated moisture below the target threshold
  (or `PolicyConfig.threshold_pct` if supplied).
- Farms are processed in deterministic first-come order: ascending `farm_id`.
- Each farm receives up to its remaining demand, actuator maximum delivery and budget left;
  later farms receive nothing when budget is exhausted.
- No urgency score, ranking or forecast is used.

## Policy D — Samanvay

This is the real integrated pipeline, not a simplified benchmark stand-in:

1. Observations come from the simulator's noisy raw telemetry, mapped through the farm
   sensor calibration and quality checks. Faults produce missing/invalid observations.
2. When the S-17 exponential fit is valid on observed history, its model and time-to-critical
   estimate are passed to S-10 as `ForecastTtcInput`. When no fit is valid yet, S-10 uses its
   real linear 30-minute fallback over observed history; if there are too few samples, the
   urgency result stays unavailable (no fabricated score).
3. `evaluate_urgency` (S-10) computes urgency from gap, time-to-critical, sensitivity and
   wait components with rain discount when a trustworthy scenario probability is present.
4. `allocate` (S-11) receives urgency scores, calibrated valid moisture, current reservoir
   volume and the allocation pack with capacity and reserve floor aligned to the scenario
   reservoir. Available budget still honours the reserve floor.
5. When the observed reservoir level is at/below the pack drought activation percentage,
   the allocator is called with `critical_only=True`, restricting grants to valid calibrated
   farms strictly below their critical threshold (S-15 drought restriction pattern).
6. The resulting allocation plan becomes commands whose runtime is capped by the 60 s
   actuator limit; every ON command passes through S-14.
7. S-17 predictions at 1800 s and 3600 s horizons are stored for prediction-error scoring;
   unmatched predictions are counted, never treated as zero error.

## Initial condition note

The benchmark starts with a documented prior watering at `start_epoch − 24 h`
(`benchmark-initial-condition`) so S-10 has a defined wait-time component and S-14 soak
evidence at t = 0. This is identical for all policies. The soil, reservoir and weather states
still come from the scenario's initial configuration.

## Constraint parity summary

| Constraint | Fixed Timer | Equal Split | Threshold Only | Samanvay |
| --- | --- | --- | --- | --- |
| Same scenario/seed initial state and weather | Yes | Yes | Yes | Yes |
| 60 s actuator runtime cap | Yes | Yes | Yes | Yes |
| Shared reservoir reserve floor | Safety/allocator | Budget split | Budget loop | S-11 allocator |
| Max concurrent pumps | S-14 | S-14 | S-14 | S-14 |
| Shared S-14 safety gateway for every ON | Yes | Yes | Yes | Yes |
| Urgency ranking / forecast | No | No | No | Yes (real S-10/S-11/S-17) |
