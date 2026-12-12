# Samanvay: Implementation Plan

Three-role execution plan for the exhibition build | Version 1.0 | 12 December 2026

---

## 0. How to use this plan

This plan turns the Samanvay blueprint into tasks that can be executed in order. Every task has an ID, an owner, concrete steps and a "done when" test, so nobody has to guess. It assumes **three people in three roles**.

| Role | Who | Mission | Has the final say on |
|---|---|---|---|
| **Software Lead** | Divya | All code except firmware: MQTT bridge, backend, APIs, simulator, ML, allocator, safety layer, agents, dashboard, benchmarks, launch scripts | Architecture, the data contract, algorithms, dashboard |
| **IoT Lead** | Teammate | Everything physical: parts, wiring, ESP32 firmware, calibration data, the table model, power, hardware reliability | Wiring, firmware behavior, calibration, hardware safety |
| **Exhibition and Design Lead** | Teammate | Project design refinement for the exhibition: how the model looks, poster, story, demo script, judge Q and A, documents, rehearsals, logistics | Story, stand design, demo flow, documents |

### Task ID notation
- **S-xx**: Software tasks (Divya)
- **H-xx**: Hardware and IoT tasks
- **E-xx**: Exhibition and design tasks
- **I-xx**: Integration gates (all three people must pass them together)

### Ground rules (read these twice)
1. **Contract first.** The MQTT contract in Section 3 is frozen in week 1. Both sides build against it. Changes go through change control (Section 1.5).
2. **Simulator first.** Software never waits for hardware. Hardware never waits for software. They meet at the contract.
3. **Every ON command has a duration.** The node turns the actuator off by itself. This is the single most important safety rule.
4. **Evidence for every claim.** Each finished task leaves proof: a photo, a log line, a screenshot or a test result in the evidence log.
5. **One change at a time** when debugging. Change, test, record.
6. **Daily 10-minute check-in** and a **weekly integration session**. No silent blockers.
7. **Cut from the end, never from the middle.** If time runs short, drop the last version, not the foundations.
8. **Label estimates.** Anything simulated, synthetic or estimated is labeled that way in the app and on the poster.
9. **Freeze dates are real.** After feature freeze only bug fixes and rehearsal.
10. **Humans stay in control.** Kill switch, manual override and approvals always work.

### Definition of done
- **Task done:** it works, it passed its "done when" test, evidence is logged, and the code or file is committed or saved in the shared folder.
- **Gate passed:** all tasks listed for the gate are done and the joint test for the gate was run by two people, not one.

### Reading order
| Role | Read first | Then |
|---|---|---|
| Software Lead | Sections 1 to 4, 7 | 8 |
| IoT Lead | Sections 1 to 3, 5, 7 | 8 |
| Exhibition Lead | Sections 1 to 3, 6, 7, 8 | skim 4 and 5 for the vocabulary |

---

## 1. Team operating system

### 1.1 Rhythm
| Ritual | When | Length | Content |
|---|---|---|---|
| Daily check-in | every working day, same time | 10 min | Done yesterday, doing today, blocked by |
| Weekly integration session | same day each week | 60 to 90 min | All three together: run the current gate test, fix mismatches, plan next week |
| Weekly demo to each other | end of integration session | 10 min | Each person shows the one thing that now works |
| Gate review | at each gate | 30 min | Walk through the gate checklist and sign off |

### 1.2 Shared spaces
- **Chat group** for daily messages. Pin the contract, the node registry and the board link.
- **Shared drive folder** with subfolders: `contract`, `evidence`, `photos`, `exhibition`, `reports`.
- **Status board** with four columns: Todo, Doing, Blocked, Done. One card per task ID.
- **Evidence log** (one sheet): date, task ID, what was proven, link to photo or log, person.
- **Node registry** (one sheet): see Section 3.2. Single source for IDs, IPs and pins.
- **Issue list** (one sheet): bug, who found it, owner, status, date closed.

### 1.3 Repository layout
One repository, one folder per owner. The IoT Lead only touches `firmware/` and `docs/hardware/`. The Exhibition Lead only touches `docs/exhibition/`.

```text
samanvay/
  contract/        contract v1 text, JSON schemas, example messages     (Software owns, all read)
  firmware/        farm_node/, reservoir_node/, common/                 (IoT owns)
  backend/         FastAPI app, models, agents, tests                   (Software)
  dashboard/       Next.js app                                          (Software)
  sim/             simulator, scenarios, benchmark harness              (Software)
  packs/           scenario packs, crop knowledge base                  (Software)
  scripts/         start, stop, demo, backup scripts                    (Software)
  docs/
    hardware/      wiring photos, calibration sheets, pinouts          (IoT)
    exhibition/    poster, script, handouts, report                     (Exhibition)
    evidence/      logs and screenshots                                 (all)
```

### 1.4 Git workflow (keep it simple)
- Branches: `main` (always demo-ready), `dev` (integration), plus one branch per person: `sw`, `iot`, `exh`.
- People commit only to their own branch. Divya merges into `dev` after the weekly integration test, and into `main` only at a gate.
- Tag every gate: `v0.1-first-light`, `v0.3-closed-loop`, `v0.4-benchmark`, `v0.5-agents`, `v0.6-final`, `v1.0-exhibition`.
- If a teammate is new to Git, use the fallback: they save firmware in the shared drive with date and version in the folder name, and Divya copies it into the repo.

### 1.5 Change control for the contract
The contract is the one thing that breaks the whole system when changed carelessly.
1. Anyone proposes a change in the chat with: what, why, and which side must change.
2. The Software Lead decides within one day.
3. If accepted, bump the contract version (`v1.1`), update the schemas and the node registry, and post the diff.
4. Both sides confirm "updated and tested" before the change counts.
5. Firmware that does not match the live contract version must not be used on the final rig.

---

## 2. Master timeline

The full plan runs about 16 weeks at 8 to 10 hours per week per person. The exhibition date decides how much of it you can use, so Section 2.3 gives shorter versions. **Week 1 means the week you start, not a calendar week.**

### 2.1 Milestones
| ID | Milestone | Done when | Version |
|---|---|---|---|
| M0 | Kickoff and freeze | Contract v1.0 frozen, parts ordered, repo and board ready | n/a |
| M1 | First light | One real node publishes, laptop stores it, dashboard shows it live | V1 |
| M2 | Four farms live | 4 farm nodes plus reservoir node live; urgency list updates | V2 |
| M3 | Closed loop | Allocator and safety layer water the right farm automatically; drought mode rations | V3 (minimum exhibition-ready) |
| M4 | Evidence | Forecaster running; benchmark graph versus a timer for 3 scenarios | V4 |
| M5 | Agent team | Explainer, approvals queue, crop and soil advice working | V5 |
| M6 | Domain swap | Second scenario pack loads live with no code change | V6 |
| M7 | Feature freeze | Only bug fixes from here | n/a |
| M8 | Exhibition ready | Three dress rehearsals done, backups made, everything packed | n/a |

### 2.2 Week-by-week plan (full schedule)
| Wk | Software Lead (Divya) | IoT Lead | Exhibition Lead | Gate |
|---|---|---|---|---|
| 1 | S-01 to S-03: environment, repo, broker, contract schemas, simulator skeleton | H-01 to H-02: order parts, bench-test boards, join Wi-Fi | E-01 to E-02: audience and story one-pager, name and branding | I-0 contract frozen (M0) |
| 2 | S-04 to S-07: ingest, SQLite, REST and WebSocket, dashboard shell | H-03 to H-05: first farm node publishing raw JSON | E-03 to E-04: dashboard wireframe feedback, model layout sketch | I-1 first light (M1) |
| 3 | S-08 to S-09: calibration, cleaning, quality flags, charts | H-06 to H-08: all farm nodes and reservoir node bench-tested | E-05: poster v0 | |
| 4 | S-10 to S-13: urgency, allocator v1, actuation and acks | H-09 to H-10: relay, pump, command handling, failsafe | E-06: model materials list and sourcing | I-2 four farms live (M2) |
| 5 | S-14 to S-15: safety layer, drought mode, manual override | H-11 to H-12: calibration campaign, assemble the table model | E-07: demo script v1 | |
| 6 | End-to-end closed-loop tests and fixes | H-13: 24-hour soak test 1 | E-08: documentation skeleton | **I-3 closed loop (M3)** |
| 7 | S-16 to S-18: synthetic data generator, forecaster v1, evaluation | H-14: fault injection tests, enclosures, cable management | E-09: poster v1, stand layout | |
| 8 | S-19 to S-21: Open-Meteo, reservoir forecast, benchmark harness | H-15: reservoir level calibration, labels | E-10: Q and A drilling v1 | |
| 9 | Benchmark runs, graphs, benchmark page | H-16: spare kit, soak test 2 | E-11: benchmark visuals into poster | **I-4 evidence (M4)** |
| 10 | S-22 to S-24: agent graph, LLM explainer, grounding validator | H-17: support hardware-in-the-loop runs | E-12: internal dry run 1 | |
| 11 | S-25 to S-27: approvals, crop knowledge base, soil, climate and crop agents | H-18: optional second domain wiring | E-13: report and abstract draft | |
| 12 | S-28: Nepali interface, polish, explanation quality | H-19: transport-proofing | E-14: dry run 2 with outsiders | **I-5 agents (M5)** |
| 13 | S-29 to S-30: scenario packs, live domain swap | H-20: second domain hardware | E-15: backup demo video | **I-6 domain swap (M6)** |
| 14 | S-31 to S-32: hardening, one-command start, backups | H-21: final calibration | E-16: final poster print | **I-7 freeze (M7)** |
| 15 | Bug fixes only, rehearsals | H-22: pack kit, final soak | E-17: three dress rehearsals | **I-8 ready (M8)** |
| 16 | Buffer, or satellite bonus S-33 | Buffer | Buffer, exhibition | |

### 2.3 Scope by available time
Pick the column that matches the weeks left before the exhibition.

| Item | 2 weeks (hero path) | 4 weeks | 6 weeks | 10 to 16 weeks |
|---|---|---|---|---|
| Hardware | 2 farms plus reservoir (Option C) | Option C or B with 4 farms | Option B | Option A or B, optional second domain |
| Software | Contract, ingest, minimal dashboard, urgency, allocator, safety, actuation | Adds drought mode, simple drying-rate forecast, benchmark versus timer in simulator | Adds template explanations, benchmark on hardware | Adds ML forecaster, LLM explainer, approvals, crop and soil agents, domain swap |
| ML | Simple exponential drying estimate, no training | Online drying-rate model | Ridge regression forecaster | Full forecaster and evaluation plot |
| LLM | None | None | Optional explainer with template fallback | Explainer with grounding check, Nepali |
| Exhibition | Poster, 3-minute script, backup video | Poster, 5-minute script, Q and A sheet | Full set plus two rehearsals | Full set plus three rehearsals and report |
| Cut first | Everything marked V4 and above | V5 and above | V6 and above | Satellite bonus |

