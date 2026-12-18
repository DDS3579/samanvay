# S-20 Reservoir Flow Estimation and Volume Calibration

## Measurement source

The estimator reads existing `readings` rows for the reservoir node and metric
`dist_cm`. S-08 calibration converts distance to calibrated level percentage
using the active two-point distance revision
(`empty_distance_cm`, `full_distance_cm`). S-20 does not recalibrate and does
not derive litres from percentage alone.

## Net flow vs pump attribution

Measured calibrated-level change already includes water removed by pumps.
Therefore:

- `net_depletion_rate_pp_per_hour` comes only from observed calibrated levels.
- Pump records are used for attribution, gap interpretation and cross-checks.
- Pump volume is **never added** to measured depletion; the payload marks
  `pump.double_counting_prevented=true` and
  `pump.counted_in_depletion_rate=false`.

```mermaid
flowchart LR
  T[Calibrated level observations] --> M[Measured net trend]
  P[CommandRecord pump on] --> Q{lifecycle DONE with started_at and completed_at?}
  Q -- No --> I[Ignored as incomplete]
  Q -- Yes --> D{Duration positive and within requested + 10 s?}
  D -- No --> I
  D -- Yes --> F[Pack consumer flow_lps available?]
  F -- No --> X[Unknown flow: no litre total]
  F -- Yes --> A[Attributed pump volume = flow_lps x overlap seconds]
  A --> C{Validated level-volume mapping?}
  M --> C
  C -- Yes --> XC[Cross-check measured drop vs pump volume]
  C -- No --> NA[Cross-check unavailable]
```

## Completed command rules

Only `actuator="pump"`, `command="on"` rows in the active farm set are
considered. A command counts only when `lifecycle_status="DONE"`, both
`started_at` and `completed_at` exist, duration is positive, overlap with the
60-minute window is positive, and duration does not exceed requested
`duration_s + 10 s` (`COMPLETION_GRACE_S`). Requested, queued, rejected,
dispatched-only or untrustworthy-duration commands are counted in
`incomplete_commands_ignored` and never contribute litres.

Flow rate comes from the active pack allocation policy
(`consumers[].flow_lps`). If any completed command lacks valid flow, the total
litre amount is `null` with `gross_consumption_complete=false` and an explicit
reason (`UNKNOWN_FLOW_CALIBRATION` or policy/calibration errors).

Cross-check interpretation when mapping exists:

`disagreement_l = observed_volume_drop_l - expected_pump_consumption_l`

Positive means measured fall exceeds pump withdrawal (unattributed outflow or
measurement effect); negative means pump withdrawal exceeds measured fall
(inflow/refill or flow-calibration overestimate). A tolerance of 0.5 L is used
for `consistent_within_tolerance`. During refill, lower measured drop than pump
withdrawal is expected.

## Level-to-volume calibration

Optional configuration lives in the active pack:

```yaml
resource:
  volume_mapping:
    reservoir_id: reservoir
    version: geometry-v1
    geometry: tabular  # or piecewise_linear / constant_cross_section
    source: measured-survey-2026-01
    points:
      - {level_pct: 0, volume_l: 0}
      - {level_pct: 50, volume_l: 250}
      - {level_pct: 100, volume_l: 500}
```

Requirements enforced by the loader:

- Reservoir ID must match the configured reservoir.
- Version, reservoir ID and at least two strictly increasing points are
  required.
- Levels must be within 0..100 and volumes non-negative and non-decreasing.
- Unsupported `geometry` values are rejected.
- Interpolation is piecewise linear; levels outside the point range are
  rejected (`EXTRAPOLATION_REJECTED`). No rectangular-tank assumption is made.
- The mapping version and pack version are returned with every payload.
- The active `irrigation` pack has no mapping. S-20 therefore returns
  `volume_basis="percentage"`, `litres_per_hour=null`, and a mapping reason.

## Replenishment

Observed refill is already included in the measured net trend (the slope
becomes less negative or positive). A future refill is used only from an
explicit `refill_provider` returning a future timestamp, source and evidence.
With no provider the expected refill remains `UNKNOWN`. Rainfall probability is
never converted to refill without a validated catchment model.

## Double-counting test evidence

`test_pump_attribution_completed_only_and_no_double_count` adds a 60-second
completed 0.06 L/s pump command to a 4 pp/h decline and confirms pump volume is
3.6 L, incomplete commands are ignored, measured rate stays 4 pp/h and no litre
rate appears without mapping.
