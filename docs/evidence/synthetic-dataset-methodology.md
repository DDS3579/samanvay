# Synthetic Dataset Methodology (S-16)

## Generated datasets

Command used:

```bash
python -m sim.dataset generate --days 60 --farms all --scenarios all \
  --seeds 101,202 --output sim/data --sample-interval-s 1800 \
  --step-s 1800 --speed 60 --irrigation-pattern mixed
```

Generated files are in `sim/data/`:

| File | Scenario | Seed | Records |
|---|---|---|---|
| `synthetic_drought_seed101_60d.csv` | drought | 101 | 5760 |
| `synthetic_drought_seed202_60d.csv` | drought | 202 | 5760 |
| `synthetic_heatwave_seed101_60d.csv` | heatwave | 101 | 5760 |
| `synthetic_heatwave_seed202_60d.csv` | heatwave | 202 | 5760 |
| `synthetic_normal_week_seed101_60d.csv` | normal_week | 101 | 5760 |
| `synthetic_normal_week_seed202_60d.csv` | normal_week | 202 | 5760 |
| `synthetic_rain_forecast_seed101_60d.csv` | rain_forecast | 101 | 5760 |
| `synthetic_rain_forecast_seed202_60d.csv` | rain_forecast | 202 | 5760 |
| `synthetic_sensor_failure_seed101_60d.csv` | sensor_failure | 101 | 5757 |
| `synthetic_sensor_failure_seed202_60d.csv` | sensor_failure | 202 | 5757 |

Total: 57,594 records for configured farms `farm_a` and `farm_b`, each covering
60 simulated days at 30-minute sample intervals. The `sensor_failure` runs have
43 fault-marked rows each that are excluded from training metadata. Missing
telemetry from dropped-node windows appears as gaps, not zero values.

Every dataset has a `synthetic_*.metadata.json` sidecar. The run manifest is
`synthetic_manifest.json`.

## Simulation model and parameters

All generated data comes from the existing S-13 simulator:

- Soil drying: `dm/dt = -k * f(T) * (m - m_min) + irrigation_gain + rain_gain`
- Temperature factor: `f(T) = max(0.1, 1 + 0.04 * (T - 25))`
- Sensor: two-point linear ADC response with seeded Gaussian noise and optional
  drift, exactly as configured in each scenario.
- Reservoir: existing mass-balance tank model.
- Weather: existing deterministic daily cycle, rain events, heatwaves and
  forecasts.
- Faults: existing scenario fault timeline.

Original scenario parameters include `k = 0.08` (farm_a) and `0.07` (farm_b) in
`normal_week`, with `m_min = 15.0`, sensor noise `sigma = 0.8` and `0.7` percent.
No scenario parameter was changed by S-16. See each metadata sidecar for the
active per-scenario values.

## Seed strategy

- Generation uses distinct seeds `101` and `202` for training data.
- Validation uses separate seeds `9101` and `9202` by default so tuning is not
  evaluated only on the generation runs.
- All randomness uses the existing `sim.engine.random` stable seed derivation.
- The same seed and configuration reproduce identical dataset CSV bytes.

## Scenario and irrigation coverage

`normal_week`, `drought`, `heatwave`, `rain_forecast` and `sensor_failure` are
used without editing their definitions. Their different initial moistures,
weather events and faults provide varied conditions. The mixed irrigation
mapping uses `daily`, `none`, `threshold` and `alternating` patterns. Irrigation
is sent as contract v1.0 timed ON commands through the S-13 runtime; pumps,
reservoir flow and soil gain use the existing simulator models.

## Provenance and data quality

- Every record has `provenance=SYNTHETIC`.
- `soil_moisture_pct` is the S-08 calibrated estimate from the scenario sensor
  references. This is synthetic calibration, not H-11 measured calibration.
- `raw_sensor_value` is the raw ADC count. It is never merged with calibrated
  moisture.
- `soil_moisture_truth_pct` is simulator ground truth. It is labelled separately.
- `quality_state` uses the S-08 vocabulary: `valid`, `uncalibrated`, `stale`,
  `missing`, `out_of_range`, `sensor_error`.
- Missing/invalid values stay empty and are never converted to zero.
- Fault-marked rows are preserved with `simulated_faults` and excluded from
  training counts.
- Metadata lists excluded/invalid observations, units, model parameters, record
  counts, simulator version and generation timestamp.

## Isolation confirmation

The generator uses an in-memory transport. It does not open MQTT, does not write
`data/samanvay.db`, does not modify historical readings and rejects reserved
farms by default. The default exhibition scenarios remain `farm_a`, `farm_b` and
`reservoir`.

## Limitations

- H-11 real drying curves are absent, so real-versus-simulated validation is
  blocked.
- Coarse 1800-second generation steps may miss short fault windows. Captured
  faults are marked and excluded from training counts; dropped-node windows
  appear as missing rows.
- The synthetic data describes the simulator's assumptions, not measured field
  behaviour.

## Reproduction

```bash
python -m sim.dataset generate --days 60 --farms all --scenarios all \
  --seeds 101,202 --output sim/data
python -m sim.dataset validate --synthetic-dir sim/data \
  --real-dir docs/evidence --real-dir docs/hardware
python -m sim.dataset plot --synthetic-dir sim/data --output-dir docs/evidence
```
