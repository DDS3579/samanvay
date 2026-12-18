# S-21 Benchmark Harness Architecture

## Scope

The S-21 benchmark harness compares four irrigation allocation policies under paired,
isolated simulation runs. It reuses the existing S-13 simulator engine models
(`Scenario`, `WeatherModel`, `FarmSimulator`, `ReservoirSimulator`), the real S-10
urgency engine, the real S-11 deterministic allocator, the S-14 safety gateway and the
S-17 exponential forecaster. It does not create a second simulator, safety engine,
allocator or forecast metric implementation.

## Components

| Module | Responsibility |
| --- | --- |
| `sim/bench/policies.py` | Pure policy adapters. `DecisionContext` contains only information available at decision time. Four deciders: `decide_fixed_timer`, `decide_equal_split`, `decide_threshold_only`, `decide_samanvay`. |
| `sim/bench/harness.py` | `BenchmarkWorld` builds a fresh world per scenario/seed/policy run, advances deterministic physics in 10 s steps, dispatches every ON request through `backend.app.engine.safety.evaluate`, records ground truth, fault observations, confirmed pump starts, safety outcomes and metrics. |
| `sim/bench/metrics.py` | Pure metric functions: time-weighted crop stress, demand-normalized Jain fairness, response-time episodes, S-17 MAE with matched/unmatched counts, aggregation with population standard deviation and explicit `n`. |
| `sim/bench/storage.py` | Argument validation, deterministic experiment ID (`sha256` of canonical config), atomic JSON writes under `bench_runs/<id>/experiment.json` and `runs.jsonl`, experiment summaries. |
| `sim/bench/runner.py` | Paired orchestration (`scenario -> seed -> policy`), resume/reuse semantics, background thread start with duplicate-run guard, partial/failed status. |
| `sim/bench/charts.py` | Six Matplotlib Agg charts plus per-chart JSON source data under `docs/evidence/benchmarks/`. |
| `sim/bench/report.py` | Deterministic Markdown report to `sim/reports/benchmark_report.md` and `docs/evidence/benchmarks/benchmark-results.md`, plus `benchmark_results.json`. |
| `sim/bench/__main__.py` | CLI: `run`, `charts`, `report`, `list`. |
| `backend/app/api/routes_bench.py` | `POST /api/bench/run` and `GET /api/bench/results`. |

## Benchmark execution lifecycle

```mermaid
flowchart TD
    A[CLI run or POST /api/bench/run] --> B[Validate scenarios, policies, seeds, duration, speed]
    B --> C[Build canonical config and deterministic experiment ID]
    C --> D{Stored completed experiment and not rerun?}
    D -- yes --> E[Reuse stored experiment JSON]
    D -- no --> F[Create/resume experiment record: status running]
    F --> G[For each scenario, seed, policy]
    G --> H[Fresh BenchmarkWorld with same seed and scenario]
    H --> I[Decide using only current observations]
    I --> J[S-14 safety evaluate for every ON request]
    J --> K[Virtual actuator ack and physics advance]
    K --> L{More decisions in run?}
    L -- yes --> I
    L -- no --> M[Score truth metrics and store run]
    M --> N[Recompute aggregates with honest denominators]
    N --> O[Save atomic experiment.json and runs.jsonl]
    O --> P{More runs?}
    P -- yes --> G
    P -- no --> Q[Final status: completed, partial or failed]
    Q --> R[Generate charts and Markdown report]
```

## Paired scenario/seed execution

```mermaid
sequenceDiagram
    participant R as Runner
    participant W1 as World fixed_timer
    participant W2 as World equal_split
    participant W3 as World threshold_only
    participant W4 as World samanvay
    participant S as Shared S-14 gateway
    R->>W1: New world(scenario, seed, same initial state)
    W1->>S: ON requests
    W1-->>R: run record (seed metrics)
    R->>W2: New isolated world(scenario, seed)
    W2->>S: ON requests
    W2-->>R: run record
    R->>W3: New isolated world(scenario, seed)
    W3->>S: ON requests
    W3-->>R: run record
    R->>W4: New isolated world(scenario, seed)
    W4->>S: ON requests
    W4-->>R: run record
    Note over W1,W4: No reservoir, soil, command or sensor state is shared between worlds.
```

