# S-16 Real-versus-Simulated Drying-Curve Validation

**Status: BLOCKED**

Generated at: `2026-12-16T14:03:34.924887Z`

## Summary

Validation is **BLOCKED**. No H-11 real drying-curve CSV files found. Expected files named real_*.csv, h11_*.csv or *drying*.csv with explicit REAL provenance.

No H-11 real observations were fabricated, inferred or labelled as real.
The simulator is **not** claimed to be validated against physical measurements.

## Real inputs

- Search directories: `['docs\\evidence', 'docs\\hardware']`
- Files found: `[]`
- Missing inputs: No H-11 real drying-curve CSV files found. Expected files named real_*.csv, h11_*.csv or *drying*.csv with explicit REAL provenance.

## Methodology

- Model: S-13 SoilModel: dm/dt = -k * f(T) * (m - m_min)
- k estimation: least-squares fit through the origin of the existing model log-ratio against cumulative temperature factor
- Filters: `{'quality_state': 'valid', 'irrigation_state': 'off', 'rainfall_mm_per_hour': '0', 'simulated_faults': 'none for synthetic rows', 'max_gap_s': 7200.0, 'min_duration_s': 7200.0, 'min_points': 4, 'm_min': 15.0}`
- Validation seeds: `[9101, 9202]`
- Validation scenarios: `['normal_week', 'heatwave']`

## Dataset schema and provenance rules

Columns: `timestamp`, `farm_id`, `simulation_run_id`, `seed`, `scenario`, `simulated_elapsed_time_s`, `soil_moisture_pct`, `raw_sensor_value`, `quality_state`, `air_temperature_c`, `humidity_pct`, `soil_temperature_c`, `rainfall_mm_per_hour`, `irrigation_state`, `irrigation_volume_l`, `provenance`, `soil_moisture_truth_pct`, `reservoir_level_pct`, `reservoir_volume_l`, `simulated_faults`

- Every synthetic record has provenance=SYNTHETIC.
- Real records must use REAL, MEASURED or HARDWARE provenance.
- Mixed real and synthetic rows in one dataset are rejected.
- soil_moisture_pct is calibrated; raw_sensor_value is raw ADC; soil_moisture_truth_pct is simulator ground truth.
- Invalid or missing quality_state values are never converted to zero.

## Generation workflow and seed strategy

- Simulator: existing S-13 SimulationRuntime
- Training seeds: 101,202 (default generate command)
- Validation seeds: `[9101, 9202]`
- Validation scenarios: `['normal_week', 'heatwave']`
- Scenario coverage: normal_week, drought, heatwave, rain_forecast, sensor_failure; mixed irrigation patterns daily, none, threshold, alternating; each run uses a separate seed and scenario initial moisture.
- Collection uses the S-13 virtual clock; 60 simulated days are extended from the existing scenario definitions without editing the scenario files.
- Irrigation commands are contract v1.0 timed ON commands sent through the S-13 runtime; reservoir and weather models are the existing models.

## Original simulator parameters

```json
{
  "farm_a": {
    "k_per_hour": 0.11,
    "m_min": 15.0,
    "noise_sigma_pct": 0.8
  },
  "farm_b": {
    "k_per_hour": 0.1,
    "m_min": 15.0,
    "noise_sigma_pct": 0.8
  }
}
```

## Adjusted parameters

null

No scenario file was modified automatically. A parameter suggestion is reported only when enough independent real periods exist and the fit improves.

## Characteristic drying rate

The existing model equation is `dm/dt = -k * f(T) * (m - m_min)`. For each valid period, `k_eff` is estimated from the log moisture ratio against cumulative temperature-factor time. The simple mean rate is also reported in percentage points per hour.

## Comparison results

Not available: validation is BLOCKED.

## Parameter assessment

- Status: `NOT_RUN`
- Reason: Validation is blocked until H-11 real drying curves exist.
- Suggested parameters: `None`
- Adjusted parameters: `None`
- Before RMSE (%): `None`
- After RMSE (%): `None`

## Limitations

- H-11 real drying-curve evidence is not present in the repository.
- No real observations were fabricated or inferred.
- The simulator has not been validated against physical measurements in this run.
- The synthetic calibration uses scenario sensor references, not measured H-11 calibration records.

## Reproduction

```bash
python -m sim.dataset generate --days 60 --farms all
# generate
python -m sim.dataset validate --synthetic-dir sim/data --real-dir docs/evidence --real-dir docs/hardware
# validate
python -m sim.dataset plot --synthetic-dir sim/data --output-dir docs/evidence
# plot
```