#### The 2-week hero path, day by day
| Days | Software | IoT | Exhibition |
|---|---|---|---|
| 1 to 2 | Contract, repo, broker, simulator, ingest, SQLite | Parts in hand, bench-test boards and sensors | Story, name, poster outline |
| 3 to 4 | REST, WebSocket, minimal dashboard (cards and one chart) | Farm node firmware publishing raw JSON | Dashboard feedback, model layout sketch |
| 5 to 6 | Urgency, allocator, safety, actuation and acks | Relay and pump with timed failsafe, calibration of 2 moisture sensors | Demo script v1, start building model visuals |
| 7 to 8 | Drought mode, override, kill switch | Reservoir node, level calibration | Poster v1 |
| 9 to 10 | Simulator scenarios, benchmark versus timer, benchmark page | Assemble table model, soak test | Q and A sheet, rehearsal 1 |
| 11 to 12 | Fix, polish, one-command start | Fault injection, spare kit | Backup video, poster print |
| 13 to 14 | Freeze, rehearse | Pack | Rehearsals 2 and 3 |

---

## 3. The shared contract (version 1.0)

This section is the single source of truth between software and hardware. Copy it into `contract/CONTRACT_v1.md` in week 1 and freeze it at gate I-0.

> **Note on a change from the blueprint.** The blueprint showed one metric per message. For implementation the contract uses **one telemetry message per node per cycle** carrying several metrics. It is simpler for firmware and cheaper on Wi-Fi.

### 3.1 Principles
- Nodes send **raw sensor values**. The backend applies calibration, so recalibrating never needs reflashing.
- Nodes never decide anything about water. They sense, report and obey timed commands.
- The backend stamps time on receipt. Nodes do not need a clock. They send a sequence number and uptime.
- Every message carries `"v":1` (contract version).

### 3.2 Node registry
| node_id | Type | Sensors | Actuators | Telemetry every |
|---|---|---|---|---|
| farm_a | farm | soil moisture, soil temp, DHT22 | pump_a | 10 s |
| farm_b | farm | soil moisture, soil temp, DHT22 | pump_b | 10 s |
| farm_c | farm | soil moisture, soil temp, DHT22 | pump_c | 10 s |
| farm_d | farm | soil moisture, soil temp, DHT22 | pump_d | 10 s |
| reservoir | reservoir | ultrasonic distance, light, rain | none | 5 s |

The registry sheet also records for each node: MAC address, assigned IP, firmware version, calibration date and the person who last touched it. Option C builds only use `farm_a`, `farm_b` and `reservoir`.

### 3.3 Topics
| Topic | Publisher | QoS and flags | Payload |
|---|---|---|---|
| `samanvay/irrigation/<node_id>/telemetry` | node | QoS 0 | Section 3.4 |
| `samanvay/irrigation/<node_id>/status` | node | QoS 1, retained, last will | online or offline |
| `samanvay/irrigation/<node_id>/cmd` | core | QoS 1 | Section 3.5 |
| `samanvay/irrigation/<node_id>/ack` | node | QoS 1 | Section 3.5 |
| `samanvay/system/heartbeat` | core | QoS 0 | every 5 s |

### 3.4 Telemetry payloads
Farm node:
```json
{"v":1,"node_id":"farm_a","seq":1042,"uptime_s":10420,
 "soil_raw":2310,"soil_temp_c":24.1,"air_temp_c":27.3,"humidity_pct":58.0,
 "pump_on":false,"rssi":-61,"fw":"1.0.0","err":[]}
```
Reservoir node:
```json
{"v":1,"node_id":"reservoir","seq":5120,"uptime_s":25600,
 "dist_cm":42.7,"lux":18500,"rain_raw":3980,"rssi":-58,"fw":"1.0.0","err":[]}
```
Rules:
- A failed sensor is sent as `null` and its name is added to `err`, for example `"err":["dht"]`. The node keeps running.
- `seq` increases by one per message and resets on reboot. The backend uses it to detect gaps and duplicates.
- Do not send calibrated percentages. Send raw ADC counts and the physical units listed above.

### 3.5 Command and acknowledgement
Command from core to node:
```json
{"v":1,"cmd_id":"c-000142","node_id":"farm_a","actuator":"pump","command":"on","duration_s":30}
```
- `command` is `on` or `off`. `on` must include `duration_s` between 1 and the node's `MAX_ON_S` (default 60).
- A new `on` while already on **replaces** the timer (it does not stack).
- `off` is always accepted immediately.

Acknowledgement from node to core:
```json
{"v":1,"cmd_id":"c-000142","node_id":"farm_a","state":"started","pump_on":true}
```
| state | Meaning |
|---|---|
| received | Parsed and valid (optional, sent first) |
| started | Actuator is on |
| done | Timer expired, or `off` executed; actuator is off |
| rejected | Not executed; includes `"reason"` |
| expired | Node turned itself off because of a failsafe |

Reject reasons: `bad_format`, `max_duration`, `lockout`, `unknown_actuator`.
Duplicate `cmd_id` already executed: reply with the earlier state, do not execute twice.

### 3.6 Status and heartbeat
- Status payload: `{"v":1,"state":"online","fw":"1.0.0","ip":"192.168.10.21"}`. The **last will** is `{"v":1,"state":"offline"}`, set at connect time so the broker publishes it if the node vanishes.
- Core heartbeat: `{"v":1,"seq":881}` every 5 s.
- **Failsafe:** if a node hears no heartbeat for 60 s it turns every actuator off, reports `expired` for any running command, keeps sensing and blinks its status LED in a distinct pattern. It resumes normal operation when heartbeats return.

### 3.7 Valid ranges (backend rejects values outside)
| Field | Range | Notes |
|---|---|---|
| soil_raw | 0 to 4095 | 12-bit ADC |
| soil_temp_c | -10 to 60 | |
| air_temp_c | -10 to 60 | |
| humidity_pct | 0 to 100 | |
| dist_cm | 20 to 400 | JSN-SR04T blind zone is about 20 cm |
| lux | 0 to 65535 | |
| rain_raw | 0 to 4095 | |

### 3.8 Network plan
- One dedicated 2.4 GHz router with a fixed SSID and WPA2 password. ESP32 boards do not support 5 GHz.
- The laptop gets a **DHCP reservation** (for example 192.168.10.10) so the broker address never changes. Nodes use the same router. Record all addresses in the registry.
- Broker credentials: one username and password per node, set in Mosquitto. Anonymous access off.
- The router needs no internet for the core system. Internet is only needed for the weather forecast and the optional cloud LLM, and both have fallbacks.

### 3.9 Contract acceptance test (gate I-0)
Two people run this together.
1. Software publishes a fake telemetry message with the simulator. The dashboard shows it.
2. IoT publishes a hand-made message from a laptop tool (MQTT Explorer or mosquitto_pub). The backend accepts it and the dashboard shows it.
3. Software sends a command. IoT's test node prints it, acks it and turns an LED on for the duration.
4. Software stops the heartbeat. The test node turns the LED off within about 60 s and reports `expired`.
5. Both sides agree in writing: "Contract v1.0 frozen."

---
## 4. Software Lead plan (Divya)

You own all the code except firmware: broker setup, backend, APIs, simulator, ML, allocator, safety layer, agents, dashboard, benchmarks, scripts. You write the code with AI tools, so your real job is **design, prompts, reviewing, testing and integration**. Section 4.9 has a prompt pack you can paste into your coding tools.

### 4.1 Environment
| Tool | Version | Purpose |
|---|---|---|
| Python | 3.11 or newer | Backend, simulator, ML |
| Node.js | 20 LTS | Dashboard |
| Eclipse Mosquitto | 2.x | MQTT broker |
| Git | any | Version control |
| Ollama | optional | Local LLM for explanations |
| MQTT Explorer | any | Inspect topics while debugging |
| SQLite browser | optional | Inspect the database |

Python packages: `fastapi`, `uvicorn[standard]`, `paho-mqtt`, `pydantic`, `sqlalchemy`, `numpy`, `pandas`, `scikit-learn`, `statsmodels`, `scipy`, `httpx`, `pyyaml`, `langgraph`, `orjson`, `matplotlib`, `pytest`, `ruff`.
Dashboard packages: Next.js (App Router), TypeScript, Tailwind CSS, Recharts, Zustand, a small i18n helper (plain JSON files are enough), a web app manifest and service worker for installability.

### 4.2 Code layout
```text
backend/app/
  main.py            FastAPI app, startup and shutdown, router wiring
  config.py          settings from .env and the active scenario pack
  db.py              engine, sessions, create tables
  models.py          SQLAlchemy tables
  schemas.py         Pydantic models matching the contract
  mqtt_bridge.py     connect, subscribe, publish, heartbeat thread
  ingest.py          validate, calibrate, clean, quality flags
  state.py           in-memory world state (latest values per node)
  engine/            urgency.py, allocator.py, safety.py, policy.py, loop.py, actuation.py
  forecast/          features.py, models.py, train.py, serve.py, weather.py
  agents/            graph.py, irrigation.py, climate.py, crop.py, soil.py, explainer.py, validator.py
  api/               routes_state.py, routes_control.py, routes_advice.py, routes_bench.py, routes_config.py, ws.py
backend/tests/       unit and scenario tests
sim/                 simulator.py, drying_model.py, faults.py, scenarios/*.yaml, bench.py
packs/               irrigation.yaml, power.yaml, crops.json
dashboard/           Next.js app
scripts/             start.sh, stop.sh, demo.sh, backup.sh (and .bat equivalents if on Windows)
```

### 4.3 Mosquitto configuration
```text
listener 1883
allow_anonymous false
password_file /etc/mosquitto/passwd
persistence true
persistence_location /var/lib/mosquitto/
log_type error
log_type warning
```
Create users with `mosquitto_passwd`: `core`, `sim`, `farm_a`, `farm_b`, `farm_c`, `farm_d`, `reservoir`. Optional ACL file: each node may publish only to its own `telemetry`, `status` and `ack` topics and subscribe only to its own `cmd` and the heartbeat. Windows users can run Mosquitto as a service; use forward slashes in paths.

