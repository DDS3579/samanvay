# S-15 State Transitions and Safety Interaction

S-15 adds three independent persistent state groups:

- Operating mode: AUTO, MANUAL, OBSERVE.
- Drought mode: active/inactive with critical-only policy and reserve status.
- Software kill switch: unknown, off, on, with per-pump stop requests.

## Interaction

```mermaid
flowchart TD
    C[Proposed ON command] --> S14[S-14 S1-S8 safety gateway]
    S14 -- BLOCK --> X[Cancel and audit]
    S14 -- ALLOW/CLAMP --> K{Kill switch commissioned and OFF?}
    K -- No --> X2[CONTROL_BLOCK: kill switch]
    K -- Yes --> M{Operating mode}
    M -- OBSERVE --> X3[CONTROL_BLOCK: observe]
    M -- AUTO and automatic --> D{Drought active?}
    M -- MANUAL and manual --> D
    M -- wrong source --> X4[CONTROL_BLOCK: mode]
    D -- No --> T[S-12 simulated transport]
    D -- Yes --> E{Valid calibrated moisture strictly below critical?}
    E -- No --> X5[CONTROL_BLOCK: drought critical-only]
    E -- Yes --> T
```

Every ON command passes S-14 first. The control gate then applies mode, kill
switch and drought restrictions. A control block cancels the command, keeps the
S-14 audit row, and never calls the transport. OFF commands bypass the control
gate and remain permitted by S-14.

## Persistence

| State | Tables | Restart behaviour |
|---|---|---|
| Operating mode | `operating_mode_state`, `operating_mode_transitions` | Persisted mode is loaded; history is retained |
| Drought | `drought_state`, `drought_transitions` | Active state and evidence are retained |
| Kill switch | `kill_switch_state`, `kill_switch_events`, `kill_switch_stop_requests` | Active lock and stop results are retained |

A missing kill-switch row is UNKNOWN and blocks ON. Only explicit simulation
mode commissions the safe OFF default at first startup.
