# Samanvay - Team Digira (Divya, Prabin & Ushika)

**A domain-agnostic multi-agent coordination engine, first built as an autonomous farm manager.**

Samanvay (Nepali and Sanskrit for *coordination*) shares a limited resource fairly between competing consumers. In the first deployment, several farms share one water source: ESP32 nodes report soil and tank conditions, small machine learning models forecast what happens next, a deterministic allocator decides who gets water, a safety layer guards every command, and an AI explainer tells you why, live, in a dashboard on your phone or laptop.

Everything runs **locally on one laptop**. The hardware only senses and obeys.

> **Status:** in development for a science exhibition. The roadmap (V1 to V8) is at the bottom. Commands below follow the planned repository layout in the implementation plan; adjust paths if your tree differs.

---

## Contents
- [Why Samanvay](#why-samanvay)
- [Features](#features)
- [How it works](#how-it-works)
- [Repository layout](#repository-layout)
- [Hardware](#hardware)
- [Quick start](#quick-start)
- [Configuration](#configuration)
- [MQTT contract](#mqtt-contract)
- [Scenario packs](#scenario-packs)
- [Intelligence layer](#intelligence-layer)
- [Safety design](#safety-design)
- [Benchmarking](#benchmarking)
- [API overview](#api-overview)
- [Dashboard](#dashboard)
- [Testing](#testing)
- [Roadmap](#roadmap)
- [Limitations and honesty](#limitations-and-honesty)
- [Documentation](#documentation)

---

## Why Samanvay

Many farms draw from one river, canal, lake or tank. When it runs low, several farms go dry together and someone has to decide who gets water first. Fixed rotations and guesses ignore how dry each farm really is, how much water is left and whether rain is coming.

Samanvay makes that decision from live data, explains it, and keeps humans in control. The same engine is built around four ideas, so other domains can reuse it:

| Concept | Meaning | In the farm demo |
|---|---|---|
| Resource | A limited pool with a level and a refill or drain rate | The reservoir |
| Consumers | Entities that request from the pool | Farms A to D |
| Actuators | How an allocation is physically executed | Pumps, valves, relays |
| Policy | Rules and objectives | Survival thresholds, fairness, water saved |

## Features

- **One app for the whole farm:** what is dry, what is too hot, what the soil likely needs, what to do next.
- **Automatic watering** inside hard safety limits, with timed commands that expire by themselves.
- **Prediction, not guesswork:** small ML models forecast drying rate, time to critical and reservoir depletion.
- **Fair allocation under scarcity,** including a drought mode that rations a falling reservoir.
- **Agent team:** irrigation, climate, crop planner and soil advisor, coordinated by an arbiter. Only water actions run on their own; other advice needs human approval.
- **Explanations you can check:** an LLM writes the reasoning from structured numbers, a validator rejects anything that does not match, and a template fallback works with the LLM off.
- **Simulator** that speaks the same MQTT contract as the hardware, so software never waits for wiring.
- **Benchmark harness** comparing Samanvay with a fixed timer, equal split and threshold-only baselines.
- **Scenario packs** (config files) and a **live domain swap** from irrigation to another resource-sharing problem.
- **English and Nepali** dashboard text.
- **Installable web app** for phone and desktop, no cloud needed.

## How it works

```mermaid
flowchart TB
  subgraph Field["Field layer (ESP32 nodes)"]
    F["4 farm nodes: soil moisture, soil temp, air temp, humidity"]
    R["Reservoir node: level, rain, light"]
    A["Relays: pumps and valves"]
  end
  subgraph Bus["Messaging"]
    M["Mosquitto MQTT broker"]
    S["Simulator (same contract)"]
  end
  subgraph Core["Samanvay core (FastAPI, Python)"]
    I["Ingest and cleaning"]
    ST["State store (SQLite)"]
    FC["Forecaster (small ML models)"]
    AR["Arbiter (deterministic allocator)"]
    SF["Safety layer"]
    AG["Agent team + LLM explainer + approvals"]
  end
  D["Dashboard (Next.js web app)"]
  F --> M
  R --> M
  S --> M
  M --> I --> ST --> FC --> AR --> SF --> M
  M --> A
  ST --> AG
  AR --> AG
  Core --> D
```

The decision loop runs every few seconds:

1. **Sense:** nodes publish raw readings.
2. **Clean:** calibrate, smooth, flag stale, stuck or out-of-range data.
3. **Predict:** forecast moisture and time to critical per farm, and reservoir depletion.
4. **Score need:** urgency from moisture gap, time to critical, crop sensitivity and time since last watering.
5. **Agents propose:** irrigation requests plus climate, crop and soil advice.
6. **Allocate:** split the limited water by urgency within the budget.
7. **Safety check:** every command passes hard rules.
8. **Act:** timed pump commands over MQTT.
9. **Explain:** the LLM (or a template) writes the reason from the decision data.
10. **Learn:** compare predictions with reality and update the models.

**The LLM never decides and never controls hardware.** Models predict, a formula decides, the safety layer guards.

## Repository layout

```text
samanvay/
  contract/        MQTT contract v1, JSON schemas, example messages
  firmware/        ESP32 firmware: farm_node/, reservoir_node/, common/
  backend/         FastAPI app: ingest, engine, forecast, agents, API
  dashboard/       Next.js web app
  sim/             simulator, scenarios, benchmark harness
  packs/           scenario packs and crop knowledge base
  scripts/         start, stop, demo and backup scripts
  docs/            hardware notes, evidence logs, exhibition material
```

## Hardware

All nodes are ESP32 DevKit boards. Three budget options (NPR, rough estimates; check current prices):

| Option | Setup | Approx. cost |
|---|---|---|
| A | 4 farms + reservoir, real plants | 13,000 |
| B | 4 farms + reservoir, demo model without real plants | 12,300 |
| C | 2 farms + reservoir, cheapest start | 6,750 |

**Farm node:** capacitive soil moisture sensor, DS18B20 soil temperature probe, DHT22 air temperature and humidity, one relay channel for the pump.
**Reservoir node:** JSN-SR04T waterproof ultrasonic level sensor, BH1750 light sensor, rain sensor.

Wiring rules that matter:

- Use **ADC1 pins** (GPIO 32 to 39) for analog sensors; ADC2 pins misbehave while Wi-Fi is on.
- The ultrasonic echo pin outputs 5 V. Use a voltage divider before the ESP32 pin.
- Power pumps from a **separate 5 V supply** through an opto-isolated relay, with a shared ground and a flyback diode. Never power a pump from an ESP32 pin.
- Fit a **physical kill switch** in the pump supply.
- Use a dedicated **2.4 GHz** router; ESP32 boards do not support 5 GHz.

Suggested pin maps are in `docs/hardware/`. Verify them against your board.

## Quick start

### Prerequisites
- Python 3.11 or newer
- Node.js 20 LTS
- Eclipse Mosquitto 2.x
- Git
- Optional: Ollama for a local LLM

### 1. Clone and install
```bash
git clone <your-repo-url> samanvay
cd samanvay

# backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r backend/requirements.txt

# dashboard
cd dashboard && npm install && cd ..
```

### 2. Configure
```bash
cp .env.example .env
# edit .env: broker address, credentials, hardware and LLM modes
```

### 3. Set up the MQTT broker
Create `mosquitto.conf`:
```text
listener 1883
allow_anonymous false
password_file /etc/mosquitto/passwd
persistence true
```
Create one user per client (`core`, `sim`, `farm_a`, `farm_b`, `farm_c`, `farm_d`, `reservoir`) with `mosquitto_passwd`, then start Mosquitto.

### 4. Run the system
One command (planned script):
```bash
./scripts/start.sh            # Windows: scripts\start.bat
```
Or start the parts by hand:
```bash
uvicorn backend.app.main:app --host 0.0.0.0 --port 8000
cd dashboard && npm run dev
python -m sim.simulator --scenario normal_week --speed 1     # when HARDWARE=sim or mixed
```
Open the dashboard at `http://<laptop-ip>:3000` from any device on the same network.

### 5. Stop safely
```bash
./scripts/stop.sh             # sends "off" to every pump first
```

## Configuration

Key settings in `.env`:

| Variable | Example | Meaning |
|---|---|---|
| `MQTT_HOST`, `MQTT_PORT` | `192.168.10.10`, `1883` | Broker address (use a DHCP reservation) |
| `MQTT_USER`, `MQTT_PASSWORD` | `core`, `...` | Backend credentials |
| `DB_PATH` | `data/samanvay.db` | SQLite file |
| `PACK` | `irrigation` | Active scenario pack |
| `HARDWARE` | `real`, `sim`, `mixed` | Real nodes, full simulator, or a mix |
| `LLM` | `ollama`, `claude`, `off` | Explainer provider |
| `OLLAMA_MODEL` | `...` | Local model name when using Ollama |
| `ANTHROPIC_API_KEY` | `...` | Only if `LLM=claude` |
| `LATITUDE`, `LONGITUDE` | `27.7172`, `85.3240` | Location for the weather forecast |
| `LOG_LEVEL` | `INFO` | Logging level |

**Operating modes in the app:** `auto` (system acts), `manual` (system scores but only you send commands), `observe` (no commands at all). A kill switch locks every actuator.

## MQTT contract

Contract version 1.0 is the single source of truth between hardware and software (`contract/`). Nodes send **raw values**; the backend calibrates. Every message carries `"v":1`.

| Topic | From | Notes |
|---|---|---|
| `samanvay/irrigation/<node_id>/telemetry` | node | QoS 0, every 5 to 10 s |
| `samanvay/irrigation/<node_id>/status` | node | QoS 1, retained, last will |
| `samanvay/irrigation/<node_id>/cmd` | core | QoS 1, timed commands |
| `samanvay/irrigation/<node_id>/ack` | node | QoS 1 |
| `samanvay/system/heartbeat` | core | every 5 s |

Farm telemetry:
```json
{"v":1,"node_id":"farm_a","seq":1042,"uptime_s":10420,
 "soil_raw":2310,"soil_temp_c":24.1,"air_temp_c":27.3,"humidity_pct":58.0,
 "pump_on":false,"rssi":-61,"fw":"1.0.0","err":[]}
```
Command and acknowledgement:
```json
{"v":1,"cmd_id":"c-000142","node_id":"farm_a","actuator":"pump","command":"on","duration_s":30}
{"v":1,"cmd_id":"c-000142","node_id":"farm_a","state":"started","pump_on":true}
```

Key rules:
- Every `on` command carries a duration, and the node turns the actuator off by itself.
- A node that hears no heartbeat for 60 s switches actuators off and keeps sensing.
- Duplicate `cmd_id` values are never executed twice.
- Changes to the contract go through change control and a version bump.

## Scenario packs

A scenario pack is a config file that defines the resource, consumers, actuators, policy and dashboard labels. The engine contains no domain words in its logic, so loading a different pack changes the application.

```yaml
domain: irrigation
labels: {resource: Reservoir, consumer: Farm, unit: L, action: Water}
resource: {id: reservoir, unit: litres, capacity: 50, reserve_floor: 5, min_level_pct: 15}
consumers:
  - {id: farm_a, label: Farm A, target: 60, critical: 25, wilt: 25, sensitivity: 0.5, pct_per_litre: 2.0}
actuators:
  - {id: pump_a, node: farm_a, type: relay, max_on_s: 60, flow_lps: 0.06}
policy:
  weights: {gap: 0.40, ttc: 0.30, sens: 0.20, wait: 0.10}
  rain_discount: {probability: 60, factor: 0.5, margin: 10}
  safety: {soak_min: 20, max_concurrent: 2, saturation_pct: 85}
```

Planned packs: farm irrigation (physical), load-shedding power budget (physical or simulated), building water tank, lab or server cooling, campus Wi-Fi (simulated). Packs are swapped live from the Settings page or `POST /api/pack`.

## Intelligence layer

**Cleaning:** median of 5 samples, exponential smoothing, spike rejection, quality flags (`ok`, `stale`, `out_of_range`, `stuck`, `gap`).

**Forecaster:** targets are moisture in 30 and 60 minutes and hours until critical moisture. Model ladder: per-farm exponential decay, then ridge regression, then gradient boosting if it beats ridge. Evaluated on time-ordered splits against a "same as now" baseline.

**Urgency score** (0 to 1):
```text
G = clamp((target - moisture) / (target - wilt), 0, 1)
R = clamp(1 - time_to_critical_h / 12, 0, 1)
S = crop sensitivity
H = clamp(hours_since_watering / 24, 0, 1)
U = 0.40*G + 0.30*R + 0.20*S + 0.10*H
if rain_probability > 60% and moisture > wilt + 10: U = U * 0.5
```

**Allocator:** priority-greedy within the reservoir budget, pump flow limits, minimum dose and a concurrent pump cap. A small linear program with a fairness term is planned for later.

**Agents (LangGraph):** irrigation, climate, crop planner and soil advisor produce structured outputs from models and rules. The arbiter is the deterministic allocator. Advice goes to an approvals queue. The soil advisor does not use NPK sensors; it works from crop stage, history and optional soil-test entries and always labels its output as an estimate.

**Explainer:** an LLM writes the reasoning from the decision JSON. A grounding validator checks every number and claim; if it fails, or the LLM is off or slow, a template is used.

## Safety design

Every command, from the engine, the manual API or an agent, passes the same rules:

| Rule | Check |
|---|---|
| S1 | Reservoir at or above the minimum level (default 15 percent) |
| S2 | Run time at or below the maximum (default 60 s) |
| S3 | Soak interval since the last watering of that farm (default 20 min) |
| S4 | Simultaneous pumps at or below the cap (default 2) |
| S5 | Moisture below the saturation limit (default 85 percent) |
| S6 | Data fresh and in range, otherwise no automatic watering |
| S7 | Kill switch off |
| S8 | Node online with a recent heartbeat |

Defence in depth: nodes enforce their own timers, relays default to off at boot, on Wi-Fi loss and on watchdog reset, and a physical kill switch cuts the pump supply.

## Benchmarking

The benchmark runs the same scenario under each policy with several seeds and reports the mean and spread.

| Item | Options |
|---|---|
| Policies | Fixed timer, equal split, threshold only, Samanvay |
| Scenarios | normal week, drought, heatwave, rain forecast, sensor failure |
| Metrics | water used (L), crop-stress hours, Jain's fairness index, response time to critical, prediction error |

Run it from the dashboard Benchmark page or from the command line (planned):
```bash
python -m sim.bench --scenario drought --policy all --seeds 5
```
Results are stored in the database and exported as PNG charts. Jain's fairness index is `(sum x)^2 / (n * sum of x^2)`, where `x` is each farm's satisfied share.

## API overview

REST under `/api`, live events over WebSocket `/ws`.

| Endpoint | Purpose |
|---|---|
| `GET /api/health` | Liveness, broker, database, active pack, mode |
| `GET /api/state` | Full world snapshot |
| `GET /api/readings` | Sensor history |
| `GET /api/forecast` | Forecasts and time to critical |
| `GET /api/decisions` and `/{cycle_id}` | Decision audit trail |
| `POST /api/control/pump` | Manual timed pump command (passes safety) |
| `POST /api/control/kill` | Kill switch |
| `POST /api/control/mode` | `auto`, `manual`, `observe` |
| `GET /api/advice`, `POST /api/advice/{id}/approve` or `/reject` | Approvals queue |
| `GET` and `PUT /api/calibration/{node_id}` | Calibration values |
| `GET` and `POST /api/pack` | Active pack and live swap |
| `POST /api/sim/start`, `/stop`, `/fault` | Simulator control |
| `POST /api/bench/run`, `GET /api/bench/results` | Benchmarks |

WebSocket events: `state_update`, `reading`, `decision`, `command`, `ack`, `advice_new`, `advice_update`, `alert`, `node_status`, `mode_change`, `pack_change`, `bench_progress`.

## Dashboard

Next.js and TypeScript, installable on phone and desktop. Pages: **Home** (reservoir gauge, farm cards, what to do next), **Farms** (animated map), **Charts** (readings and forecast overlays), **Agents** (live reasoning with a "why" expander), **Advice** (approve or reject), **Control** (mode, manual pumps, kill switch), **Benchmark**, **Settings** (calibration, thresholds, crop, language, pack).

Anything simulated is clearly labeled as simulated.

## Testing

```bash
pytest backend/tests -q                 # unit and scenario tests
python -m sim.bench --scenario all      # benchmark regression
```

| Level | Covers |
|---|---|
| Unit | Calibration, cleaning, quality flags, urgency, allocator, each safety rule, forecaster metrics, validator, pack loader |
| Scenario | Five scenarios across four policies with no safety violations; seeded and reproducible |
| Contract | Every message validated against the schemas |
| Fault | Broker restart, node drop, LLM down, internet down, duplicate commands |
| Soak | 24 hours with simulator and real nodes |

## Roadmap

| Version | Scope |
|---|---|
| V1 | One node to MQTT to a basic dashboard; manual and threshold pump control |
| V2 | Four farms plus reservoir; urgency scoring; live dashboard |
| V3 | Arbiter with water budget, safety layer, drought mode (minimum exhibition-ready) |
| V4 | Forecaster, weather forecast, reservoir forecast, benchmark versus baselines |
| V5 | Agent team, approvals, LLM explainer with validator, Nepali interface |
| V6 | Scenario packs, live domain swap, what-if simulator, sensor-failure detection |
| V7 | Real pilot: LoRa, solar, proper valves and flow meters (after the exhibition) |
| V8 | Bonus: free satellite layer (Sentinel-2 indices) if time allows |

## Limitations and honesty

- The exhibition rig is a **scaled model**: a tank and soil trays stand in for a real source and farms.
- Smart irrigation already exists. The contribution is multi-consumer arbitration under scarcity, with forecasts and explanations, as a reusable engine.
- There is no long historical dataset. Forecasters learn online and start from **simulated data, which is always labeled as such**.
- Nutrient and crop advice is an **estimate** from rules and history, needs human approval and should be verified with a soil test. There are no NPK sensors.
- Crop knowledge-base values are placeholders until checked against local agricultural extension guidance.
- The prototype uses Wi-Fi, USB power and hobby pumps. A field deployment needs long-range radio, solar power, rugged sensors and proper valves, and should be piloted before any claims about savings.
- Satellite imagery cannot resolve the table model (10 m pixels) and shows possible stress, not exact nutrient diagnoses.
- Code is written with AI assistance and reviewed and tested by the team.

## Documentation

- **Project Blueprint (PDF):** scope, architecture, hardware, budgets, intelligence layer, benchmarking, practical feasibility, risks.
- **Implementation Plan:** tasks, contract, gates, timeline and checklists for each role.
- `contract/`: the MQTT contract and schemas.
- `docs/hardware/`: wiring photos, pin maps and calibration sheets.

## Contributing

Work on your own branch (`sw`, `iot` or `exh`), keep `main` demo-ready, and open changes through the weekly integration session. Contract changes need a version bump and sign-off from both the hardware and software sides.

## License

Add a license before publishing (for example MIT or Apache-2.0).

## Acknowledgements

Built for a science exhibition in Nepal. Uses open-source tools including Eclipse Mosquitto, FastAPI, Next.js, scikit-learn, statsmodels, LangGraph and Open-Meteo.