### 4.4 Database schema
```sql
CREATE TABLE readings (
  id INTEGER PRIMARY KEY, ts REAL NOT NULL, node_id TEXT NOT NULL,
  metric TEXT NOT NULL, raw REAL, value REAL, unit TEXT, quality TEXT NOT NULL DEFAULT 'ok'
);
CREATE INDEX idx_readings_node_metric_ts ON readings(node_id, metric, ts);

CREATE TABLE node_status (
  node_id TEXT PRIMARY KEY, state TEXT, last_seen REAL, fw TEXT, ip TEXT, rssi INTEGER, last_seq INTEGER
);

CREATE TABLE commands (
  cmd_id TEXT PRIMARY KEY, ts REAL, node_id TEXT, actuator TEXT, command TEXT,
  duration_s INTEGER, source TEXT, cycle_id TEXT, state TEXT, reason TEXT, updated REAL
);

CREATE TABLE decisions (
  cycle_id TEXT PRIMARY KEY, ts REAL, mode TEXT, inputs_json TEXT, scores_json TEXT,
  allocation_json TEXT, safety_json TEXT, explanation TEXT, explanation_source TEXT
);

CREATE TABLE advice (
  id INTEGER PRIMARY KEY, ts REAL, agent TEXT, farm TEXT, title TEXT, body TEXT,
  confidence TEXT, status TEXT DEFAULT 'pending', decided_ts REAL
);

CREATE TABLE alerts (
  id INTEGER PRIMARY KEY, ts REAL, level TEXT, source TEXT, message TEXT, cleared INTEGER DEFAULT 0
);

CREATE TABLE calibration (
  node_id TEXT PRIMARY KEY, json TEXT, updated REAL
);

CREATE TABLE bench_runs (
  id INTEGER PRIMARY KEY, ts REAL, scenario TEXT, policy TEXT, seed INTEGER, metrics_json TEXT, series_json TEXT
);

CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT);
```
Keep `readings` pruned: store cleaned values every 10 s and drop raw rows older than 7 days (a small cron-like task at startup).

### 4.5 API specification
All responses are JSON. Errors use `{"error":"message","code":"..."}` with the right HTTP status.

| Method and path | Purpose | Notes |
|---|---|---|
| GET `/api/health` | Liveness, broker connected, db ok, active pack, mode | Used by the start script |
| GET `/api/state` | Full world snapshot | Nodes, reservoir, urgency list, forecasts, alerts, mode |
| GET `/api/nodes` | Node list with status and last seen | |
| GET `/api/readings` | History | Query: `node_id`, `metric`, `since`, `limit` |
| GET `/api/forecast` | Latest forecasts per farm and reservoir | Includes time to critical |
| GET `/api/decisions` | Recent decision cycles | Query: `limit` |
| GET `/api/decisions/{cycle_id}` | One cycle with full inputs, scores, allocation, safety result, explanation | Audit view |
| POST `/api/control/pump` | Manual pump command | Body: `node_id`, `action`, `duration_s`; passes the safety layer |
| POST `/api/control/kill` | Kill switch on or off | Locks all actuators and cancels running commands |
| POST `/api/control/mode` | `auto`, `manual` or `observe` | Observe means no commands are sent |
| GET `/api/advice` | Advice items | Query: `status` |
| POST `/api/advice/{id}/approve` and `/reject` | Decide advice | |
| GET and PUT `/api/calibration/{node_id}` | Read and write calibration JSON | |
| GET `/api/pack` and POST `/api/pack` | Active scenario pack and live swap | Body: `name` |
| POST `/api/sim/start` and `/stop` | Run or stop the simulator | Body: `scenario`, `speed` |
| POST `/api/sim/fault` | Inject a fault | Body: `type`, `node_id`, `duration_s` |
| POST `/api/bench/run` | Run a benchmark | Body: `scenario`, `policy`, `seed`, `speed` |
| GET `/api/bench/results` | All benchmark results and series | For the benchmark page |

WebSocket `/ws` pushes JSON events: `state_update` (every 2 s), `reading`, `decision`, `command`, `ack`, `advice_new`, `advice_update`, `alert`, `node_status`, `mode_change`, `pack_change`, `bench_progress`. The dashboard subscribes once and updates a Zustand store.

### 4.6 Phase 1: foundation (weeks 1 to 2)

#### S-01 Environment setup
- Install the tools in 4.1. Create a Python virtual environment and a `requirements.txt`. Scaffold the Next.js app.
- **Done when:** `uvicorn` starts a hello endpoint, Next.js shows a page, `mosquitto_pub` and `mosquitto_sub` exchange a message.

#### S-02 Repository, config and logging
- Create the layout in 4.2. Add `.env.example` (broker host, credentials, db path, LLM mode). Structured logging to console and a rotating file `logs/samanvay.log`.
- Every module logs one line on start and one line per decision cycle.
- **Done when:** a fresh clone starts with only `.env` filled in.

#### S-03 Broker, schemas and simulator skeleton
- Configure Mosquitto (4.3). Write Pydantic models for every contract message and generate JSON Schemas into `contract/schemas/`.
- Simulator skeleton: connect as `sim`, publish a valid telemetry message for each node every 10 s, answer `cmd` with `started` then `done`.
- **Done when:** contract acceptance test steps 1 and 3 pass (Section 3.9).

#### S-04 MQTT bridge, ingest and storage
- `mqtt_bridge.py`: connect with auto-reconnect, subscribe to `samanvay/irrigation/+/telemetry`, `status`, `ack`; publish heartbeat every 5 s in a background task.
- `ingest.py`: validate against the schema and ranges (3.7); on failure log and drop. Detect sequence gaps and duplicates. Stamp receive time.
- Write one row per metric to `readings`. Update `node_status` from status messages and from telemetry (last seen, rssi, fw).
- **Done when:** unplugging a node flips its status to offline within the last-will delay, and bad JSON never crashes the bridge.

#### S-05 World state and REST API
- `state.py` holds the latest cleaned value per metric per node, node status, latest decision and forecast.
- Implement `/api/health`, `/api/state`, `/api/nodes`, `/api/readings`.
- **Done when:** `/api/state` returns all nodes with values and ages in under 50 ms.

#### S-06 WebSocket feed
- Broadcast events (4.5). Debounce `state_update` to one per 2 s. Handle client disconnects without errors.
- **Done when:** two browser tabs receive the same live events.

#### S-07 Dashboard shell
- Next.js layout with sidebar or bottom tabs (mobile): Home, Farms, Charts, Agents, Advice, Control, Benchmark, Settings.
- Home: connection badge, reservoir gauge, four farm cards (moisture bar, temp, status colour), alerts strip.
- Zustand store fed by the WebSocket with auto-reconnect and a "reconnecting" banner. Installable web app manifest.
- **Done when:** the page updates live from the simulator and works on a phone browser on the same Wi-Fi.
- **Gate I-1 (first light):** IoT's first real node shows on the dashboard.

### 4.7 Phase 2: data quality, control and safety (weeks 3 to 6)

#### S-08 Calibration, cleaning and quality flags
- Calibration JSON per node (stored in `calibration`, editable in Settings):
```json
{"soil_dry_raw":3200,"soil_wet_raw":1300,"soil_temp_offset":0.0,"empty_cm":38.0,"full_cm":22.0}
```
- Moisture percent = clamp((dry_raw minus raw) divided by (dry_raw minus wet_raw) times 100, 0, 100). (Capacitive sensors read higher when drier.)
- Level percent = clamp((empty_cm minus dist_cm) divided by (empty_cm minus full_cm) times 100, 0, 100).
- Cleaning: median of the last 5 samples, then exponential smoothing with alpha 0.3. Reject spikes larger than 25 points in one step unless the next sample confirms. Mark quality: `ok`, `stale` (no update for 60 s), `out_of_range`, `stuck` (unchanged for 10 minutes while other farms changed), `gap`.
- **Done when:** unit tests cover each flag and a 3-point calibration check on real data is within 3 percentage points.

#### S-09 Charts, node status and alerts
- Charts page: moisture, soil temp, air temp, humidity per farm; reservoir level; time range selector (15 min, 1 h, 6 h, 24 h).
- Alert engine: node offline, stale data, stuck sensor, low reservoir, kill switch active, safety rule triggered. Alerts persist in `alerts` and show on Home.
- **Done when:** pulling a sensor wire raises an alert within 90 s.

#### S-10 Urgency scoring
- Implement the formula from the blueprint (Section 9.3) in `engine/urgency.py`, reading weights and thresholds from the active pack:
  U = 0.40 G + 0.30 R + 0.20 S + 0.10 H, halved when rain probability is above 60 percent and moisture is above wilt plus 10.
- Until the forecaster exists, estimate time to critical from the recent moisture slope (linear over the last 30 minutes). Document this as the fallback.
- **Done when:** the worked example in the blueprint is reproduced by a unit test (A 0.20, B 0.87, C 0.15, D 0.81 after rain adjustment).

#### S-11 Allocator v1
- Priority-greedy allocator in `engine/allocator.py`:
```text
budget = reservoir_litres - reserve_floor
for farm in farms sorted by adjusted urgency (descending):
    need   = max(0, (target - moisture) / pct_per_litre)
    grant  = min(need, budget, flow_lps * max_run_s)
    if grant >= min_dose_l and concurrent < max_concurrent:
        plan.append(farm, grant, seconds = grant / flow_lps); budget -= grant
```
- Farms above their target get nothing. Farms with stale or out-of-range data are skipped and an alert is raised.
- Output a plan object: per-farm litres, seconds, reason code (`critical`, `needed`, `rain_wait`, `no_budget`, `stale_data`, `above_target`).
- **Done when:** a 50 L tank scenario reproduces Figure 1 of the blueprint (A 5, B 25, C 0, D 20).

#### S-12 Actuation manager
- Turn plan items into `cmd` messages with unique `cmd_id`, store in `commands`, track acks, update state.
- Retry once if no `started` ack within 5 s, then mark failed and alert. If an ack never arrives for `done`, mark `expired` after duration plus 10 s and alert.
- Never send a new command to a farm whose last command is still in flight, except `off`.
- Control loop in `engine/loop.py`: every 10 s in auto mode: gather state, score, allocate, safety, actuate, store decision row.
- **Done when:** with the simulator, a dry farm gets a command, the simulated moisture rises, and the decision row is stored with inputs and outputs.

#### S-13 Simulator: full version
- **Drying model:** per farm every second, in percent units: `dm/dt = -k * (1 + 0.04 * (air_temp - 25)) * (m - m_min) + irrigation_gain * pump_on + rain_gain`. Typical `k` 0.04 to 0.12 per hour, `m_min` 15, irrigation gain from `flow_lps * pct_per_litre`. Add Gaussian sensor noise (0.5 to 1 point) and slow drift.
- **Tank model:** level drops by pumped litres; optional refill rate; optional rain refill event.
- **Weather model:** daily temperature curve with random heat waves and rain events.
- **Faults:** stuck sensor, spike, dropped node, Wi-Fi flapping, pump not responding, empty tank, slow drift.
- **Scenario files** (`sim/scenarios/*.yaml`): `normal_week`, `drought`, `heatwave`, `rain_forecast`, `sensor_failure`. Each lists duration, weather, refill, faults, initial moistures and seed.
- **Time acceleration:** speed 1x for demos, up to 60x for benchmarks (simulated clock drives the loop).
- **Done when:** the same seed produces the same run twice, and each fault shows the expected alert.

#### S-14 Safety layer
- `engine/safety.py` applies every rule to every command, from the engine, the manual API and the agents. Settings come from the pack.

