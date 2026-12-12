# Samanvay MQTT Contract v1.0

Status: DRAFT
Contract Version: 1
Protocol: MQTT 3.1.1
Broker: Eclipse Mosquitto 2.x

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
Farm A, B, C, D and Reservoir.

## 4. MQTT Topics
Telemetry, status, cmd, ack and heartbeat.

## 5. Telemetry Schemas
Farm and reservoir telemetry.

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

## 13. Change Control
Any breaking change requires a version update.