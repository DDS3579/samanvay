# Software Kill Switch (S-15)

The kill switch is a persistent software control in SQLite (`kill_switch_state`,
`kill_switch_events`, `kill_switch_stop_requests`). It is not a physical power
disconnect. Hardware emergency disconnect remains task H-10.

## Activation

1. The operator confirms activation.
2. The backend commits `active = true` and an `ACTIVATED` event before any OFF
   request. S-14 S7 immediately blocks every ON command from every source.
3. The backend sends one idempotent OFF request per known simulated pump through
   S-12 and the S-14 gateway. OFF is allowed while the kill switch is active.
4. Each pump gets a truthful stop status: `CONFIRMED_STOPPED`, `ACKNOWLEDGED`,
   `DISPATCHED_UNCONFIRMED` or `FAILED`.
5. If any stop is unconfirmed, the kill switch stays active and raises
   `kill_switch_stop_unconfirmed`. The UI never says all pumps stopped.

Repeated activation returns the existing event and does not create duplicate OFF
commands. A fresh simulation deployment gets an explicit safe default (OFF) only
when `SIMULATION_MODE=true`. Hardware mode and missing rows stay `UNKNOWN`, so ON
commands fail closed.

## Release

Release requires explicit confirmation. It is refused when any stop request is
unconfirmed, any simulated pump reports ON, or any pump state is unknown. Release
never starts a pump. A later ON requires a new eligible command and the normal
mode and safety checks.

```mermaid
sequenceDiagram
    participant Operator
    participant API
    participant Control
    participant Safety as S-14 Safety
    participant Actuation as S-12 Actuation
    participant Sim as Isolated Simulator
    Operator->>API: POST /api/control/kill-switch/activate {confirm:true}
    API->>Control: activate_kill_switch()
    Control->>Control: Commit active lock + event
    loop Every known simulated pump
        Control->>Actuation: create_off_command(request_id)
        Actuation->>Safety: authorize OFF
        Safety-->>Actuation: ALLOW (OFF exception)
        Actuation->>Sim: Simulated OFF dispatch
        Control->>Sim: Read pump state
        Control->>Control: Persist stop status
    end
    Control-->>API: State + per-pump truth
    API-->>Operator: Active lock and stop results
```

Events: `kill_switch_activated`, `kill_switch_stop_update`,
`kill_switch_released`. Alerts: `kill_switch_active`,
`kill_switch_stop_unconfirmed`.