| Rule | Check | Result on failure |
|---|---|---|
| S1 | Reservoir level at or above minimum (default 15 percent) | Block pump, alert |
| S2 | Run time at or below `max_run_s` (default 60) | Clamp |
| S3 | Soak interval since last watering of that farm at least 20 min | Block |
| S4 | Concurrent pumps at or below 2 | Queue or block |
| S5 | Moisture below saturation limit (85 percent) | Block |
| S6 | Data fresh and in range | Block automatic, allow manual with warning |
| S7 | Kill switch off | Block all |
| S8 | Node online with recent heartbeat acknowledgement | Block |

- Return a structured result with the rule that fired. Store it in the decision row.
- **Done when:** a parametrised test triggers each rule and the command is blocked or clamped correctly.

#### S-15 Drought mode, manual override and kill switch
- **Drought mode:** if the reservoir forecast shows it will hit the floor before the expected refill (or, before the forecaster exists, if level falls below 30 percent), raise the reserve floor and the critical-only policy: only farms below the critical threshold are watered. Announce the mode change.
- **Manual mode:** the loop keeps scoring but sends nothing; Control page buttons send single timed commands via the safety layer.
- **Kill switch:** big red button in the app; locks all actuators and sends `off` to every pump. A physical switch on the pump supply is the hardware equivalent (IoT task H-10).
- **Done when:** lowering the simulated tank triggers drought mode, the allocation changes, and the dashboard shows the mode.
- **Gate I-2 (four farms live)** and **Gate I-3 (closed loop, minimum exhibition-ready)** are run with IoT in weeks 4 and 6 (Section 7).

---
### 4.7 (continued) Phase 3: intelligence and evidence (weeks 7 to 9)

#### S-16 Synthetic dataset
- Use the full simulator (S-13) to generate at least 60 simulated days per farm with different seeds, weather and watering patterns. Export to `sim/data/synthetic_*.csv`.
- Compare against the real drying curves from IoT's calibration campaign (H-11). Adjust `k` and noise until the shapes match. Record how in `docs/evidence`.
- Every dataset file name starts with `synthetic_`, and the dashboard shows a "trained on simulated data" badge on the forecaster until real data replaces it.
- **Done when:** a notebook or script plots real versus simulated drying on one chart.

#### S-17 Forecaster v1
- **Targets:** moisture in 30 and 60 minutes; hours until critical moisture (time to critical, TTC).
- **Features:** smoothed moisture, slope over 15, 30 and 60 minutes, air temp, humidity, soil temp, hour of day (sine and cosine), minutes since last watering, rain probability for the next 6 hours.
- **Model ladder (build in this order, keep each as a fallback):**
  1. Exponential decay per farm: fit `ln(m - m_min)` against time over the last 2 hours, giving `k`.
  2. Ridge regression on the features above, one model per farm, refit every 30 minutes on the last 3 days of cleaned data.
  3. Gradient boosting (scikit-learn `HistGradientBoostingRegressor`) once at least a few days of data exist. Use it only if it beats ridge on validation.
- **TTC:** roll the prediction forward in 5-minute steps (assuming no watering) until moisture crosses the critical threshold.
- **Evaluation:** time-ordered split (never shuffle time series). Report mean absolute error and R squared against a persistence baseline (predict "same as now").
- **Done when:** on held-out synthetic data the best model has lower error than persistence, and `/api/forecast` returns TTC for every farm.

#### S-18 Forecast evaluation and dashboard overlays
- Charts page shows the forecast as a dashed line ahead of the moisture line, and a predicted-versus-actual plot with the error numbers.
- **Done when:** the plot and numbers are visible in the app and exported as a PNG for the poster.

#### S-19 Weather integration
- Call Open-Meteo hourly forecast: `https://api.open-meteo.com/v1/forecast?latitude=27.7172&longitude=85.3240&hourly=temperature_2m,precipitation_probability,precipitation&forecast_days=2&timezone=auto` (coordinates configurable; use the exhibition or farm location).
- Cache for 30 minutes. If the call fails, use the last cache, and if none exists use "no forecast" (rain probability 0) and show a small notice.
- **Done when:** unplugging the internet does not change anything except the notice.

#### S-20 Reservoir forecast
- Estimate net flow from the last hour (litres out by pumps plus any measured drop) and project when the level reaches the floor. Feed this into drought mode.
- **Done when:** in the drought scenario the app shows "empty in about X hours" and drought mode triggers earlier than the 30 percent fallback.

#### S-21 Benchmark harness and baselines
- Policies in `sim/bench.py`:
  - **Fixed timer:** every farm gets the same dose at fixed times.
  - **Equal split:** the available water is divided equally among farms below target.
  - **Threshold only:** any farm below the threshold waters first come first served.
  - **Samanvay:** full engine.
- All policies share the same tank, flow rates, pump limit and weather. Run each scenario with 5 seeds; report the mean and spread.
- Metrics: water used (L), crop-stress hours (below wilt or critical), Jain's fairness index, response time to critical, prediction error.
- Output JSON to `bench_runs`, PNG charts with matplotlib for the poster, and the same data to the dashboard.
- **Done when:** one command runs every scenario and policy and produces the comparison graphs, and a test confirms identical results for the same seed.
- **Gate I-4 (evidence):** at least one scenario is also run on the physical rig and compared with the simulator (Section 7).

### 4.7 (continued) Phase 4: agents and advice (weeks 10 to 12)

#### S-22 Agent graph (LangGraph)
- State object: `world`, `forecast`, `policy`, `proposals`, `plan`, `safety`, `explanation`, `advice`.
- Nodes in order: `observe`, `forecast`, `irrigation_agent`, `climate_agent`, `crop_agent`, `soil_agent`, `arbiter`, `safety`, `act`, `explain`, `log`.
- Every agent returns **structured JSON** from rules and models, never free text:
```json
{"agent":"irrigation","farm":"farm_b","request_l":25,"urgency":0.87,"codes":["critical","ttc_2h"]}
```
- The arbiter node is the deterministic allocator from S-11. Climate, crop and soil agents produce **advice items**, not commands.
- **Done when:** the graph runs end to end with the LLM turned off, and produces the same plan as the S-12 loop.

#### S-23 LLM explainer with template fallback
- Input: the decision JSON (scores, plan, reasons, mode, safety results). Output: a short JSON `{"summary":"...","farms":{"farm_b":"..."}}`.
- Prompt rules: use only numbers present in the input; do not invent actions; two sentences per farm at most; plain English, or Nepali when the language setting is Nepali.
- Providers: local through Ollama (default) or the Claude API (optional). Timeout 3 s. Cache by a hash of the decision so repeated cycles do not re-query.
- **Template fallback** (always available): for example "{farm} is about {ttc} h from critical and the reservoir is at {level}%, so it receives {litres} L now."
- Store `explanation_source` as `llm` or `template`.
- **Done when:** with the LLM stopped, the dashboard still shows template explanations with no errors.

#### S-24 Grounding validator
- Extract every number from the explanation and check it against the decision data (tolerance of rounding). Check farm names mentioned exist, and that any "waters" or "waits" claim matches the plan.
- On failure use the template and log `explanation_rejected`.
- **Done when:** a test feeds a deliberately wrong explanation and the validator rejects it.

#### S-25 Approvals queue
- Advice lifecycle: `pending`, `approved`, `rejected`, `expired` (after 24 hours). Approving does not execute anything automatically; it records the decision and shows a checklist for the farmer. (Only irrigation commands are automatic.)
- Dashboard Advice page: cards with agent, farm, text, confidence (`low`, `medium`), approve and reject buttons, history list.
- **Done when:** advice appears live, status changes persist, and the audit trail shows who decided and when.

#### S-26 Crop knowledge base, crop planner and climate agent
- `packs/crops.json` (placeholder values; the Exhibition Lead and IoT Lead verify against local agricultural extension guidance before the exhibition):
```json
{"tomato":{"temp_c":[18,27],"max_temp_c":35,"moisture_target":60,"wilt":25,"sensitivity":0.8,
 "sow_months":[2,3,8],"stages":[{"name":"seedling","days":[0,25]},{"name":"vegetative","days":[25,60]},
 {"name":"fruiting","days":[60,120]}],"notes":"Avoid waterlogging; mulch to reduce evaporation."}}
```
- **Climate agent rules:** heat stress alert when air temp exceeds the crop's `max_temp_c` for 2 hours; cold alert below the lower bound; high humidity plus warm temperature raises a fungal-risk note.
- **Crop planner rules:** suggest crops whose sowing month matches and whose temperature range fits the current and forecast temperature; rank by fit; always label as suggestion.
- **Done when:** changing the simulated temperature produces the expected alerts and suggestions.

#### S-27 Soil advisor
- Inputs: crop and stage, days since last feeding, heavy rain in the last 3 days (leaching risk), optional soil-test entry (pH and a free-text note typed in the app).
- Example outputs: "Possible nitrogen top-dress due (vegetative stage, 21 days since last feed). Estimate only: verify with a soil test." If a pH entry is below the crop range: "Soil may be too acidic for this crop; check local liming advice."
- No NPK sensor is used. Confidence is never above `medium`.
- **Done when:** each rule has a unit test and every advice string contains the estimate wording.

#### S-28 Nepali interface, farm map and polish
- i18n JSON for English and Nepali; language switch in Settings. Use a Devanagari-capable font (for example Noto Sans Devanagari). Explanations and advice are generated or templated in the selected language.
- **Farm map:** SVG with four plots coloured by moisture, a pipe to the tank, animated water flow when a pump is on, urgency number on each plot, click for details.
- **Agent stream:** live list of decisions with a typewriter effect and a "why" expander that shows inputs, scores and safety results.
- Accessibility: contrast, large touch targets, readable on a phone.
- **Done when:** a non-technical person can read the Home page and say what is happening within 10 seconds.
- **Gate I-5 (agents)** at the end of week 12.

### 4.7 (continued) Phase 5: domain swap, hardening, delivery (weeks 13 to 16)

#### S-29 Scenario pack format and loader
`packs/irrigation.yaml`:
```yaml
domain: irrigation
labels: {resource: Reservoir, consumer: Farm, unit: L, action: Water}
resource: {id: reservoir, unit: litres, capacity: 50, reserve_floor: 5, min_level_pct: 15}
consumers:
  - {id: farm_a, label: Farm A, target: 60, critical: 25, wilt: 25, sensitivity: 0.5, pct_per_litre: 2.0}
  - {id: farm_b, label: Farm B, target: 60, critical: 25, wilt: 25, sensitivity: 0.8, pct_per_litre: 2.0}
actuators:
  - {id: pump_a, node: farm_a, type: relay, max_on_s: 60, flow_lps: 0.06}
policy:
  weights: {gap: 0.40, ttc: 0.30, sens: 0.20, wait: 0.10}
  rain_discount: {probability: 60, factor: 0.5, margin: 10}
  safety: {soak_min: 20, max_concurrent: 2, saturation_pct: 85}
```
- The loader validates the file, builds the consumer, resource and actuator objects, and the dashboard reads every label from `labels`, so no screen mentions water except through the pack.
- **Done when:** the engine contains no hard-coded word "farm" or "pump" in logic, only in labels and pack files (a grep test).

