# Synthetic Data Pipeline (S-16)

S-16 extends the existing S-13 simulator. It does not implement a second
simulator, calibration pipeline or telemetry database. The generator drives
`SimulationRuntime` with its virtual clock, weather, soil, sensor, reservoir,
fault and MQTT-contract command models.

## Flow

```mermaid
flowchart LR
    A[Simulator S-13 runtime] --> B[Scenario and seed configuration]
    B --> C[Data collection at scheduled virtual samples]
    C --> D[Quality classification using S-08 rules]
    D --> E[Synthetic dataset export CSV and metadata JSON]
    E --> F[Validation and drying-period filtering]
    F --> G[Comparison charts in docs/evidence]
```

## Generation workflow

1. Load an existing scenario from `sim/scenarios/*.yaml`.
2. Extend the run to the requested number of simulated days without editing the
   scenario file.
3. Select configured active farms. `--farms all` means the scenario's configured
   farms (`farm_a`, `farm_b`). Reserved farms are not activated by default.
4. Use a separate seed for each run. The same seed and configuration produce the
   same CSV bytes.
5. Drive irrigation with contract v1.0 timed ON commands through the S-13
   runtime. The generator never calls a pump directly.
6. Collect farm telemetry at a fixed virtual sample interval. Use the S-08
   `assess_measurement` function with the scenario's two-point sensor references
   as synthetic calibration.
7. Export CSV plus a `.metadata.json` sidecar. Write only files named
   `synthetic_*` under the selected output directory.

The default command is:

```bash
python -m sim.dataset generate --days 60 --farms all
```

Useful options:

- `--scenarios normal_week,drought,heatwave,rain_forecast,sensor_failure`
- `--seeds 101,202,303`
- `--farms farm_a` or `--farms all`
- `--output sim/data`
- `--sample-interval-s 1800`
- `--step-s 1800`
- `--irrigation-pattern mixed|none|daily|alternating|threshold`
- `--no-overwrite`

## Scenario coverage

The default run uses all five existing scenarios:

| Scenario | Weather / stress | Mixed irrigation pattern |
|---|---|---|
| `normal_week` | Normal daily cycle and one rain event | `daily` |
| `drought` | Hot, dry, low reservoir | `none` |
| `heatwave` | Two-day heatwave | `threshold` |
| `rain_forecast` | Forecast then actual rainfall | `alternating` |
| `sensor_failure` | Stuck, spike, drop, flap, drift and pump faults | `daily` |

Initial moisture, weather bounds and farm soil parameters come from the
scenario definitions. Seeds vary weather day-to-day variation, sensor noise and
irrigation offsets.

## Dataset schema

Columns are ordered and documented in each metadata sidecar.

| Column | Unit / meaning |
|---|---|
| `timestamp` | ISO-8601 UTC simulated timestamp |
| `farm_id` | Farm node identifier |
| `simulation_run_id` | Deterministic run identifier |
| `seed` | Integer seed |
| `scenario` | Scenario identifier |
| `simulated_elapsed_time_s` | Simulated elapsed seconds |
| `soil_moisture_pct` | Calibrated sensor estimate, percent |
| `raw_sensor_value` | Raw ADC count, 0..4095 |
| `quality_state` | S-08 quality classification |
| `air_temperature_c` | Simulated air temperature, Celsius |
| `humidity_pct` | Simulated humidity, percent |
| `soil_temperature_c` | Simulated soil temperature, Celsius |
| `rainfall_mm_per_hour` | Simulated weather rainfall |
| `irrigation_state` | Pump state at sample time (`on`/`off`) |
| `irrigation_volume_l` | Simulated litres in the sample interval |
| `provenance` | Always `SYNTHETIC` |
| `soil_moisture_truth_pct` | Simulator ground truth, never labelled observed |
| `reservoir_level_pct` | Simulated tank level percent |
| `reservoir_volume_l` | Simulated tank volume litres |
| `simulated_faults` | Semicolon-separated active fault types |

## Provenance rules

- Synthetic rows always have `provenance=SYNTHETIC`.
- Raw ADC and calibrated moisture are separate columns.
- Missing and invalid values stay empty. They are never converted to zero.
- Invalid rows and fault-marked rows are counted as excluded from training in
  metadata. They are not treated as valid drying observations.
- Real and synthetic rows must not be mixed in one dataset. The validation loader
  rejects mixed provenance.

## Isolation

The generator uses an in-memory transport. It does not open MQTT, never writes
to `data/samanvay.db` and never changes the default exhibition scenario files.
Output files must start with `synthetic_`.

## Reproduction

```bash
python -m sim.dataset generate --days 60 --farms all \
  --scenarios all --seeds 101,202 --output sim/data
python -m sim.dataset validate --synthetic-dir sim/data \
  --real-dir docs/evidence --real-dir docs/hardware
python -m sim.dataset plot --synthetic-dir sim/data --output-dir docs/evidence
```

## Forecasting integration point

S-17 must write `sim/data/training_manifest.json` with `trained_at`,
`forecaster_implemented` and `training_sources[{path, provenance, records}]`.
The dashboard reads `GET /api/forecast/provenance`. The indicator is driven by
the training manifest, not by the presence of a real file on disk.
