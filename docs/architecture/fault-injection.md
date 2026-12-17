# Fault injection (S-13)

Faults are defined in scenario YAML and driven only by the virtual clock and
seeded randomness. A fault changes **simulated node behaviour**; it never
writes fake hardware telemetry or bypasses backend detection.

## Fault timeline

Each fault has `id`, `type`, `node_id`, optional `sensor`, `start_s`,
`duration_s` and `params`. `FaultTimeline` records `scheduled`, `active` and
`recovered` states with `injected_at_s` and `recovered_at_s`, and emits
`sim_fault` WebSocket events with `transition: "injected" | "recovered"`.
The audit record is exposed in `/api/sim/status` (`fault_timeline`) and the run
report (`/api/sim/report`).

All faults are labelled simulated. No instrumentation is added to telemetry
payloads.

## Supported faults

### STUCK_SENSOR

- Target: farm + sensor (`soil_raw`).
- Freezes the emitted raw sensor value at the start of the fault while internal
  soil moisture truth continues to change.
- Recovery restores normal measurement with noise/drift.
- Backend: existing S-09 `STUCK_SENSOR` detection operates on unchanged raw
  values; this fault is designed to exercise it.

### SPIKE

- Target: farm + sensor (`soil_raw`).
- Parameters: `offset_raw` (added raw offset), `every_s` (repeat interval),
  `spike_seconds` (duration of each spike window); optional `out_of_range: true`
  to emit an explicit invalid reading (`null` + error identifier) instead of a
  plausible numeric value.
- Plausible in-range spikes stay inside contract validation and may not be
  distinguishable from normal noise by S-08/S-09; see limitations below.
- Explicit out-of-range spikes are rejected by schema validation or appear as
  missing/sensor error, which S-08/S-09 can surface as missing/faulted data.

### DROPPED_NODE

- Target: farm.
- Node disconnects: status publishes `offline` (LWT retained), telemetry stops
  for the configured duration. `params.reboot: true` resets the node sequence
  number on recovery (simulated reboot); otherwise sequence continues.
- Recovery reconnects and publishes retained `online` status.
- Backend: existing node-offline/`STALE_DATA` alert behaviour operates on
  missing telemetry and offline status.

### WIFI_FLAPPING

- Target: farm.
- `params.windows`: list of `{start_s, duration_s}` windows. Within each window
  the node disconnects, stops telemetry, publishes offline status and then
  reconnects; status transitions and telemetry gaps result.
- MQTT clients always use the validated simulation broker; there is no fallback
  broker.

### PUMP_NOT_RESPONDING

- Target: farm, affects virtual pump handling of a command.
- Modes via `params.mode`:
  - `no_ack` (default): command received but no `started` acknowledgement, so
    S-12 start timeout / retry logic operates.
  - `reject`: command acknowledged `rejected` with an allowed contract reason.
  - `no_flow`: acknowledgement is sent but virtual flow stays zero, so soil and
    reservoir do not change despite the command lifecycle.
- The backend cannot know a physical pump is broken without evidence; this
  fault only produces the configured evidence.

### EMPTY_TANK

- Target: reservoir.
- Drains virtual reservoir to 0 L at fault start and holds it there (inflow is
  not accumulated; volume never goes negative).
- Reservoir telemetry reports the empty state via `dist_cm`; existing S-09
  low-reservoir alert can fire when its configured threshold is crossed.
- S-14 safety rules are not implemented here.

### SLOW_DRIFT

- Target: farm + sensor.
- `params.rate_pct_per_hour`: gradually biases the sensor reading over the
  fault while physical truth and measurement remain separate.
- Recovery stops the drift; it does not rewrite recorded history.

## Detection results and gaps

| Fault | Simulator effect | Existing detection | Known gap |
| --- | --- | --- | --- |
| STUCK_SENSOR | Raw value frozen, truth moves | S-09 stuck-sensor detection | Detection window depends on scenario timing |
| SPIKE (in-range) | Raw offset in valid range | S-08 remains valid; may raise no alert | Plausible spikes are not reliably alerted |
| SPIKE (`out_of_range`) | `null` + error | S-08 missing/sensor_error, S-09 sensor_fault | Requires explicit invalid mode |
| DROPPED_NODE | Offline LWT, telemetry gap | S-09 node offline / stale data | Depends on S-09 freshness thresholds |
| WIFI_FLAPPING | Repeated offline windows + gaps | Node status and stale/sensor alerts | Transient flaps may need configured windows |
| PUMP_NOT_RESPONDING | No ack / rejected / no flow | S-12 timeout, retry, rejection lifecycle | `no_flow` is not detectable by backend without flow evidence |
| EMPTY_TANK | Reservoir volume 0, distance empty | S-09 low-reservoir alert when threshold crossed | Immediate drop may skip gradual crossing depending on thresholds |
| SLOW_DRIFT | Gradual bias of one sensor | Not reliably detected by current S-09 | Documented detection gap; no fake alert invented |
