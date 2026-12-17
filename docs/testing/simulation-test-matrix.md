# Simulation test matrix (S-13)

This matrix describes what the S-13 test suites cover and how each test is
classified. Counts in the completion report come from actual executed runs.

## Test suites

| Suite | Type | Main coverage |
| --- | --- | --- |
| `backend/tests/test_sim_engine.py` | Unit | Soil drying, temperature factor, lower equilibrium, bounds, irrigation/rain gain, reservoir pumped/refill/rain/empty/full/simultaneous/mass balance, invalid flows, weather daily curve/heatwave/rain/forecast/reproducibility/different seeds, sensors raw ADC/noise/drift/stuck/spike/missing/invalid/error/recovery, clock, faults, scenario loading |
| `backend/tests/test_sim_faults.py` | Unit + engine integration | Deterministic fault timeline, each fault type, recovery, sequence/reset, offline/online, heartbeat watchdog, pump not responding modes, scenario fault packs |
| `backend/tests/test_sim_closed_loop.py` | Integration (fixture + real S-08..S-12 services) | Contract telemetry -> ingest -> S-08 -> S-09 -> S-10 -> S-11 preview -> S-12 simulation transport -> virtual pump -> soil/reservoir change -> subsequent telemetry, plus same-seed reproducibility and 1x vs 60x equivalence |
| `backend/tests/test_sim_api.py` | API integration (isolated sim DB) | Simulation mode status/scenarios/start/pause/resume/stop/reset/speed validation, invalid transitions, hardware mode 403 and simulator unavailable, no hardware DB write, report/run id/provenance |
| `dashboard/src/components/control/simulation-panel.test.tsx` | Component test | Simulation badge, scenario/seed/speed, explicit simulation run controls, status fields, fault timeline, hardware-mode disabling |
| `backend/tests/test_sim_mqtt_live.py` (if present) | Isolated broker optional | Live loopback sim broker smoke when Mosquitto credentials/config are available |

## Broker and physical hardware distinction

- Unit tests use the in-process deterministic loopback transport
  (`LoopbackTransport`) or directly the engine.
- API and closed-loop tests use fixture data and the existing services; they do
  not connect to the production broker or write the hardware database.
- Any live broker test must use `mosquitto/sim/mosquitto.conf` on
  `127.0.0.1:18884`. Never run tests or `mosquitto_pub` against the production
  listener on `1883`.
- **No physical hardware test is claimed.** No real ESP32, relay or pump was
  actuated.

## Requirement mapping

| Requirement | Where tested |
| --- | --- |
| Farm physics (drying, temperature, bounds, irrigation, rain, independence, high-speed stability) | `test_sim_engine.py` |
| Reservoir (pump/refill/rain/empty/full/simultaneous/mass balance/invalid flow) | `test_sim_engine.py` |
| Weather (daily curve, heatwave, rain vs forecast, seeds) | `test_sim_engine.py`, closed loop |
| Sensors (raw ADC, noise, drift, stuck, spike, missing/invalid, recovery) | `test_sim_engine.py`, `test_sim_faults.py` |
| MQTT contract topics/payload validation, seq, duplicate cmd id, watchdog, reconnect determinism | `test_sim_engine.py`, `test_sim_faults.py`, `test_sim_closed_loop.py` |
| Faults (7 types) and recovery | `test_sim_faults.py`, `test_sim_engine.py` |
| Time (1x..60x, pause/resume/stop/reset, timers, equivalence) | `test_sim_engine.py`, `test_sim_closed_loop.py`, `test_sim_api.py` |
| Determinism (same seed identical, different seeds differ, independent streams) | `test_sim_engine.py`, `test_sim_closed_loop.py` |
| Closed loop (telemetry through S-08..S-12 and back) | `test_sim_closed_loop.py` |
| Isolation / safety (broker loopback, no production publisher, separate DB, hardware mode blocked, no hardware command) | `test_sim_api.py`, `test_sim_engine.py`, closed loop |
| Regression | Full backend pytest, Ruff, dashboard tsc/vitest/eslint/build, `git diff --check` |

## Running checks

From the repository root (Git Bash on Windows):

```bash
.venv/Scripts/python.exe -m ruff check backend sim
.venv/Scripts/python.exe -m pytest -q
cd dashboard
npx tsc --noEmit
npm test -- --run
npm run lint
npm run build
```
