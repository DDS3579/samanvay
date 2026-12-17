# S-16 Real-versus-Simulated Validation Summary

The generated validation report is `docs/evidence/real-vs-simulated-validation.md`
and its machine-readable summary is `docs/evidence/s16_validation_summary.json`.

## Result

**Status: BLOCKED**

No H-11 real drying-curve observations were found in `docs/evidence/` or
`docs/hardware/`. No real dataset was fabricated. The simulator is not claimed
to be validated against physical field measurements.

## Pipeline implemented

`sim/validation.py` loads real CSV files only when they exist and requires
explicit `REAL`, `MEASURED` or `HARDWARE` provenance. It filters drying periods
where:

- `quality_state` is `valid`;
- `irrigation_state` is `off`;
- `rainfall_mm_per_hour` is zero;
- synthetic rows have no active `simulated_faults`;
- moisture is above `m_min`;
- readings are continuous within `max_gap_s`;
- duration and point count meet the configured minimums.

The comparison uses the existing S-13 soil model:
`dm/dt = -k * f(T) * (m - m_min)`. For each period, `k_eff` is fitted through the
origin from the log moisture ratio against cumulative temperature-factor time.
The pipeline compares median and mean `k`, mean drying rate, starting moisture
range and normalized curve shape.

When enough independent real periods exist, the pipeline suggests a `k` and
noise value but never edits scenario files automatically. A suggestion is
reported only when at least three valid periods across two farms exist and the
real-period fit improves. Because real evidence is absent, no suggestion was
made.

## Parameters

Original scenario parameters are read from the synthetic metadata sidecars and
recorded in the report. No parameter was adjusted in this milestone. Scenario
files such as `sim/scenarios/normal_week.yaml` remain unchanged.

## Before-and-after results

Not applicable. Validation is blocked before parameter tuning can run.
`adjusted_parameters` is `null`, and the report states this explicitly.

## Generated charts

- `docs/evidence/s16_synthetic_drying_multiseed.png` — synthetic drying curves
  for `farm_a`, `normal_week`, seeds 101 and 202.
- `docs/evidence/s16_dataset_generation_summary.png` — valid and excluded record
  counts for all generated datasets.
- `s16_real_vs_simulated_drying.png` is generated only when real H-11 CSV files
  are present. The pipeline and fixture test support it, but the file is not
  created now because no real data exists.

## Reproduction

```bash
python -m sim.dataset validate --synthetic-dir sim/data \
  --real-dir docs/evidence --real-dir docs/hardware \
  --output docs/evidence/real-vs-simulated-validation.md \
  --json-output docs/evidence/s16_validation_summary.json
python -m sim.dataset plot --synthetic-dir sim/data --output-dir docs/evidence
```

To supply real evidence later, place a CSV under `docs/evidence/` or
`docs/hardware/` with a name containing `real`, `h11` or `drying`, and include
at least: `timestamp`, `farm_id`, `soil_moisture_pct`, `quality_state`,
`irrigation_state`, `rainfall_mm_per_hour`, `air_temperature_c`, `calibrated`
and `provenance=REAL`.

## Limitations

- H-11 evidence is missing, so validation is blocked and no tuning occurred.
- Real calibration parameters are not present in the repository.
- Synthetic data uses scenario sensor references as synthetic calibration.
- No physical validation is claimed.
