# S-14 Safety Configuration and Operations

## Active pack configuration

Safety thresholds are read from `packs/<active-pack>.yaml` by
`backend/app/safety_service.py:load_safety_config`. For irrigation
(`packs/irrigation.yaml`):

```yaml
resource:
  min_level_pct: 15              # S1 minimum calibrated reservoir level

policy:
  safety:
    max_command_duration_s: 60   # S2 pack maximum runtime
    soak_min: 20                 # S3 minimum minutes between waterings
    max_concurrent: 2            # S4 maximum simultaneous pumps
    saturation_pct: 85           # S5 soil-moisture saturation limit

actuators:
  - id: pump_a
    node: farm_a
    max_on_s: 60                 # S2 actuator limit
  - id: pump_b
    node: farm_b
    max_on_s: 60
```

Protocol v1.0 also caps ON runtime at 60 integer seconds. S2 uses the lowest of
the actuator, pack and protocol limits.

The pack content hash is recorded as the configuration version
(`sha256:<first 12 hex>`). Editing the pack changes the version recorded on new
evaluations.

## Fail-closed rules

- Missing pack file, unreadable YAML, non-mapping file, missing/non-numeric or
  non-finite values, invalid percentage range, negative soak, non-positive or
  non-integer concurrency, non-positive duration limit or actuator `max_on_s`,
  duplicate actuator node or malformed actuator entry marks the configuration
  invalid.
- Invalid configuration blocks ON commands. There are no hardcoded fallback
  thresholds.
- OFF commands do not require thresholds and remain representable as stop
  requests.
- Missing telemetry, calibration, quality, history, node health, kill-switch
  state or concurrency evidence fails closed for ON commands.

Do not overwrite pack values with test or illustrative values. The sample
numbers in documentation are configuration defaults, not verified physical
calibration data.

## Authoritative safety state (kill switch)

`SafetyService` accepts a `SafetyStateProvider`. If none is provided,
`UnknownSafetyStateProvider` returns `unknown`. Production wiring in
`backend/app/main.py` uses that fail-closed default, so ON commands block until a
trusted source exists. S-14 provides `StaticSafetyStateProvider` only for
bounded tests/simulation fixtures; there is no HTTP or UI path to change state.

S-15 will add operating modes and operator kill-switch management. If S-15
introduces a persistent safety-state record, it should implement the same
provider interface and return explicit `on`/`off`; unknown/missing/error states
must continue to block ON. OFF remains permitted regardless of state.

## Commissioning / watering history

S3 queries the latest S-12 command for the node with `state == "done"`. If none
exists, S3 blocks unless a `CommissioningProvider` reports a trustworthy
`no_prior_watering` record with a reference. The default provider returns false.
There is no commissioning-record table yet. S-13 per-command pumped volume is
not persisted, so evidence is labelled `completed_actuator_runtime` and must not
be described as metered water delivery.

## Deployment provenance

`main.py` maps `Settings.hardware` to provenance: `sim` -> `SIMULATED`,
`real`/`hardware`/`physical` -> `PHYSICAL`, `mixed` -> `MIXED`, otherwise
`UNKNOWN`. All S-14 test evidence is simulated. A safety ALLOW is never proof of
physical safety and never enables a physical transport.

## API operations (read-only)

- `GET /api/safety/status`: availability, engine/pack versions, validated
  configuration and thresholds, kill-switch state/source/authority flag, totals
  (ALLOW/CLAMP/BLOCK), open safety alert counts, deferred S-15 feature list.
- `GET /api/safety/evaluations?node_id=&outcome=&command_id=&limit=`: recent
  evaluations, newest first; `outcome` must be `ALLOW`, `CLAMP` or `BLOCK`.
- `GET /api/safety/evaluations/{evaluation_id}`: full audit record.
- There is no POST safety endpoint, command execution endpoint, override
  endpoint or kill-switch mutation endpoint.

WebSocket events: `safety_result` for meaningful new decisions and
`safety_alert` when a safety alert is created/updated/resolved. REST recovers
current state after reconnect.

## Alerts

Safety alerts reuse S-09 `AlertService` storage/lifecycle. Dedupe keys are
`safety:<type>:<node_id>` or
`safety:safety_configuration_invalid:global`. Types include
`safety_reservoir_low`, `safety_runtime_clamped`, `safety_soak_interval`,
`safety_concurrency_limit`, `safety_moisture_saturation`,
`safety_data_invalid`, `safety_node_unavailable`,
`safety_configuration_invalid`, `kill_switch_active` and
`safety_rule_triggered`. A clamp is a warning alert; hard blocks are critical.
Repeated unresolved evaluations with the same signature do not create duplicate
alerts. Passing ON evaluations resolve node safety alerts that are no longer
triggered. No alert claims a physical switch event.

## Isolated simulation operation

The S-13 simulator remains isolated on its own broker/database. S-12
simulation transport is unchanged. Production MQTT command publishing is not
implemented, and `RealMqttCommandTransport` still fails closed.

## Troubleshooting

| Symptom | Likely evidence | Safe action |
| --- | --- | --- |
| Every ON blocks with `KILL_SWITCH_STATE_UNKNOWN` | No authoritative provider (`UNKNOWN` default) | Expected in S-14 production wiring; wait for S-15 trusted state source |
| `RESERVOIR_DATA_STALE` / `SENSOR_DATA_STALE` | Telemetry older than 60 s or no timestamp | Restore telemetry; do not bypass |
| `WATERING_HISTORY_UNKNOWN` | No `done` watering record and no commissioning record | Complete simulation watering or configure an explicit commissioning provider |
| `MOISTURE_UNCALIBRATED` / `SENSOR_DATA_UNCALIBRATED` | No active calibration or uncalibrated reading | Create/activate S-08 calibration |
| `MAX_CONCURRENT_PUMPS_REACHED` | Active + reserved slots at `max_concurrent` | Wait for a terminal command outcome |
| `SAFETY_CONFIGURATION_INVALID` | Pack missing/malformed threshold | Fix the pack; ON stays blocked until valid |
| `NODE_HEARTBEAT_STALE` / `NODE_LIVENESS_UNKNOWN` | No recent authoritative contact evidence | Check node status/connectivity; no heartbeat ACK exists in contract v1.0 |
| Clamped outcome | Requested runtime above the lowest limit | Requirement is already reduced to approved duration before dispatch |

Never disable safety checks, add a force flag, publish physical MQTT commands or
treat a software ALLOW as commissioning approval.