#### S-30 Second pack and live domain swap
- Build `packs/power.yaml` (battery or inverter shared by rooms: resource in watt-hours that only drains, instant dynamics, consumers are rooms with a comfort priority, actuators are relays). The simulator publishes matching telemetry in the same contract with `domain: power`.
- Swap procedure behind `POST /api/pack`: pause the loop, unload consumers, load the new pack, restart the matching simulator, broadcast `pack_change`, resume.
- Dashboard re-labels itself and the farm map becomes a generic resource map.
- **Done when:** the swap takes under 5 seconds with no restart, and is repeatable ten times in a row.
- **Gate I-6 (domain swap).**

#### S-31 Hardening
- Rebuild state from the database on restart; resume heartbeats within 10 seconds.
- Wrap every loop iteration in an exception boundary; one failure never stops the loop.
- Log rotation, database backup at start and every hour, a `GET /api/health` that checks broker, database, loop age and LLM.
- Disable laptop sleep and screen lock; set the timezone; plug into power; close other heavy programs.
- **Done when:** killing the backend process mid-run and restarting returns to normal within 30 seconds with no duplicate commands.

#### S-32 One-command start and demo modes
- `scripts/start` launches Mosquitto check, backend, dashboard and (optionally) the simulator, and opens the dashboard. `scripts/stop` shuts down cleanly (send `off` to all pumps first).
- Modes through `.env`: `HARDWARE=real` or `sim` or `mixed` (real farms A and B, simulated C and D); `LLM=ollama` or `claude` or `off`.
- **Plan B switch:** one command flips to full simulation if hardware misbehaves at the venue.
- Kiosk: open the dashboard in a full-screen app window on the second display or tablet.
- **Done when:** a teammate can start the whole system from a cold laptop with one command and a one-page checklist.
- **Gate I-7 (feature freeze).**

#### S-33 Bonus: satellite layer (only if all gates are passed)
- Register for Google Earth Engine (free for non-commercial use). Pick a real nearby field polygon. Compute NDVI (about 10 m), and NDMI and NDRE (about 20 m) from Sentinel-2 for the last 30 days, skipping cloudy scenes.
- Store the latest index maps and a small time series. A satellite agent adds field-level observations to the advice queue ("part of the field shows lower vegetation vigor; verify on the ground").
- Always state the limits: pixel size, clouds, indices show possible stress and not an exact nutrient diagnosis.
- **Done when:** the map overlay and one advice item appear in the app for a real field.

### 4.8 Dashboard page specification
| Page | Components | Data source |
|---|---|---|
| Home | Connection badge, mode badge, reservoir gauge with forecast "empty in X h", four farm cards, "what to do next" list, alert strip | `state_update`, `/api/state` |
| Farms (map) | SVG map, flow animation, per-farm detail drawer with urgency breakdown | `state_update`, `/api/decisions` |
| Charts | Moisture, temperatures, humidity, level, forecast overlays, range selector | `/api/readings`, `/api/forecast` |
| Agents | Live decision stream, "why" expander, template or LLM badge | `decision`, `/api/decisions/{id}` |
| Advice | Pending, approved, rejected lists, approve and reject | `/api/advice` |
| Control | Mode selector, manual pump buttons with duration, kill switch, simulator and fault controls (hidden behind a toggle on the public screen) | `/api/control/*`, `/api/sim/*` |
| Benchmark | Bar charts per scenario and metric, run button, seed selector, predicted-versus-actual plot | `/api/bench/*` |
| Settings | Calibration editor, thresholds, crop selection, language, pack selector | `/api/calibration`, `/api/pack` |

Design rules: dark and light themes, one accent colour (water blue) and one warning colour (soil amber), large numbers, no jargon on Home, a visible "simulated" label whenever any node is simulated.

### 4.9 AI coding prompt pack
Paste the shared context first, then one prompt. Always attach the contract (Section 3) and the relevant schema. Ask for tests with every module and review the tests before the code.

**Shared context (paste once per session):** "You are helping build Samanvay, a multi-agent coordination engine demonstrated on farm irrigation. Stack: Python 3.11, FastAPI, paho-mqtt, SQLite with SQLAlchemy, Next.js with TypeScript. All hardware talks MQTT using the attached contract v1.0. Write clear, small functions with type hints and pytest tests. Never let a language model make control decisions. Every actuator command has a duration. Ask me before changing any contract field."

| # | Task | Prompt body | Acceptance |
|---|---|---|---|
| P1 | Schemas | "Create Pydantic models and JSON Schemas for telemetry (farm and reservoir), cmd, ack, status and heartbeat exactly as in the contract, with range validators." | Valid and invalid examples tested |
| P2 | MQTT bridge | "Write mqtt_bridge.py with auto-reconnect, subscriptions, a publish helper with QoS options, and a heartbeat task every 5 s. Expose async callbacks to ingest." | Survives broker restart |
| P3 | Ingest and cleaning | "Write ingest.py: validate, calibrate using a calibration dict, median-of-5 plus EMA smoothing, spike rejection, quality flags (ok, stale, out_of_range, stuck, gap)." | Tests per flag |
| P4 | Simulator | "Write the simulator with the drying model, tank model, weather curve, faults and scenario YAML, deterministic by seed, with a time-speed factor." | Same seed gives same output |
| P5 | Urgency and allocator | "Implement urgency scoring and the priority-greedy allocator with the formulas and example numbers provided. Include the 50 L example as a test." | Example reproduced |
| P6 | Safety layer | "Implement rules S1 to S8 as pure functions returning allow, clamp or block with a reason. Add parametrised tests for every rule." | All rules covered |
| P7 | Actuation manager | "Track commands through received, started, done, rejected and expired, with one retry, in-flight protection and idempotent cmd_id." | Fault tests pass |
| P8 | Forecaster | "Implement the decay, ridge and gradient boosting ladder with time-ordered evaluation against a persistence baseline and a TTC function." | Beats persistence |
| P9 | Benchmark harness | "Implement four policies and five scenarios with seeded runs, metrics (water, stress hours, Jain index, response time) and matplotlib plus JSON output." | Reproducible |
| P10 | LangGraph agents | "Build the LangGraph graph with structured agent outputs and the deterministic arbiter. LLM only in the explain node." | Runs with LLM off |
| P11 | Explainer and validator | "Implement the explainer with Ollama and Claude providers, timeout, cache, template fallback and the grounding validator." | Wrong text rejected |
| P12 | Dashboard | "Build the Next.js dashboard pages from the specification with a Zustand store fed by WebSocket, auto-reconnect, theme, English and Nepali." | Works on phone |
| P13 | Pack loader | "Implement pack YAML validation and the live swap procedure. No domain words in engine logic." | Grep test passes |

### 4.10 Test plan
| Level | What | Pass criteria |
|---|---|---|
| Unit | Calibration, cleaning, quality flags, urgency, allocator, each safety rule, forecaster metrics, validator, pack loader | All green in under 60 s |
| Scenario | Five simulator scenarios times four policies | No safety violation; same seed gives same results |
| Contract | Every message shape against schemas; replay IoT's captured messages | No rejects |
| Fault | Broker restart, node drop, LLM down, internet down, duplicate commands, slow Wi-Fi | System degrades safely and recovers |
| Performance | Control loop time, WebSocket latency, dashboard load on phone | Loop under 200 ms, latency under 1 s, load under 3 s |
| Soak | 24 hours with simulator plus real nodes | No memory growth, no stuck states |

### 4.11 Software time budget (estimates)
| Phase | Tasks | Hours |
|---|---|---|
| Foundation (V1 and V2) | S-01 to S-09 | 30 |
| Control and safety (V3) | S-10 to S-15 | 20 |
| Intelligence and evidence (V4) | S-16 to S-21 | 20 |
| Agents and advice (V5) | S-22 to S-28 | 30 |
| Domain swap and hardening (V6) | S-29 to S-32 | 20 |
| Integration, rehearsal, buffer | Gates, bug fixing | 15 |
| **Total** | | **about 135** |
Bonus S-33 adds about 15. AI-written code speeds typing but integration and debugging dominate, so keep a 20 percent buffer.

---
## 5. IoT Lead plan

You own everything physical: parts, wiring, ESP32 firmware, calibration data, the table model, power and hardware reliability. You do not need to know how the AI works. You need to make the hardware **sense accurately, report in the contract format, and obey timed commands safely**. The Software Lead builds a simulator that behaves like your nodes, so neither of you waits for the other.

### 5.1 What you deliver
| Deliverable | Description | Gate |
|---|---|---|
| Firmware | `farm_node` and `reservoir_node` sketches that follow contract v1.0 | I-1, I-2 |
| Wired nodes | 4 farm nodes and 1 reservoir node, labeled, tested | I-2 |
| Calibration sheet | Raw values for dry, wet and level points per node | I-2, I-3 |
| Table model | The physical rig with tank, pipes, pumps, trays | I-3 |
| Evidence | Photos of wiring, test logs, soak test results | every gate |
| Spare kit | Spare ESP32, sensors, relay, wires, tubing | I-8 |

### 5.2 Parts and procurement (task H-01)
Choose the budget option with the team (A, B or C from the blueprint). Buy all parts together and **buy spares**.

| Part | Qty (Option B) | Check on arrival |
|---|---|---|
| ESP32 DevKit (30 or 38 pin) | 5 plus 1 spare | Boots, shows up as a serial port, joins Wi-Fi |
| Capacitive soil moisture sensor v1.2 | 4 plus 1 spare | Reading changes between air and water |
| DS18B20 waterproof probe | 4 plus 1 spare | Reads a plausible room temperature |
| DHT22 | 2 plus 1 spare (one per farm pair is enough, use 4 if budget allows) | Temperature and humidity change when you breathe on it |
| JSN-SR04T waterproof ultrasonic with its control board | 1 plus 1 spare | Distance changes when you move a flat object 25 to 100 cm away |
| BH1750 light sensor | 1 | Reads a number in a lit room that drops when covered |
| Rain sensor module | 1 | Value changes when a drop touches the plate |
| 5 V mini submersible pump and silicone tubing | 4 plus 1 spare | Runs from a 5 V supply and moves water |
| 4-channel relay module (opto-isolated) | 1 to 2 | Clicks when the input is pulled low, LED changes |
| 5 V supply for pumps (about 3 A) | 1 | Output measures 5 V under load |
| USB power for ESP32s | per node | Stable, quality cables |
| Breadboards, jumper wires, resistors (1 kilo-ohm, 2 kilo-ohm, 4.7 kilo-ohm), diodes, heat shrink | assorted | |
| Router for the exhibition | 1 | 2.4 GHz network works |
| Trays or boxes, soil or sponge, tank, cardboard base, labels | as needed | |

