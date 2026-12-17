# S-14 Safety Engine Architecture

## Boundary

S-14 is a deterministic software gate between a proposed command and the S-12
Actuation Manager. It does not publish MQTT commands, control a relay, commission
hardware or authorise physical operation. In this milestone all integration
evidence is from the isolated S-13 simulation environment.

```
Proposed command (automatic today; manual/agent typed interfaces reserved)
        |
        v
Command validation + authoritative context retrieval
        |
        v
Safety gateway (SafetyService, single RLock covers evaluation + reservation)
        |
        +--> S1..S8 pure rules (backend/app/engine/safety.py)
        +--> SafetyEvaluation audit row (immutable, one per evaluation)
        +--> Alerts through existing S-09 AlertService (dedupe keys)
        +--> WebSocket safety_result / safety_alert via existing EventManager
        |
        v
ALLOW / CLAMP / BLOCK
        |
        +--> BLOCK: S-12 command marked CANCELLED, never dispatched
        +--> CLAMP: approved duration applied to command row + payload
        +--> ALLOW: unchanged command proceeds
        |
        v
S-12 simulation transport only (recording or isolated S-13 simulator)
```

`ALLOW` means the defined software checks passed. It is not proof that a
physical installation is safe or that a pump may be commissioned.

## Components

- `backend/app/engine/safety.py`: pure typed models, S1-S8 evaluators,
  configuration validation, combined decision and deterministic evaluation ID.
  No database, network, clock or random source.
- `backend/app/safety_service.py`: pack configuration loader, authoritative
  context builder, single gateway lock, persistence, alert and WebSocket
  integration, read helpers and fail-closed default gateway.
- `backend/app/actuation_service.py`: calls the gateway inside
  `dispatch_simulated` before transport and inside `_retry`; cancels blocked
  commands; applies clamp before transport.
- `backend/app/models.py`: additive `SafetyEvaluation` table and
  `safety_evaluation_id` / `safety_outcome` columns on `CommandRecord`.
- `backend/app/api/routes_safety.py`: read-only REST endpoints.

## Origins and single gate

`automatic` is active. S-12 `source` values `s12_allocator` and `s12_simulation`
map to `automatic`.

`manual` is a typed future origin. The engine accepts it only when the trusted
backend entry point sets `origin_trusted=True`. No HTTP route exposes manual
commands or lets a caller set that flag. Manual requests start at the same
gateway.

`agent` is a typed future origin, currently unsupported and rejected with
`ORIGIN_UNSUPPORTED`. Unknown origin strings are rejected with `ORIGIN_UNKNOWN`.
There is no agent system in S-14.

`SafetyCommandRequest` forbids extra fields, so `safety_passed`,
`kill_switch_active` and similar caller flags cannot be injected. The safety
gateway lives in S-12 dispatch and retry; no S-12 ON path reaches transport
without it. If no gateway is passed to `ActuationService`, it constructs a
default `SafetyService` with `UNKNOWN` kill-switch state and live context, which
fails closed for ON commands.

## Outcome semantics

- `ALLOW`: every required rule passed; warnings do not block.
- `CLAMP`: a rule reduced the runtime. `approved_duration_s` is present and is
  applied to the command row and payload before transport.
- `BLOCK`: at least one hard rule failed, configuration was invalid, or safety
  evidence was missing, incomplete or unknown. BLOCK always wins over CLAMP.

Every rule has one of `PASS`, `WARN`, `CLAMP`, `BLOCK`, `NOT_APPLICABLE`,
`UNKNOWN`. `UNKNOWN` is never treated as `PASS`. Every evaluation result
includes evaluation ID, command ID when available, origin, node, actuator,
command, requested/approved duration, all eight rule results, failed rule IDs,
warnings, reason codes, evidence snapshot, pack ID/version, engine version,
timestamp and deployment provenance.

## Rule summary

