# SAMANVAY - DATA FLOW V1

```mermaid
flowchart LR
  A[Farm A ESP32] --> M[MQTT Broker]
  B[Farm B ESP32] --> M
  R[Reservoir ESP32] --> M
  S[Simulator] --> M
  M --> I[Ingestion and Validation]
  I --> C[Calibration and Cleaning]
  C --> DB[(SQLite)]
  DB --> W[World State]
  W --> F[Forecasting]
  F --> U[Urgency Scoring]
  U --> AL[Resource Allocation]
  AL --> SF[Safety Validation]
  SF --> AM[Actuation Manager]
  AM --> M
  M --> P[Pump and Relay Nodes]
  P --> ACK[Acknowledgements]
  ACK --> M
  DB --> API[FastAPI and WebSocket]
  API --> D[Next.js Dashboard]
```

The deterministic control chain is:

`Data -> Prediction -> Urgency -> Allocation -> Safety Validation -> Actuation -> MQTT -> ESP32 -> Acknowledgement`

Agent recommendations and explanations follow a separate intelligence path. They cannot bypass safety validation or publish MQTT commands directly.