Tools: multimeter, USB cables, small screwdriver set, wire stripper, soldering iron if you plan permanent joints, hot glue, zip ties. Buy from two shops if one is out of stock, and keep receipts for the budget sheet. **Record every part, price and date in the shared budget sheet.**

### 5.3 Wiring reference (verify against your board's pin diagram)
Use only **ADC1** pins (GPIO 32 to 39) for analog sensors; ADC2 pins misbehave while Wi-Fi is on.

**Farm node**
| Signal | ESP32 pin | Notes |
|---|---|---|
| Soil moisture AOUT | GPIO34 | Sensor VCC to 3.3 V, GND to GND |
| DS18B20 data | GPIO4 | 4.7 kilo-ohm pull-up between data and 3.3 V |
| DHT22 data | GPIO27 | 10 kilo-ohm pull-up if the module has none |
| Relay IN | GPIO26 | Most relay boards are active-low; confirm by test |
| Status LED | GPIO2 (on-board) | Patterns in 5.5 |

**Reservoir node**
| Signal | ESP32 pin | Notes |
|---|---|---|
| JSN-SR04T TRIG | GPIO5 | 5 V supply for the sensor board |
| JSN-SR04T ECHO | GPIO18 | **Through a divider**: ECHO to 1 kilo-ohm to GPIO18, GPIO18 to 2 kilo-ohm to GND, so 5 V becomes about 3.3 V |
| BH1750 SDA and SCL | GPIO21 and GPIO22 | 3.3 V |
| Rain sensor AO | GPIO35 | 3.3 V |

**Power rules**
- Pumps run from the separate 5 V supply through the relay. **Never power a pump from an ESP32 pin.**
- Connect the grounds of the ESP32 and the pump supply together.
- Add a flyback diode across each small DC pump (cathode to the positive side) to protect the relay contacts.
- Keep mains and water apart. Use a splash-proof box for electronics and route cables above the water line.
- Put a **physical switch** in the pump supply line. It is the hardware kill switch.

### 5.4 Phase 1: bench bring-up (weeks 1 to 3)

#### H-02 Board and network bring-up
1. Install the Arduino IDE (or PlatformIO) and the ESP32 board package. Install libraries: PubSubClient, ArduinoJson, DallasTemperature with OneWire, DHT sensor library, BH1750.
2. Flash the blink example, then a Wi-Fi example that joins the project router. Print the IP and signal strength.
3. Record each board's MAC address and assign names in the node registry.
- **Done when:** all boards join the router and show in the router's device list. Evidence: photo of the list and a serial log.

#### H-03 Single-sensor tests (one at a time)
For each sensor write a tiny sketch that prints a reading every second, and record a baseline in the evidence log.
- Moisture sensor in air, then in water, then in damp soil. Expect large differences. Note the raw numbers.
- DS18B20 in air and in your hand. DHT22 breathed on. Ultrasonic at 25, 50, 100 cm with a flat board. BH1750 covered and uncovered. Rain sensor dry and with a drop.
- **Done when:** every sensor shows believable, repeatable values and all findings are logged.

#### H-04 MQTT connection test
- Connect to the broker at the laptop's reserved IP using the node's username and password. Publish `{"v":1,"node_id":"test","seq":1}` to a test topic. Verify in MQTT Explorer or `mosquitto_sub`.
- Set the **last will** to the offline status message. Unplug the board and confirm the offline message appears.
- **Done when:** publish and last will both work and reconnect after the router is restarted.

#### H-05 First farm node publishing contract telemetry
Implement the farm node firmware (5.5). Publish the exact telemetry payload from Section 3.4 every 10 s.
- **Done when:** the dashboard shows the live values (Gate I-1). Evidence: screenshot of the dashboard beside the sensor.

### 5.5 Firmware specification

#### Structure
```text
firmware/
  common/            config.h (WIFI, MQTT, node_id, limits), mqtt_helpers, json_helpers, failsafe
  farm_node/         farm_node.ino
  reservoir_node/    reservoir_node.ino
```
`config.h` holds: `NODE_ID`, Wi-Fi name and password, broker IP, port, username, password, `TELEMETRY_MS` (10000 for farm, 5000 for reservoir), `MAX_ON_S` (60), `HEARTBEAT_TIMEOUT_S` (60), `FW_VERSION`.

#### Main loop behavior
1. **Boot:** init sensors and relay with the **relay off**, connect Wi-Fi, connect MQTT with last will, publish retained status `online`, subscribe to the node's `cmd` topic and the system heartbeat.
2. **Every telemetry interval:** read sensors with a 3-sample median for analog values, build the telemetry JSON (Section 3.4), publish, increment `seq`.
3. **On a command:** validate JSON and `cmd_id`; if `on`, check the duration and the lockout, switch the relay on, store `off_at = millis + duration`, publish `started`; if `off`, switch off, publish `done`. Reject with a reason if invalid. If the same `cmd_id` was already executed, repeat the earlier ack without acting.
4. **Every loop pass:** if `millis >= off_at` switch the relay off and publish `done`. If no heartbeat for `HEARTBEAT_TIMEOUT_S`, switch the relay off, publish `expired` once, and enter failsafe indication.
5. **Connection loss:** relay off immediately when Wi-Fi or MQTT drops during a run, keep trying to reconnect with back-off (1, 2, 5, 10 s), and resume sensing.
6. **Watchdog:** enable the ESP32 task watchdog so a hung loop reboots the board, with the relay defaulting to off at boot.

Never block the loop with long delays (use timers based on `millis()`).

#### Status LED patterns
| Pattern | Meaning |
|---|---|
| Slow blink | Connected, normal |
| Fast blink | Connecting to Wi-Fi or MQTT |
| Double blink | No heartbeat (failsafe) |
| Solid on | Pump running |
| Off | Powered but not running firmware |

#### Reservoir node differences
- Read the ultrasonic sensor with 5 readings, drop the highest and lowest, average the rest. Publish `dist_cm`, `lux`, `rain_raw`. No actuators. A sensor error is `null` plus a name in `err`.

#### Firmware quality checklist
- Relay off at boot, on Wi-Fi loss, on watchdog reboot and on failsafe.
- No hard-coded secrets in the sketch files committed to Git (use `config.h` copied from `config.example.h`).
- Version string printed at boot and in every telemetry message.
- Serial debug prints behind a `DEBUG` switch.

### 5.6 Phase 2: actuation and calibration (weeks 4 to 6)

#### H-06 to H-08 Replicate and verify all nodes
- Clone the farm firmware to the other farm nodes (change only `NODE_ID`). Build the reservoir node.
- **Done when:** all nodes publish for one hour without a missed interval beyond 30 s, and status flips offline when you unplug each one.

#### H-09 Relay and pump test (dry, then wet)
1. Test the relay with an LED or buzzer on the output first.
2. Connect the pump to the separate supply through the relay. Test with the pump in a cup of water, 5 s at a time.
3. Check the pump has the flyback diode and that the ESP32 does not reset when the pump starts (if it does, add a capacitor across the supply or improve the ground).
- **Done when:** ten start-stop cycles with no ESP32 resets.

#### H-10 Command handling and failsafe tests
Run these with the Software Lead using MQTT Explorer:
| Test | Expected |
|---|---|
| Send `on` for 10 s | Relay on, `started` ack, off after 10 s, `done` ack |
| Send `on` for 500 s | Rejected `max_duration` |
| Send the same `cmd_id` twice | Executed once |
| Send `off` during a run | Off at once, `done` ack |
| Stop the heartbeat for 70 s during a run | Off, `expired` ack, double-blink LED |
| Turn the router off during a run | Relay off immediately |
| Pull power and restore | Relay stays off at boot |
- Install the **physical kill switch** in the pump supply and test it.
- **Done when:** every row passes and is logged. Gate I-2 requires H-06 to H-10.

#### H-11 Calibration campaign
For **each farm tray** (sensor and soil in place), record:
1. `soil_dry_raw`: soil dried out (sun-dried or left to dry for a day), average of 20 readings.
2. `soil_wet_raw`: soil saturated (water until it drains), average of 20 readings.
3. A **drying curve**: saturate the soil, then log raw readings every minute for at least 6 hours (or overnight). This curve is used by the Software Lead to tune the simulator.
4. **Pump flow:** run each pump for 30 s into a measuring jug; litres divided by 30 gives `flow_lps`.
5. **Litres to percent:** add a known volume (for example 0.25 L) to a dry tray, wait 10 minutes, and note the moisture percent change; this gives `pct_per_litre`.
For the **reservoir**: record `dist_cm` for the empty and full tank, and at 25, 50 and 75 percent.
Record all numbers in the calibration sheet (template in Appendix B) and send the sheet to the Software Lead.
- **Done when:** the Software Lead enters the numbers and the dashboard moisture and level read correctly within 3 percentage points at two test points.

### 5.7 Phase 3: the table model, soak tests, faults (weeks 5 to 9)

#### H-12 Assemble the table model
Work with the Exhibition Lead's layout drawing (E-04).
- Base board with the tank at one end, a main pipe, four branches, one tray per farm. Label every farm, node and cable (A, B, C, D, R).
- Place sensors so they read the same soil each time (mark the insertion depth with tape).
- Route tubing so a leak cannot reach electronics. Add a drip tray under the tank and pumps.
- Mount ESP32 boxes above the water line. Use cable channels or zip ties so nothing dangles.
- Take **photos of every wiring box before closing it**; store them in `docs/hardware/`.
- **Done when:** the rig runs a one-hour test with no leaks and no loose wires.

#### H-13 Soak test 1 (24 hours)
- Run all nodes and the Software Lead's system for 24 hours with pumps in automatic mode on a small tank.
- Record: dropouts, reboots, sensor drift (compare to start), pump failures, leaks.
- **Done when:** no unexplained reboot, no failsafe stuck state, and all issues have fixes or notes. This is part of Gate I-3.

#### H-14 Fault injection tests
Perform, one at a time, and record the system's reaction with the Software Lead:
unplug a moisture sensor, short-circuit a DHT22 data line briefly (only if you have spares), pull a farm node's power, turn off the router for 2 minutes, drain the tank to the floor level, block a pump's inlet, cover the ultrasonic sensor.
- **Done when:** each fault leads to a safe state and a visible alert, never to a running pump with no timer.

#### H-15 to H-16 Spares, labels and second soak
- Build the spare kit (Section 5.9). Label every plug and port. Repeat the 24-hour soak after all changes.
- **Done when:** the second soak passes with no issues.

### 5.7b Optional second physical domain (weeks 11 to 13, if time allows)
Power-budget demo on the same ESP32s (H-18, H-20): LEDs or small fans as "rooms" on relay channels, a small battery or power bank as the "resource", an INA219 current sensor reading the draw. Publish the same contract with `domain: power`. Coordinate pins and topic names with the Software Lead before wiring. If time is short, skip this and let the simulator show the second domain.

