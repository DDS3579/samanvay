# Simulation data flow (S-13)

The simulator behaves as virtual hardware nodes. It does **not** write values
directly into World State or into the hardware database.

```mermaid
sequenceDiagram
    participant RT as SimulationRuntime
    participant Node as Virtual farm/reservoir node
    participant B as Sim MQTT broker 127.0.0.1:18884
    participant API as FastAPI backend (simulation mode)
    participant P as S-08/S-09 + World State
    participant A as S-10/S-11/S-12
    participant UI as Dashboard

    RT->>Node: step(dt=1s virtual)
    Node->>Node: update truth, sensors, faults, pump timer
    Node->>B: telemetry (raw ADC, distance, env) QoS1, seq++
    Node->>B: status retained online (LWT offline)
    B->>API: telemetry/status subscription
    API->>API: validate MQTT contract v1.0
    API->>P: existing ingestion -> calibration -> history/health/alerts -> world state
    API-->>UI: WebSocket events (state_update, reading, alert, ...)
    UI->>API: GET /api/world, /api/farms, /api/readings, /api/alerts
    API->>A: urgency (S-10)
    A->>B: S-12 CommandMessage via SimMqttCommandTransport
    B->>Node: own command topic samanvay/irrigation/<id>/cmd
    Node->>Node: validate contract + node + actuator + duration, idempotent cmd_id
    Node->>B: ack started (or rejected)
    API->>API: S-12 lifecycle update via existing ack handler
    RT->>Node: advance virtual pump timer
    Node->>Node: pump_on -> soil gain, reservoir pumped volume
    Node->>B: ack done / expired
    Node->>B: next telemetry reflects changed soil / reservoir
```

## Flow in words

1. Virtual farms generate true soil moisture, soil/air temperature, humidity
   and reservoir volume from scenario parameters and the seeded weather model.
2. Sensor simulation converts truth into raw contract fields (`soil_raw`,
   `dist_cm`, `rain_raw`, `lux`, temperatures, etc.) plus Gaussian noise and
   configured drift. Missing or invalid readings use `null` and `err`, as
   allowed by contract v1.0.
3. Each virtual node publishes raw telemetry on its contract topic through the
   dedicated simulation broker. Farm telemetry is scheduled every 10 virtual
   seconds, reservoir telemetry every 5 virtual seconds, and the core heartbeat
   every 5 virtual seconds. A virtual-node watchdog shuts pumps off after 60
   virtual seconds without heartbeat and emits `expired` acknowledgements.
4. The backend receives telemetry through the same MQTT bridge and ingestion
   pipeline used for hardware. S-08 calibrates and classifies; S-09 records
   history, node health and alerts; World State updates; WebSocket events flow
   to the dashboard.
5. S-10 computes urgency and S-11 produces allocation previews. When S-12
   dispatches a simulated command in simulation mode, `SimMqttCommandTransport`
   publishes the exact `CommandMessage` to the farm command topic.
6. The virtual node validates the message, acknowledges it, runs the pump for
   the commanded duration in virtual time, applies soil gain and reservoir
   consumption, and publishes `done` when finished.
7. The next telemetry cycle publishes the changed soil moisture and reservoir
   distance. The backend records the updated state and command lifecycle.

## What the simulator never does

- It never publishes calibrated moisture percentages in place of raw ADC.
- It never publishes to the production broker `1883`.
- It never writes into `data/samanvay.db` or copies simulated values into
  hardware records.
- It never sends commands to physical devices or marks simulated commands as
  hardware commands.
- It never adds simulation labels to MQTT contract v1.0 fields. Provenance is
  stored in the isolated simulation database, deployment metadata, API status
  and run reports.

## Provenance

Each simulation run has a unique `run_id` (for example `sim-<token>`) and a
report containing: run ID, scenario ID, seed, virtual start time, simulated
duration, acceleration factor, active nodes, active faults, fault timeline,
simulation configuration version, pack version, software version where
available, and `provenance: SIMULATED`. The dashboard shows a `SIMULATION`
badge and labels fault injection as simulated.
