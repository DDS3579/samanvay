# Manual Control Flow (S-15)

Manual timed commands are single, bounded simulation commands. They use the
existing S-12 command lifecycle and the authoritative S-14 safety gateway. There
is no direct API-to-MQTT or API-to-pump path, no unlimited ON control and no
physical transport.

## Request validation

`POST /api/control/manual` requires `node_id`, integer `duration_s` (1-60 s),
`request_id` and optional actor/reason. Before creating a command the control
plane checks:

1. Operating mode is MANUAL.
2. Kill switch is commissioned and OFF.
3. Mode is not OBSERVE.
4. Target is an active, non-reserved farm.
5. Drought critical-only policy allows the target when drought mode is active.
6. Duration is within the pack and protocol limits.

The command is then persisted with `source=manual`, `origin_trusted=true` and a
deterministic ID from `request_id`. A duplicate `request_id` returns the existing
command and does not dispatch twice. The command passes S1-S8. A BLOCK cancels
it and records the safety evaluation. A CLAMP shortens the runtime. Only an
ALLOW/CLAMP reaches the simulation transport.

```mermaid
sequenceDiagram
    participant Operator
    participant API
    participant Control
    participant Actuation as S-12 Actuation
    participant Safety as S-14 Safety
    participant Sim as Isolated Simulator
    Operator->>API: POST /api/control/manual
    API->>Control: authorize_command(manual, on, node)
    Control-->>API: allowed or structured block
    API->>Actuation: create_manual_command(request_id)
    Actuation->>Actuation: Persist CREATED command (idempotent)
    Actuation->>Safety: authorize ON (origin manual, trusted)
    Safety-->>Actuation: ALLOW / CLAMP / BLOCK
    alt ALLOW or CLAMP
        Actuation->>Control: authorize_command after S-14
        Actuation->>Sim: Simulated dispatch
        Sim-->>Actuation: Ack lifecycle updates
    else BLOCK or control block
        Actuation->>Actuation: CANCELLED, no transport call
    end
    Actuation-->>API: Command + safety outcome + lifecycle
    API-->>Operator: Accepted, safety, dispatch and lifecycle fields
```

Accepted is not the same as dispatched, acknowledged or completed. The dashboard
shows the safety outcome and lifecycle status separately.