| Rule | Check | Hard failure |
| --- | --- | --- |
| S1 | Calibrated reservoir level >= `resource.min_level_pct` | Below minimum, missing calibration/quality/freshness/node, unknown state |
| S2 | Runtime <= lowest of actuator, pack, protocol limit | Missing/zero/negative/non-finite duration, missing/invalid actuator config |
| S3 | Elapsed since last trustworthy completed watering >= `policy.safety.soak_min` | Active interval, unknown history, corrupt/future timestamp |
| S4 | Active + authorised reservations + this request <= `policy.safety.max_concurrent` | Limit reached, unknown pump state/evidence |
| S5 | Calibrated soil moisture < `policy.safety.saturation_pct` | At/above saturation, missing/uncalibrated/invalid reading |
| S6 | Required measurements fresh (60 s), calibrated, valid quality | Automatic stale/invalid/uncalibrated/missing/unknown quality |
| S7 | Trusted kill-switch state is explicit `OFF` | `ON`, unknown, missing or provider error |
| S8 | Farm active, not reserved, online, recent contact <= 60 s | Offline/LWT, reserved, unknown, stale/missing liveness |

Detailed thresholds and reason codes are in
[`safety-rule-matrix.md`](./safety-rule-matrix.md).

## OFF-command exception

OFF is a stop request, not proof that a pump stopped. For OFF:

- node and actuator identity are validated (farm node, `pump` actuator);
- command identity and audit are preserved;
- S1-S7 are `NOT_APPLICABLE`;
- reservoir, moisture, soak, concurrency, kill switch, runtime and saturation
  checks do not apply;
- an offline or unknown target node is still representable; delivery is marked
  `delivery_confirmed=false` with `OFF_DELIVERY_UNCONFIRMED`;
- no `done` acknowledgement is fabricated.

The gateway records an ALLOW OFF evaluation with
`OFF_IS_STOP_REQUEST_NOT_DELIVERY_CONFIRMATION`. S-12 records the OFF in the
simulation transport only.

## Manual stale-data warning (narrow)

Only a trusted manual origin can receive the S6 warning instead of a stale-data
block. It applies only when every stale required measurement still has a
last-known calibrated value, its original quality was `valid`, and the value is
within 0-100 bounds. S1 and S5 still apply their thresholds to that value: a
manual request cannot bypass reservoir minimum, saturation, soak, concurrency,
node connectivity or kill switch. Missing, uncalibrated, out-of-range,
sensor-error or unknown quality data remains a hard block. S6 returns `WARN`
with `MANUAL_STALE_DATA_WARNING`; overall outcome can be ALLOW only if all other
rules pass.

## Kill-switch state

S-14 defines `SafetyStateProvider` and a fail-closed
`UnknownSafetyStateProvider`. Production wiring uses the default `UNKNOWN`, so
ON commands block. Tests and closed-loop fixtures inject an explicit backend
state provider with `OFF`; no physical switch state is fabricated. S-15 adds
operating modes and the operator kill-switch UI. There is no UI toggle or API
to change this state in S-14.

## Node-liveness evidence and contract limitation

MQTT contract v1.0 has core-to-node heartbeat/status topics and node status
reporting, but no distinct node-to-core heartbeat-acknowledgement message. S-14
does not invent one and does not change the contract. S8 uses the existing S-09
Node Health interpretation: explicit `online` connection state plus recent
node-contact evidence (`last_contact_at`, `last_status_at` or
`last_telemetry_at` within 60 s). Evidence includes
`heartbeat_ack_supported=false` and
`liveness_evidence="online_status_and_recent_contact"`. If those fields are
absent or unknown, S8 returns BLOCK/UNKNOWN and fails closed.

## Concurrency reservation and atomicity

