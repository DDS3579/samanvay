# Samanvay MQTT Contract v1.0

Status: DRAFT - pending joint I-0 acceptance
Contract Version: 1.0
Protocol: MQTT 3.1.1
Broker: Eclipse Mosquitto 2.1.4

## 1. Purpose
Define the communication interface between the
Samanvay backend, simulator and ESP32 nodes.

## 2. Communication Principles
- Raw sensor values only.
- Backend calibration.
- No autonomous decision-making on nodes.
- Every message contains v=1.
- Backend timestamps incoming data.

## 3. Node Registry
Maximum consumer capacity: 4. Initially active: Farm A, Farm B and Reservoir.
Farm C and Farm D are reserved expansion slots and must not be treated as online.
The full registry is maintained in `NODE_REGISTRY.md`.

## 4. MQTT Topics
`samanvay/irrigation/<node_id>/telemetry`
`samanvay/irrigation/<node_id>/status`
`samanvay/irrigation/<node_id>/cmd`
`samanvay/irrigation/<node_id>/ack`
`samanvay/system/heartbeat`

## 5. Telemetry Schemas
Six Pydantic source models generate the versioned JSON schemas:
`schemas/telemetry_farm.json`, `schemas/telemetry_reservoir.json`,
`schemas/cmd.json`, `schemas/ack.json`, `schemas/status.json`, and
`schemas/heartbeat.json`.

## 6. Command Schema
Timed ON and immediate OFF commands.

## 7. Acknowledgement Schema
received, started, done, rejected, expired.

## 8. Status and Heartbeat
Online/offline state and 60-second failsafe.

## 9. Validation Rules
Sensor ranges, required fields and message version.

## 10. QoS and Retained Messages

## 11. Error Handling

## 12. Contract Acceptance Tests
I-0 is complete only after both software and IoT leads verify that nodes,
simulator and backend use the same v1.0 payload shapes and timed failsafe
behavior. Reserved nodes must remain inactive in live allocation.

## 13. Change Control
Any breaking change requires a version update.