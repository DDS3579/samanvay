# Simulation quickstart (S-13)

This guide starts Samanvay in **explicit simulation deployment mode**. It uses
only the dedicated loopback simulation broker and isolated simulation database.
It never touches the production broker on port 1883 or the hardware database.

## Safety rules

- Do not change `MQTT_HOST`/`MQTT_PORT` to a production broker. In simulation
  mode the backend validates loopback host and port `18884`, and rejects
  hardware mode combinations.
- Start the dedicated simulation broker only with
  `mosquitto/sim/mosquitto.conf`. Never stop, modify or restart the production
  Mosquitto service.
- Never commit credentials. Reuse the existing Mosquitto password file and
  dedicated simulation/core accounts; do not print passwords in logs or docs.
- The simulator controls affect only virtual nodes. There is no physical
  hardware control endpoint in the dashboard or API.

## 1. Prepare a simulation environment file

Copy `.env.simulation.example` to a separate untracked environment file (for
example `.env.simulation`) and fill in the existing `MQTT_PASSWORD` (core) and
`MQTT_SIM_PASSWORD` (sim) values locally. Required simulation settings:

```text
SIMULATION_MODE=true
HARDWARE=sim
APP_ENV=simulation
MQTT_HOST=127.0.0.1
MQTT_PORT=18884
MQTT_SIM_HOST=127.0.0.1
MQTT_SIM_PORT=18884
MQTT_SIM_USER=sim
SIM_DB_PATH=data/simulation/samanvay_sim.db
SIM_MAX_SPEED=60
ACTIVE_FARM_IDS=farm_a,farm_b
```

The default scenario activates `farm_a`, `farm_b` and `reservoir`. Scenarios or
test fixtures that explicitly list four farms can activate `farm_c`/`farm_d`.

## 2. Start the dedicated simulation broker

From the repository root (adjust the path to `mosquitto.exe` if it is not on
PATH):

```bash
mosquitto -c mosquitto/sim/mosquitto.conf -v
```

Confirm it listens only on `127.0.0.1:18884`. The configuration uses the
existing `mosquitto/passwd` file and `mosquitto/sim/acl`; it does not alter the
production broker configuration or credentials. If the existing accounts are
incompatible, stop and report the exact issue instead of resetting accounts or
creating replacement passwords.

## 3. Start the backend in simulation mode

Load the simulation environment variables in your shell, then from the
repository root:

```bash
.venv/Scripts/python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

Startup fails closed if simulation isolation validation fails or if the
simulation MQTT transport cannot be initialised against the validated loopback
endpoint. There is no fallback to the production broker.

Check status and scenarios:

```bash
curl http://127.0.0.1:8000/api/sim/status
curl http://127.0.0.1:8000/api/sim/scenarios
```

In hardware mode (without `SIMULATION_MODE=true`), `/api/sim/*` endpoints are
not available for control (`403 SIMULATION_ONLY` where the service exists, or
`503 SIMULATION_UNAVAILABLE` when no simulator is constructed).

## 4. Start the dashboard

```bash
cd dashboard
npm run dev
```

For the simulation deployment, set `NEXT_PUBLIC_DEPLOYMENT_HARDWARE=sim` in the
dashboard environment file so the existing provenance marker labels live data
as simulated (for example on the presentation and status views). The public
presentation keeps its simulated-data marker; no engineering controls are
exposed to ordinary visitors.

Open the Control view for the engineer-only **Simulation controls** panel. Use
the simulation-labelled controls: **Start simulation**, **Pause simulation**,
**Resume simulation**, **Stop simulation**, **Reset simulation**, scenario
selection, seed and 1x..60x speed. The panel shows the SIMULATION badge, run
ID, virtual clock, active nodes, virtual pump states, reservoir level and
weather, and the injected-fault timeline. Home, Farms, Charts and Alerts pages
read simulated data through the normal backend REST and WebSocket paths.

## 5. Drive the API directly (optional)

```bash
curl -X POST http://127.0.0.1:8000/api/sim/start \
  -H "Content-Type: application/json" \
  -d '{"scenario_id":"heatwave","seed":404,"speed":60}'

curl -X POST http://127.0.0.1:8000/api/sim/pause
curl -X POST http://127.0.0.1:8000/api/sim/resume
curl -X POST http://127.0.0.1:8000/api/sim/speed -H "Content-Type: application/json" -d '{"speed":10}'
curl -X POST http://127.0.0.1:8000/api/sim/stop
curl -X POST http://127.0.0.1:8000/api/sim/reset
curl http://127.0.0.1:8000/api/sim/report
```

Scenarios: `normal_week`, `drought`, `heatwave`, `rain_forecast`,
`sensor_failure`. State rules: start only from `idle`; after `stop`, call
`reset` before another start.

## 6. Stop safely

1. Stop a running simulation from the panel or `POST /api/sim/stop`, then
   `POST /api/sim/reset` if you need to clear the run.
2. Stop the backend process (Ctrl+C). The shutdown hook stops active simulator
   clients.
3. Stop only the simulation Mosquitto process you started. Leave the production
   Mosquitto service untouched.
4. The simulation database `data/simulation/samanvay_sim.db` is isolated from
   the hardware database. Do not copy simulated rows into hardware records.

## Troubleshooting

| Symptom | Likely cause / action |
| --- | --- |
| `403 SIMULATION_ONLY` | Backend is in hardware mode; restart with explicit simulation env and loopback sim broker |
| `SIM_BROKER_ERROR` / transport error | Simulation broker not running or credentials/ACL incompatible; check `mosquitto/sim/mosquitto.conf` and existing account compatibility without printing passwords |
| `ConfigurationError` at startup | Sim host/port or DB path violates isolation (for example non-loopback host, port 1883, hardware DB path) |
| Live S-11 preview says `NO_VALIDATED_VOLUME_MODEL` / `INSUFFICIENT_RESOURCE_DATA` | Known limitation: no validated volume model exists; closed-loop tests use an explicit fixture PREVIEW plan |