### 5.8 Transport and venue readiness (weeks 12 to 15)
- **H-19 Transport-proofing:** secure the tank with a lid, drain it for travel, mount tubing so it cannot kink, put sensors in labeled bags, carry the model in a box with foam or cloth padding. Do a trial move across the building and re-test afterward.
- **H-21 Final calibration:** repeat the calibration in the final soil and place; update the sheet.
- **H-22 Pack and final soak:** run a last overnight test from the packed state. Pack per the checklist.

### 5.9 Spare kit and packing list
| Item | Qty |
|---|---|
| ESP32 boards, flashed with the same firmware and config | 2 |
| Moisture sensors, DS18B20, DHT22 | 1 each |
| Ultrasonic sensor with board | 1 |
| Relay module | 1 |
| Pump | 1 |
| Jumper wires, resistors, diodes, heat shrink | assorted |
| USB cables and chargers, extension board, power strip | 2 spare cables, 1 strip |
| Tubing, connectors, zip ties, tape, hot glue, towel, tray | assorted |
| Multimeter, screwdrivers, cutter | 1 set |
| Printed wiring photos and pin tables | 1 folder |
| Calibration sheet and node registry printout | 1 copy |
| Router and spare router cable | 1 |

### 5.10 Troubleshooting table
| Symptom | Likely cause | Fix |
|---|---|---|
| Board resets when the pump starts | Supply sag or shared ground problem | Separate supply, common ground, capacitor across supply |
| Moisture reading jumps around | Loose wire, long cable, poor soil contact | Short cables, push the sensor in firmly, average readings |
| Analog readings random while Wi-Fi is on | Used an ADC2 pin | Move to ADC1 (GPIO 32 to 39) |
| Ultrasonic reads zero or nothing | Echo level problem or too close to the water | Check divider, move sensor above the 20 cm blind zone |
| DHT22 returns NaN | Missing pull-up or reading too fast | Add resistor, read at most every 2 s |
| Node will not join Wi-Fi | 5 GHz network, wrong password, weak signal | Use the 2.4 GHz network, check config, move closer |
| Relay clicks but the pump does not run | Wrong wiring on NO and COM, or low supply | Use NO and COM, check supply voltage under load |
| Relay logic inverted | Active-low module | Invert the pin logic in `config.h` |
| Messages not received | Wrong broker IP or credentials | Check the registry, run `mosquitto_sub` on the laptop |

### 5.11 IoT checklist before each gate
- Firmware version matches the contract version and is recorded in the registry.
- Every node has a label, an IP in the registry and a calibration date.
- Relay is off at boot, on Wi-Fi loss, and when the heartbeat stops.
- Physical kill switch tested this week.
- Wiring photos are up to date.
- Spare kit is complete.

---
## 6. Exhibition and Design Lead plan

You own **project design refinement for the exhibition**: everything that decides how judges and visitors experience Samanvay. That means the story, the look of the model, the dashboard's clarity, the poster, the demo script, the answers to hard questions, the documents and the rehearsals. You do not write code or wire hardware, but you **test everything as a first-time visitor would** and your feedback shapes both other roles. A project that works but is not understood loses to one that is simple and clear.

### 6.1 What you deliver
| Deliverable | Description | Due |
|---|---|---|
| Story one-pager and 30-second pitch | The problem, the idea and the proof in plain words | Week 1 |
| Name, colors and logo | Visual identity for poster, dashboard and handout | Week 1 |
| Dashboard design feedback | Written list after each dashboard milestone | Weeks 2, 6, 9, 12 |
| Model layout drawing and materials list | How the physical rig looks and what it is built from | Weeks 2 to 4 |
| Poster (v0, v1, final) | Print-ready, with the benchmark graph | Weeks 3, 7, 14 |
| Demo script (3 and 5 minute) | With roles, timing and fallback lines | Weeks 5, 10 |
| Q and A bank | 30 likely questions with agreed answers | Weeks 8, 12 |
| Report, abstract and logbook | The written project documents | Weeks 6, 11, 14 |
| Backup demo video | Recorded run of the full demo | Week 13 |
| Rehearsal records | Notes, timings, fixes from every rehearsal | Weeks 10, 12, 15 |
| Stand plan and packing list | Layout, signage, props, checklist | Week 7, 14 |

### 6.2 Phase 1: story and identity (weeks 1 to 2)

#### E-01 Audience and story one-pager
1. List who will see the project: judges (technical and non-technical), students, teachers, parents. Find out the exhibition rules: poster size, table size, power outlets, time per judge, whether internet is available.
2. Write the **story in five beats**: (1) the problem: many farms, one shared source, not enough for everyone; (2) the idea: a manager that never sleeps and shares water by need; (3) the demo: dry one farm and watch it react; (4) the proof: our system versus a timer, measured; (5) the future: more domains, real farms.
3. Write the **30-second pitch** and test it on someone outside the team. If they cannot say it back in one sentence, simplify.
- **Done when:** a person with no technical background can explain the project back correctly after hearing the pitch once.

#### E-02 Name and branding
- Confirm the name (Samanvay is the working name) and write a one-line meaning: "coordination".
- Choose two colors: water blue and soil amber, with a dark neutral and a light neutral. Pick one readable font for the poster. Create a simple logo (name plus a small water drop and connected nodes icon).
- Share the color codes and logo with the Software Lead for the dashboard.
- **Done when:** a one-page brand sheet is in the shared drive.

#### E-03 Dashboard design feedback (repeat at each milestone)
Review the live dashboard as a visitor. Use this checklist and send the list to the Software Lead.
- Can you tell in 10 seconds what is happening on the Home screen?
- Can you read it from 2 meters away on the exhibition screen?
- Is there any jargon? Replace with plain words.
- Is every simulated number clearly labeled as simulated?
- Are colors readable (contrast) and consistent with the brand sheet?
- Does the "why" for each decision read like a human explanation?
- Is the demo path (dry a farm, watch, explanation) obvious without a guide?
- **Done when:** the Software Lead has acknowledged each point as fixed, deferred or declined with a reason.

