# S-14 Safety Rule Matrix

All thresholds come from `packs/irrigation.yaml` through
`backend/app/safety_service.py:load_safety_config`. Missing, non-numeric,
non-finite or out-of-range safety configuration fails closed. There is no
hardcoded fallback. Each result records the pack ID and a content-hash
pack/configuration version (`sha256:<first 12 hex>`).

## Pack fields used

| Field | Irrigation value | Used by |
| --- | --- | --- |
| `resource.min_level_pct` | 15 | S1 |
| `policy.safety.max_command_duration_s` | 60 | S2 |
| `actuators[].max_on_s` | 60 (`pump_a`, `pump_b`) | S2 |
| Protocol v1.0 limit | 60 integer seconds | S2 |
| `policy.safety.soak_min` | 20 | S3 |
| `policy.safety.max_concurrent` | 2 | S4 |
| `policy.safety.saturation_pct` | 85 | S5 |
| Shared S-08 freshness threshold | 60 seconds | S6 reservation stale check, S8 liveness |

Configuration validation rejects missing pack, non-numeric or non-finite
thresholds, `min_level_pct` or `saturation_pct` outside 0-100, negative soak
interval, non-positive/non-integer concurrency, non-positive duration limits and
non-positive actuator `max_on_s`. A malformed or missing pack file records
`config_error` and blocks ON commands. OFF commands do not depend on thresholds.

## Rules

| Rule | Applies | Evidence required | PASS | WARN / CLAMP | BLOCK reason codes |
| --- | --- | --- | --- | --- | --- |
| S1 Reservoir minimum | ON | Active reservoir node; calibrated reservoir level `%`; quality valid/stale; fresh telemetry; configured threshold | Level >= `min_level_pct` (`RESERVOIR_LEVEL_SAFE`) | Manual trusted stale may continue under narrow exception | `RESERVOIR_BELOW_MINIMUM`, `RESERVOIR_LEVEL_UNCALIBRATED`, `RESERVOIR_DATA_STALE`, `RESERVOIR_LEVEL_UNKNOWN` |
| S2 Runtime maximum | ON | Requested runtime finite positive; valid actuator limit; pack and protocol limits | Requested within lowest limit; approved = conservative floor integer (`DURATION_WITHIN_MAXIMUM`) | Requested above limit -> CLAMP to floor of lowest limit (`DURATION_CLAMPED`) | `DURATION_MISSING`, `DURATION_INVALID`, `ACTUATOR_CONFIG_INVALID`, `SAFETY_CONFIGURATION_INVALID` |
| S3 Soak interval | ON | Most recent completed S-12 `done` watering evidence, or explicit trustworthy no-prior-watering commissioning record | Elapsed >= `soak_min` (`SOAK_INTERVAL_SATISFIED`) | None | `SOAK_INTERVAL_ACTIVE`, `WATERING_HISTORY_UNKNOWN`, `INVALID_WATERING_TIMESTAMP` |
| S4 Concurrency | ON | Authoritative active pump count + authorised reserved count; max concurrency | Active + reserved + 1 <= `max_concurrent` (`CONCURRENCY_WITHIN_LIMIT`) | None; v1 blocks, never queues | `MAX_CONCURRENT_PUMPS_REACHED`, `PUMP_STATE_UNKNOWN` |
| S5 Saturation | ON | Calibrated soil moisture `%` for target farm; acceptable quality; threshold 0-100 | Moisture < `saturation_pct` (`MOISTURE_BELOW_SATURATION`) | Manual trusted stale may continue only for S6 warning; S5 still applies threshold | `MOISTURE_AT_OR_ABOVE_SATURATION`, `MOISTURE_UNAVAILABLE`, `MOISTURE_UNCALIBRATED`, `MOISTURE_INVALID` |
| S6 Data freshness/quality | ON | Soil-moisture and reservoir required measurements; S-08 quality; original quality; calibration flag; timestamp/age | Fresh, calibrated, valid, in bounds (`SENSOR_DATA_FRESH`) | Trusted manual stale with valid last-known calibrated in-bounds data -> WARN `MANUAL_STALE_DATA_WARNING` | `SENSOR_DATA_STALE`, `SENSOR_DATA_INVALID`, `SENSOR_DATA_UNCALIBRATED`, `SENSOR_QUALITY_UNKNOWN` |
| S7 Kill switch | ON | Trusted backend `SafetyStateProvider` explicit state | Explicit `off` (`KILL_SWITCH_OFF`) | None | `KILL_SWITCH_ACTIVE`, `KILL_SWITCH_STATE_UNKNOWN` |
| S8 Connectivity/liveness | ON (identity check for OFF) | Configured active non-reserved farm; authoritative online state; recent contact evidence <= 60 s | Online, active, recent contact (`NODE_ONLINE`) | None for ON | `NODE_OFFLINE`, `NODE_RESERVED`, `NODE_HEARTBEAT_STALE`, `NODE_LIVENESS_UNKNOWN`, `NODE_NOT_CONFIGURED` |