Each policy run constructs its own `WeatherModel(config, seed)`, `ReservoirSimulator`,
`FarmSimulator` instances, fault timeline, history buffers, safety context and metrics
accumulators. A scenario/seed pair supplies the same seed to the weather, soil and sensor
random streams for every policy. There is no future information in `DecisionContext`:
only current observed values, history up to now, configured thresholds and current
reservoir reading are passed. Truth is used only after the run for scoring.

## Isolation and safety

- No production MQTT, broker, hardware command transport or production telemetry table is
  touched. Benchmark results are JSON files under `bench_runs/`.
- Every policy command calls `backend.app.engine.safety.evaluate(request, context, config)`
  with the loaded irrigation pack config and a context containing the farm nodes, reservoir
  node/level, target farm moisture, watering history, concurrency, kill switch and
  freshness. Outcomes are counted as allowed/clamped/blocked; actuator rejections and
  missing acks are counted separately.
- Simulated sensor faults and outages alter controller observations and safety measurements,
  not hidden ground truth. Ground truth remains authoritative for stress and crossing time.
- A failed run stays `status: failed`; an experiment with any failed run is `partial` and is
  never reported as completed.

## JSON and PNG report generation

```mermaid
flowchart LR
    A[bench_runs/ID/experiment.json] --> B[load_experiment]
    B --> C[aggregate_runs]
    C --> D[charts.py: six Matplotlib figures]
    D --> E[docs/evidence/benchmarks/*.png]
    D --> F[docs/evidence/benchmarks/*.json source data]
    B --> G[report.py: render_report]
    G --> H[sim/reports/benchmark_report.md]
    G --> I[docs/evidence/benchmarks/benchmark-results.md]
    B --> J[docs/evidence/benchmarks/benchmark_results.json]
```

Regeneration does not rerun simulations:

```bash
python -m sim.bench charts --experiment <experiment-id>
python -m sim.bench report --experiment <experiment-id>
```

## Benchmark API-to-dashboard data flow

```mermaid
flowchart LR
    A[Dashboard Benchmark page] -->|POST /api/bench/run| B[routes_bench.py]
    B --> C[start_experiment_background]
    C --> D[runner.run_experiment daemon thread]
    D --> E[(bench_runs/ID/experiment.json)]
    A -->|GET /api/bench/results?filters| B
    B --> E
    E --> F[filter runs + aggregate_runs]
    F --> A
    A --> G[Controls, policy cards, scenario inspector, aggregate table, details]
```

`POST /api/bench/run` returns immediately with the experiment ID and status. Duplicate
requests for an active experiment return the existing record instead of starting a second
thread. `GET /api/bench/results` returns run-level and filtered aggregate metrics plus
provenance and honest partial/failed/unavailable status. The API is read/write JSON only
and uses no database migrations (no `bench_runs` database model existed).

## CLI

```bash
python -m sim.bench run --all-scenarios --seeds 5
python -m sim.bench run --scenarios normal_week,drought --policies fixed_timer,samanvay --seeds 101,202
python -m sim.bench run --all-scenarios --seeds 5 --duration 172800 --output bench_runs --rerun
python -m sim.bench charts --experiment <experiment-id>
python -m sim.bench report --experiment <experiment-id>
python -m sim.bench list
```

`--seeds 5` means five deterministic seeds `[101, 202, 303, 404, 505]`. An explicit list
such as `101,202` selects those seeds; `--seeds 101` selects a single seed. Validation
rejects unknown scenarios or policies, duplicate seeds, non-positive duration and speed
outside 1..60 with a non-zero exit code and readable error.
