# Samanvay S-07 design specifications

These documents describe what S-08 to S-21 must build. They describe the world
as it is: every capability the current backend does not have is marked
"requires backend capability" or "Unavailable today".

No document contains example data, invented measurements or claimed results.

| Spec | Current status | Backend dependencies | Target milestone |
| --- | --- | --- | --- |
| [analytics.md](./analytics.md) | Spec only | Stored readings (available); calibrated values, thresholds, decision/alert/rain events (missing) | S-08 to S-12 |
| [decisions.md](./decisions.md) | Spec only | Decision record, decision event, urgency inputs, allocation detail (all missing; only an `available: false` flag exists) | S-10 to S-14 |
| [advice.md](./advice.md) | Spec only | Advice list, advice state, human approval endpoint (all missing) | S-16 to S-18 |
| [benchmark.md](./benchmark.md) | Spec only | Benchmark run record, seeds, policy set, sim/hardware metadata (all missing) | S-19 to S-21 |
| [settings.md](./settings.md) | Spec only | Configuration read/write, calibration write, pack list (all missing) | S-08 to S-21 |
| [calibration-wizard.md](./calibration-wizard.md) | Spec only; UI shows an honest unavailable state | Calibration read/write, stability window, validation (all missing) | S-08 |
| [domain-swap.md](./domain-swap.md) | Spec only | `pack_change` event, pack endpoint, pack registry (all missing; `active_pack` is read-only) | After contract v1.1 |

## Capability baseline

The S-07 backend implements:

- `GET /api/health`, `GET /api/state`, `GET /api/nodes`, `GET /api/readings`
- WebSocket `/ws` with `state_update`, `reading`, `node_status`, `ack`
- MQTT ingest, SQLite storage, a read-only working state

Everything else referenced by these specs is a target, not a current feature.
See the CP0 capability report and the final CP5 report for the full list.