OFF: S1-S7 are `NOT_APPLICABLE` with `OFF_COMMAND_PERMITTED`; S8 validates node
and actuator identity. When identity is valid, OFF returns ALLOW with
`OFF_DELIVERY_UNCONFIRMED` (and for an online node also
`OFF_IS_STOP_REQUEST_NOT_DELIVERY_CONFIRMATION`). Offline OFF remains ALLOW
with `NODE_OFFLINE` WARN and `delivery_confirmed=false`.

## S1 notes

- Reservoir percentage is taken only from the calibrated value. Raw distance is
  not converted when calibration is absent. Litres are not derived from level
  percentage; no validated volume model is assumed.
- A missing/unknown reservoir node, missing calibration, invalid value,
  out-of-range/sensor-error/missing quality, stale automatic reading or unknown
  quality blocks.

## S2 notes

- Effective limit is `min(protocol_max_duration_s, max_command_duration_s,
  actuator.max_on_s)`. Protocol v1.0 requires integer seconds 1-60.
- A requested value above the limit clamps to the floor of the effective limit.
  A fractional value within the limit is floored without rounding upward; a
  fractional value below 1 s blocks. Truncation adds
  `DURATION_TRUNCATED_TO_INTEGER` warning but is not above-max clamp semantics.
- Evidence preserves requested duration, approved duration, actuator limit, pack
  limit, protocol limit and effective maximum. Clamp is applied to the stored
  command duration and contract payload before S-12 dispatch.

## S3 notes

- Evidence is the latest S-12 command for that node with `state == "done"` and
  `completed_at`/`last_ack_at`/updated timestamp. Receiving, started, requested
  or preview timestamps never count.
- S-13 does not persist per-command pumped volume. The evidence source is
  therefore explicitly `completed_actuator_runtime`, described as completed
  actuator runtime acknowledgement, not independently metered water delivery.
  Physical deployment evidence has the same honest limitation.
- Missing history blocks unless an explicit commissioning provider reports
  `no_prior_watering` with a reference. A future or non-finite/corrupt
  timestamp, or history query failure, blocks.

## S4 notes

- Active = authorised ON pump commands with lifecycle `STARTED`.
- Reserved = authorised ON pump commands in `CREATED`, `SIMULATED_DISPATCHED`
  or `RECEIVED`. `CREATED` with ALLOW/CLAMP covers the atomic reservation
  window before the transport call.
- Rejected, cancelled, timed-out, expired and done commands are terminal and
  release the slot. A late acknowledgement does not release a slot; only a
  genuine terminal lifecycle outcome does.
- If an in-flight authorised command's node is missing or not online, pump state
  is unknown and S4 blocks. A query failure also blocks.

## S5 notes

- Only the calibrated `soil_raw` percentage for the target farm is compared.
  Raw ADC and unrelated metrics are never used.
- At or above saturation blocks. Missing, raw-only/uncalibrated, invalid,
  out-of-range, sensor-error or stale automatic data blocks. Manual stale data
  cannot bypass the threshold.

## S6 notes

- Uses S-08/S-09 quality vocabulary: `valid`, `uncalibrated`, `stale`,
  `missing`, `out_of_range`, `sensor_error`, plus unknown-quality rejection.
- Freshness is 60 seconds. A missing timestamp is treated as stale.
- Manual exception conditions: origin `manual`, trusted origin flag set by the
  backend entry point, calibrated value present, original quality `valid`,
  current quality stale/valid, value finite within 0-100. Any failure remains a
  block. Warnings are returned without hiding the original measurement
  timestamp and age.

## S7 notes

- Only explicit `off` permits an ON check to continue. `on`, empty, missing,
  `unknown`, provider exceptions or any other string block with
  `KILL_SWITCH_ACTIVE` or `KILL_SWITCH_STATE_UNKNOWN`.
- There is no default OFF. No caller-supplied field can set the state. No UI
  toggle or API changes it in S-14.

## S8 notes

- Reserved farms always fail S8 for ON. `farm_c` and `farm_d` cannot receive an
  authorised ON command.
- Explicit offline/Last Will or unknown connection blocks ON. Stale telemetry
  alone is not treated as offline, but stale/missing contact evidence blocks
  with `NODE_HEARTBEAT_STALE` or `NODE_LIVENESS_UNKNOWN`.
- Contract v1.0 has no node-to-core heartbeat-ACK message. S8 does not claim
  one; evidence states `heartbeat_ack_supported=false` and liveness is online
  status plus recent contact evidence. If that evidence is unavailable, S8
  returns a fail-closed block.

## Pre-rule validation

- Origin unknown -> `ORIGIN_UNKNOWN`; `agent` -> `ORIGIN_UNSUPPORTED`; manual
  without trusted flag -> `ORIGIN_UNTRUSTED`.
- Invalid farm/actuator identity -> `NODE_NOT_CONFIGURED` or
  `ACTUATOR_INVALID`.
- Incomplete context -> `SAFETY_CONTEXT_UNAVAILABLE` and block.
- Configuration errors -> `SAFETY_CONFIGURATION_INVALID`; affected rules report
  `UNKNOWN` and the overall result is BLOCK.
- Combined priority: BLOCK > CLAMP > ALLOW. Warnings never override a failed
  hard rule. `UNKNOWN` rules are included in failed rule IDs and block.