`SafetyService` owns one `threading.RLock`. Inside that lock it reads the
authoritative context, evaluates S1-S8, persists the evaluation and updates the
linked command row (`safety_evaluation_id`, `safety_outcome`, clamped duration
and payload). A command with `safety_outcome` ALLOW/CLAMP and lifecycle
`CREATED`, `SIMULATED_DISPATCHED`, `RECEIVED` or `STARTED` reserves a pump slot;
`STARTED` counts as active, the other in-flight statuses count as reserved.
The current `cmd_id` is excluded from its own evaluation count.

Terminal statuses (`DONE`, `REJECTED`, `DEVICE_EXPIRED`, `START_TIMEOUT`,
`COMPLETION_TIMEOUT`, `CANCELLED`) release the slot. A blocked command becomes
`CANCELLED`. An unknown lifecycle/node/pump state or query failure produces a
conservative block. S-14 v1 chooses BLOCK for concurrency overflow; it does not
queue or auto-dispatch later.

## Persistence and audit

`SafetyEvaluation` is additive; there is no second audit database. Each
evaluation creates a new row. Reevaluations (for example a retry) create a new
row and store `previous_evaluation_id`. Rows store:

- `id` (evaluation ID), `cmd_id`, `node_id`, `actuator`, `origin`, `command`
- requested and approved duration, outcome
- per-rule JSON results, failed rule IDs, warnings, reason codes
- evidence snapshot (request, context, configuration)
- pack ID, configuration/pack version, engine version, timestamp, provenance
- `dispatch_outcome` and optional previous evaluation link

Blocked command rows keep the original allocation plan; the plan is not
rewritten and a blocked command is never flipped to approved. Dispatch outcome
is updated to `BLOCKED`, `DISPATCHED_SIMULATED`,
`DISPATCHED_SIMULATED_RETRY` or `DISPATCH_FAILED` where applicable.

## Alerts and WebSocket

Safety alerts reuse `AlertService.apply_condition` and its persistence and
lifecycle rules. Stable dedupe keys look like `safety:<type>:<node>`; the
configuration alert uses `safety:safety_configuration_invalid:global`. Evidence
contains rule ID, command ID, evaluation ID, node, actuator, outcome, reason
codes, failed rules and provenance. Repeated unresolved evaluations with the
same signature do not create another alert or event. An ON evaluation that
passes resolves node-specific safety conditions that are no longer triggered;
a clamp is recorded as a warning alert (`safety_runtime_clamped`).

`SafetyService` publishes `safety_result` and `safety_alert` through the existing
`EventManager`. Identical no-command preview results are deduplicated.
Reconnecting clients recover state through `GET /api/safety/status` and
`GET /api/safety/evaluations`.

## S-12 integration sequence

1. S-12 creates the command row (`CREATED`) from a PREVIEW plan or OFF creation.
2. `dispatch_simulated` builds a `SafetyCommandRequest` and calls the gateway.
3. The gateway validates origin/identity, retrieves context, evaluates S1-S8,
   persists the evaluation and links/reserves the command atomically.
4. `BLOCK` marks the row `CANCELLED` with `failure_reason` starting
   `SAFETY_BLOCK:`; the transport is not called.
5. `CLAMP` has already replaced `duration_s` and the contract payload with the
   approved integer duration.
6. `ALLOW`/`CLAMP` proceeds to the existing simulation transport.
7. `_retry` calls the gateway again before any transport retry. A retry reuses
   `cmd_id`, preserves the original requested duration from the previous
   evaluation and creates a new audit row. A blocked retry cancels the command
   and does not reach transport.

The existing S-12 lifecycle transitions and timeouts are unchanged.

## Provenance and physical limitation

Results carry `SIMULATED`, `PHYSICAL`, `MIXED` or `UNKNOWN` from deployment
setting. All S-14 tests and integration evidence are simulated, fixture-based or
unit-level. No physical hardware safety test was performed. Physical pump
commissioning, physical kill-switch wiring and physical transport enablement
remain outside S-14. S-15 features (drought/operating modes, manual override UI,
kill-switch UI, physical switch, automatic/manual/observe management) are
intentionally not implemented.
