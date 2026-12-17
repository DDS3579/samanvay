# Simulator architecture (S-13)

The S-13 simulator is a deterministic, physics-informed virtual world that
plugs into the **same** Samanvay pipeline as physical hardware:

```mermaid
flowchart LR
    subgraph SIM["Isolated simulation deployment"]
        SCN[Scenario YAML<br/>seed + config] --> RT[SimulationRuntime]
        RT --> FARM[Virtual farms<br/>farm_a / farm_b (+ optional farm_c/d)]
        RT --> RES[Virtual reservoir node]
        FARM -->|raw telemetry QoS1| BROKER[(Mosquitto sim broker<br/>127.0.0.1:18884)]
        RES -->|raw telemetry QoS1| BROKER
        FARM -->|status / LWT / ack| BROKER
        BROKER -->|telemetry, status, ack| BACKEND[FastAPI backend]
        BACKEND --> ING[Existing ingestion]
        ING --> S08[S-08 calibration]
        S08 --> S09[S-09 history, health, alerts]
        S09 --> WS[World State + WebSocket]
        WS --> S10[S-10 urgency]
        S10 --> S11[S-11 allocator preview]
        S11 --> S12[S-12 Actuation Manager]
        S12 -->|SimMqttCommandTransport| BROKER
        BROKER -->|own cmd topic| FARM
    end
    BACKEND --> DB[(data/simulation/samanvay_sim.db)]
    BACKEND --> DASH[Next.js dashboard<br/>+ simulation panel]
```

## Components

| Layer | Code | Responsibility |
| --- | --- | --- |
| Virtual physical truth | `sim/engine/soil.py`, `tank.py`, `weather.py` | Soil moisture, reservoir volume, weather / rain / heatwave |
| Sensor simulation | `sim/engine/sensor.py` | Raw ADC, noise, drift, reservoir distance conversion |
| Actuator / node behaviour | `sim/engine/farm.py`, `reservoir.py` | Virtual nodes, pump timers, command validation, heartbeat watchdog, status and LWT |
| Fault injection | `sim/engine/faults.py` | Deterministic fault timeline, injection and recovery records |
| Time | `sim/engine/clock.py` | Injectable virtual clock, 1x..60x, pause/resume/stop/reset |
| Randomness | `sim/engine/random.py` | Stable seed derivation per node/component/sensor |
| Orchestration | `sim/runtime.py`, `sim/scenarios.py` | Fixed virtual steps, telemetry scheduling, run report, status |
| MQTT | `sim/mqtt/topics.py`, `sim_broker.py`, `live_transport.py` | Topic constants, loopback-only broker config, per-node MQTT clients |
| Backend control | `backend/app/simulation_service.py`, `api/routes_sim.py` | Simulation mode lifecycle, REST API, WebSocket events, report |
| Command transport | `backend/app/actuation_transport.py` (`SimMqttCommandTransport`) | S-12 to virtual nodes over the isolated broker |
| Dashboard | `dashboard/src/components/control/simulation-panel.tsx` | Engineer-only simulation controls and status |

## Isolation guarantees

1. **Dedicated broker.** `mosquitto/sim/mosquitto.conf` listens only on
   `127.0.0.1:18884`. It never listens on `0.0.0.0` and never shares port
   `1883`. `SimBrokerConfig` rejects non-loopback hosts, port `1883`, and the
   core account as simulator credentials. The production Mosquitto service and
   its configuration are not modified.
2. **Dedicated database.** `SIMULATION_MODE=true` forces
   `data/simulation/samanvay_sim.db`. A hardware `DB_PATH` or the hardware
   database path is rejected at startup. Hardware mode keeps its configured
   database.
3. **Hardware mode cannot start the simulator.** The simulation service is
   constructed only when `settings.simulation_mode` is true. The backend does
   not start the simulator automatically in normal hardware deployment. Every
   `/api/sim/*` endpoint returns `403 SIMULATION_ONLY` in hardware mode.
4. **No production publisher.** `SimMqttCommandTransport` only builds clients
   for the validated loopback simulation endpoint. It has no production
   publisher path and fails closed; it never falls back to another broker.
5. **SIMULATED provenance.** MQTT contract v1.0 is not changed. Run reports,
   API status and the simulation database records carry `SIMULATED`
   provenance; hardware telemetry is never overwritten.
6. **No physical actuation.** Virtual pumps exist only in the simulator and
   consume commands published on the simulation broker.

## MQTT topology

| Purpose | Topic | QoS / retain |
| --- | --- | --- |
| Farm telemetry | `samanvay/irrigation/<node_id>/telemetry` | QoS 1, not retained |
| Reservoir telemetry | `samanvay/irrigation/reservoir/telemetry` | QoS 1, not retained |
| Status | `samanvay/irrigation/<node_id>/status` | QoS 1, retained (`online` / LWT `offline`) |
| Command | `samanvay/irrigation/<node_id>/cmd` | QoS 1, not retained |
| Acknowledgement | `samanvay/irrigation/<node_id>/ack` | QoS 1, not retained |
| Core heartbeat | `samanvay/system/heartbeat` | QoS 1, not retained |

The simulation broker ACL (`mosquitto/sim/acl`) grants the `core` backend
account heartbeat publish, telemetry/status/ack read and command publish; the
`sim` account grants heartbeat read, own command read and telemetry/status/ack
publish. No physical device account is granted access.

## Process lifecycle

```mermaid
stateDiagram-v2
    [*] --> idle
    idle --> running: Start(scenario, seed, speed)
    running --> paused: Pause
    paused --> running: Resume
    running --> stopped: Stop / duration reached
    paused --> stopped: Stop
    stopped --> idle: Reset
```

- `start` requires `idle`; after `stop` a `reset` is required before a new run.
- `pause` freezes virtual time, pumps, faults, weather and telemetry due times.
- `stop` shuts down the virtual nodes and MQTT clients; virtual pump timers stop
  with virtual time.
- `reset` clears `run_id` and the in-memory run report.
- The backend `SimulationService` runs one wall-clock scheduler thread that
  advances the virtual clock by the speed factor. There is no per-farm process.

## Current limitations

- Model parameters in scenarios are **illustrative simulation assumptions**,
  not measured agricultural constants.
- Reservoir volume-to-level conversion assumes a constant-cross-section tank
  (`constant_cross_section`), a labelled simulation geometry assumption.
- Live S-11 automatic planning can return `NO_VALIDATED_VOLUME_MODEL` /
  `INSUFFICIENT_RESOURCE_DATA` because no validated volume model exists; the
  closed loop is verified with an explicit fixture PREVIEW plan.
- S-14 formal safety, S-15 operating modes/drought/kill switch, S-19 live
  weather and later milestones are not implemented.
- Plausible in-range sensor spikes and slow drift may not raise S-09 alerts;
  see `docs/architecture/fault-injection.md`.