#### E-04 Model layout sketch
- Draw the physical rig to scale on paper: base board size, tank position, pipe route, four trays, the laptop and screen, the poster, and where a visitor stands.
- Design the visitor interaction: a clear **"Try it" action** (for example, lift the sensor out of Farm C's soil, or press a labeled button on the screen to simulate a heatwave).
- Plan lighting so the model and the screen are both readable.
- Give the sketch to the IoT Lead for H-12 and agree on materials.
- **Done when:** the IoT Lead confirms the layout is buildable and the Software Lead confirms where the screen and laptop will sit.

### 6.3 Phase 2: build the exhibition materials (weeks 3 to 9)

#### E-05 and E-09 Poster
Structure (landscape or portrait as the exhibition requires, large readable text):
| Block | Content |
|---|---|
| Title strip | Samanvay, one-line description, team and school |
| The problem | One image, three short lines |
| The idea | The four concepts (resource, consumers, actuators, policy) as a simple diagram |
| How it works | The decision loop diagram in 10 steps or fewer |
| The rig | Labeled photo of the model |
| The proof | Benchmark graph: Samanvay versus timer (water used, crop-stress time) with a one-sentence takeaway |
| Beyond irrigation | The scenario pack table (water, power, cooling, Wi-Fi) |
| Roadmap | V1 to V7 on one line |
| Honesty box | What is real, what is simulated, what is estimated |
- Rules: no paragraph longer than three lines, headings readable from 2 meters, at most two fonts, same colors as the dashboard.
- v0 in week 3 (structure only), v1 in week 7 (with real photos), final in week 14 (with the benchmark graph and exact numbers). Print a test copy at least a week before the final print.
- **Done when:** three outsiders point to the same section when asked "where do I start reading?".

#### E-06 Model materials and sourcing
- Make the list with the IoT Lead: base board, trays, tank, tubing, labels, small signs ("Farm A" and so on), a legend card, a clear cover or tray for water safety, cable covers, a cloth or mat.
- Add costs to the shared budget sheet.
- **Done when:** all non-electronic materials are bought and the sheet is up to date.

#### E-07 Demo script
Write two versions with timings and who speaks.
| Time | Action | Say | Who |
|---|---|---|---|
| 0:00 | Hook | "Three farms, one lake, not enough water for all. Who gets it?" | Presenter |
| 0:30 | Show rig and app | "Each farm reports its soil. The tank reports its level." | Presenter |
| 1:00 | Healthy state | "All farms are fine, the app shows why." | Operator points at screen |
| 1:30 | Dry one tray | "Now Farm B gets dry." | Operator performs the "Try it" action |
| 2:15 | Agent reasoning | "The system just decided and explained why." | Presenter reads the explanation |
| 3:00 | Drought mode | "Now the tank is low. Watch it ration." | Operator lowers the level (simulated or real) |
| 3:45 | Benchmark | "Same drought, a simple timer versus Samanvay." | Presenter at the graph |
| 4:15 | Domain swap | "Same engine, different resource: a battery shared by rooms." | Operator swaps the pack |
| 4:45 | Close | "Today it shares water; the idea works wherever a limited resource must be shared." | Presenter |
- Add fallback lines for each step ("If the pump does not start, say: this is the safety layer protecting the pump, here is why").
- The 3-minute version drops the domain swap and shortens the benchmark.
- **Done when:** two people can deliver it in the time, with the operator and presenter roles swapped.

### 6.4 Phase 3: documents and drilling (weeks 6 to 12)

#### E-08 Documentation skeleton and E-13 report draft
Report structure (adapt to exhibition rules):
1. Title and abstract (150 words). 2. Problem and motivation. 3. Related work (existing smart irrigation and why this differs). 4. System design (contract, architecture, hardware, software). 5. Intelligence layer (forecasting, allocation, safety, explainer). 6. Experiments (benchmark method and results). 7. Practical feasibility and limitations. 8. Future work. 9. Team contributions. 10. Bibliography (add real sources). 11. Appendices (BOM, wiring, calibration, test logs).
- Keep a **logbook**: date, what was done, who, result, link to evidence. Update it every week from the evidence log.
- Include an honesty section: tools used, AI-assisted coding, simulated parts, estimates.
- **Done when:** a first draft exists by week 11 and a reader unfamiliar with the project can follow it.

#### E-10 Q and A drilling
Build the question bank with the Software Lead and IoT Lead. Start with the blueprint's 11 questions and add these.
| Question | Agreed answer (short) |
|---|---|
| What if the AI makes a mistake? | The AI never controls the pump. Models predict, a formula decides, safety rules can block, a human can override. |
| How do you know the prediction is good? | We compare predictions with actual values and with a simple "same as now" baseline; the error plot is on screen. |
| Did you train on real data? | Partly: our rig data plus simulated data. Simulated data is labeled. |
| Why not just use an app like existing smart irrigation? | Those usually control one site. We arbitrate a shared limited source across several. |
| Can farmers in hills use this? | Not with this prototype; a field version needs long-range radio, solar and rugged parts. We describe the path. |
| What is new here? | Multi-consumer arbitration under scarcity with forecasts and explanations, as a reusable engine. |
| Is the soil nutrient advice reliable? | It is an estimate from rules and history, always labeled, always needs approval and a soil test. |
| How much did it cost? | State the exact total from the budget sheet and the cheapest version. |
| What happens if Wi-Fi fails? | Pumps shut off by themselves after the timer; nodes fail safe. |
| Who built what? | Name each person's part honestly, including AI-assisted coding. |
- Drill: each person answers questions from another person's area. Record unclear answers and rewrite them.
- **Done when:** every team member can answer the top 15 questions in under 30 seconds each without notes.

### 6.5 Phase 4: rehearse and polish (weeks 9 to 15)

#### E-11 Benchmark visuals into the poster
Take the final graphs from the Software Lead (PNG). Add a plain sentence below each ("Samanvay used X percent less water and kept crops out of stress Y hours longer in the drought scenario"). Use the **real numbers**, whatever they are.

#### E-12, E-14, E-17 Rehearsals
| Rehearsal | Audience | Focus | Record |
|---|---|---|---|
| Internal dry run (week 10) | Team only | Timing, who says what, technical flow | Time per step, list of bugs |
| Outsider run (week 12) | Two people with no technical background | Clarity, jargon, the "explain it back" test | What they misunderstood |
| Dress rehearsals x3 (week 15) | Teachers or seniors, as judges | Full conditions: poster up, rig set up, screen on, questions asked | Timing, mistakes, hard questions |
- After each rehearsal: one page of fixes, owners and deadlines. Do not rehearse the same mistakes; fix, then rehearse again.

#### E-15 Backup demo video
- Record the full 5-minute demo from the packed-and-reassembled rig, with screen capture and a camera on the rig. Record a separate 60-second version.
- Save two copies (laptop and phone), and a version with captions.
- **Done when:** the video plays without internet on two devices.

#### E-16 Final poster print and handouts
- Print the poster with a margin for cutting; check colors on a test print. Print a one-page handout (what it is, the key result, the team, a short roadmap) and a small card with the pitch.
- Prepare name tags, a short script for the host who greets visitors, and a sign for the "Try it" action.

### 6.6 Stand plan and presentation roles
- **Layout:** poster behind the rig at eye level, rig on the table front center, screen on the right at an angle, laptop hidden or low, handouts in front, a small sign "Try it" at the interaction point.
- **Roles at the stand:** Presenter (speaks), Operator (touches the rig and app), Host (greets, manages the queue, hands out the one-pager, watches the clock). Rotate every hour and swap roles in rehearsal so anyone can cover.
- **Judge protocol:** greet, ask "Do you want the 1-minute or the 5-minute version?", give the pitch, invite them to try the interaction, answer questions honestly, thank them.

---

## 7. Integration plan and gates

The three roles meet at the gates. A gate is passed only when two people have run the test together and the evidence is logged.

### 7.1 Gate checklists
| Gate | Name | Tests that must pass | Run by |
|---|---|---|---|
| I-0 | Contract frozen | Section 3.9 steps 1 to 5 | Software and IoT |
| I-1 | First light | One real node publishes; dashboard updates live; Wi-Fi drop and router restart recover; screenshot and photo logged | Software and IoT |
| I-2 | Four farms live | 4 farms plus reservoir publish for 1 hour; urgency list matches a hand calculation; all H-10 command tests pass; calibration within 3 points at two test points | Software and IoT |
| I-3 | Closed loop (minimum exhibition-ready) | Dry tray is watered automatically within the expected time; each safety rule blocked once on purpose; kill switch works on hardware and in app; drought mode rations; 24-hour soak passes; a 3-minute demo runs end to end | All three |
| I-4 | Evidence | Forecaster beats the "same as now" baseline; benchmark graphs for 3 scenarios; one scenario also run on hardware and compared with simulation; graph is on the poster | All three |
| I-5 | Agents | Explanations appear with LLM on and off; validator rejects a wrong explanation; advice approvals work; Nepali switch works; non-technical tester understands Home | All three |
| I-6 | Domain swap | Second pack loads in under 5 seconds, ten times in a row, with no restart | Software and Exhibition |
| I-7 | Feature freeze | Release tag created; known-issues list written; backups of code, database and calibration made on two devices | All three |
| I-8 | Exhibition ready | Three dress rehearsals done; packing list signed; backup laptop runs the system; backup video plays; spare kit complete | All three |

### 7.2 Weekly integration session agenda (60 to 90 minutes)
1. Review last week's cards on the board (10 min).
2. Run the next gate's test as far as it can go (30 min).
3. Log defects with priority and owner (10 min).
4. Each person demos one thing (10 min).
5. Agree next week's three most important tasks per person (10 min).

### 7.3 Defect priorities
| Priority | Meaning | Action |
|---|---|---|
| P0 | Unsafe behavior (pump runs with no timer, kill switch fails) or demo-blocking | Stop everything and fix today |
| P1 | Wrong behavior (wrong decision, wrong number on screen) | Fix before the next gate |
| P2 | Cosmetic or minor | Fix if time allows; never during freeze unless trivial |

### 7.4 Versioning and backups
- Tag each gate in Git. Keep the firmware version in the registry and in every telemetry message.
- Back up the repository, database and calibration sheet to two places after every gate and every night in the last two weeks.
- The backup laptop clones the repo at each gate and runs the system once.

---

## 8. Exhibition readiness and show day

### 8.1 T-minus plan (E is the exhibition date)
| When | Actions |
|---|---|
| E minus 21 days | Gate I-6 passed (domain swap). Poster draft with real numbers. |
| E minus 14 days | **Feature freeze (I-7).** Only bug fixes. Report near final. |
| E minus 10 days | Poster printed. Handouts printed. Backup video recorded. |
| E minus 7 days | Dress rehearsal 1. Overnight soak test from the packed state. |
| E minus 5 days | Fix list from rehearsal 1 done. Backup laptop verified. |
| E minus 3 days | Dress rehearsal 2. Pack the rig and spare kit. |
| E minus 2 days | Final calibration check. Dress rehearsal 3. Charge and test everything. |
| E minus 1 day | Final packing check. Rest. Confirm transport and venue setup time. |

If you have fewer than 21 days left today, use the compressed schedules in Section 2.3 and keep these last-week steps unchanged.

### 8.2 Show-day setup checklist (arrive early)
1. Place the table, rig, poster and screen per the stand plan.
2. Power: plug in the power strip; connect pump supply and ESP32 power; **check the kill switch is off before power-on**.
3. Network: start the router; connect the laptop; confirm the broker address matches the reservation.
4. Start the system with one command; confirm the health page is green and all nodes are online.
5. Fill the tank; check the level reading; run a test watering cycle on one tray; check for leaks.
6. Confirm the dashboard on the exhibition screen and on a phone.
7. Confirm the LLM mode or switch to template mode if the venue has no internet.
8. Run the 1-minute demo once. Take a photo of the rig for the log.

### 8.3 Hourly checks during the show
- Tank level and water on the base; sensors still seated; battery or power strip warm; browser tab healthy; log file size; node status all online; spare water ready; rota for breaks.

### 8.4 Contingency plan
| Plan | Trigger | Action |
|---|---|---|
| A: full live | All nodes online | Normal demo |
| B: mixed | One or two nodes fail | Switch those farms to simulation; show the "simulated" label; continue the demo |
| C: full simulation | Hardware or venue power fails | Run the full simulator; explain honestly; use the backup video for the rig part |
| D: video and slides | Laptop fails | Switch to the backup laptop; if that fails, play the video on the phone and speak to the poster |
Emergency kit: spare laptop, charged phone with the video, printed poster copy of the wiring and gate checklist, tape, towel, spare router cable, the spare kit.

### 8.5 After the exhibition
Save all data and the final tag. Back up the evidence. Hold a 30-minute review: what worked, what did not, what judges asked. Write a one-page lessons document and decide whether to start the pilot path (V7).

---

## 9. Execution risks and mitigations
| Risk | Likelihood | Impact | Mitigation | Owner |
|---|---|---|---|---|
| Exhibition date is closer than the plan | High | High | Use Section 2.3 compressed scope; cut from the end | All |
| Parts delayed or faulty | High | High | Order early, buy spares, test on arrival; use the simulator meanwhile | IoT |
| Contract changes late | Medium | High | Freeze at I-0; change control | Software |
| Software tries to do too much | High | High | Gates; V3 is the minimum; agents only after V4 | Software |
| Hardware bugs found late | Medium | High | Soak tests in weeks 6 and 9; fault injection | IoT |
| Pump runs without a timer | Low | Very high | Timed commands, node failsafe, kill switch, tests H-10 and H-14 | IoT and Software |
| Wi-Fi unreliable at the venue | Medium | High | Own router; local broker; plan B and C | IoT |
| LLM unavailable or slow | Medium | Low | Template fallback; LLM off mode | Software |
| Story is too technical | Medium | High | Outsider rehearsals; the "explain it back" test | Exhibition |
| Poster or print errors | Medium | Medium | Test print; final print a week early | Exhibition |
| Team member unavailable | Medium | Medium | Everyone learns the demo roles; documentation in shared folder | All |
| Over-claiming | Medium | High | Honesty box; label simulated and estimated | All |

---

## Appendix A: Open decisions to settle this week
1. **Exhibition date** (sets the schedule in Section 2.3).
2. **Hardware option** A, B or C and the budget split.
3. **Exhibition rules:** poster size, table size, power outlets, internet, time per judge.
4. **LLM provider:** local Ollama or the Claude API, and the expected internet at the venue.
5. **Second domain:** physical or simulated-only.
6. **Who covers which stand role** (presenter, operator, host) and a backup for each.
7. **Which two or three crops** to include in the knowledge base.

## Appendix B: Calibration sheet template
| Node | Date | Person | Soil dry raw | Soil wet raw | Soil temp check | Flow (L per s) | Pct per litre | Empty cm | Full cm | Notes |
|---|---|---|---|---|---|---|---|---|---|---|
| farm_a | | | | | | | | | | |
| farm_b | | | | | | | | | | |
| farm_c | | | | | | | | | | |
| farm_d | | | | | | | | | | |
| reservoir | | | | | | n/a | n/a | | | |

## Appendix C: Evidence log template
| Date | Task ID | What was proven | Link to photo or log | Person |
|---|---|---|---|---|

## Appendix D: Daily check-in template
Each person answers in the chat: **Done yesterday:** ... **Doing today:** ... **Blocked by:** ... **Evidence added:** ...

## Appendix E: Gate sign-off template
Gate ID and name | Date | Tests run (list) | Result (pass or fail) | Evidence links | Defects raised | Signed by Software | Signed by IoT | Signed by Exhibition

## Appendix F: One-page cheat sheet for the final week
- Start: one command. Stop: one command (pumps off first).
- Safety: kill switch app and physical.
- Modes: real, mixed, sim; LLM: on or off.
- Backups: laptop, phone video, printed checklist.
- If anything looks wrong with water or power: **switch off the physical kill switch first, then ask questions.**