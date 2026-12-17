# Operating Modes (S-15)

Samanvay stores one authoritative operating mode in SQLite (`operating_mode_state`).
Every change is appended to `operating_mode_transitions`. The mode survives a
backend restart. A missing or invalid mode is treated as OBSERVE, which blocks ON.

| Mode | Scoring and previews | Automatic ON | Manual ON |
|---|---|---|---|
| AUTO | Yes | Allowed through S-14 and S-12 | Blocked |
| MANUAL | Yes | Blocked after S-14 audit | Allowed through S-14 and S-12 |
| OBSERVE | Yes | Blocked | Blocked |

MANUAL mode is not a safety bypass. Every manual ON still passes S1-S8. OBSERVE
does not stop monitoring, alerts, urgency or allocation previews.

## Transitions

```mermaid
stateDiagram-v2
    [*] --> OBSERVE: explicit startup default
    OBSERVE --> AUTO: operator change
    OBSERVE --> MANUAL: operator change
    AUTO --> MANUAL: operator change
    AUTO --> OBSERVE: operator change
    MANUAL --> AUTO: operator change
    MANUAL --> OBSERVE: operator change
    AUTO --> AUTO: idempotent request
    MANUAL --> MANUAL: idempotent request
    OBSERVE --> OBSERVE: idempotent request
```

A mode change never starts a pump and never erases command or decision history.
The API is `GET /api/control/state`, `POST /api/control/mode` and
`GET /api/control/history`. The WebSocket event is `control_mode_changed`.
