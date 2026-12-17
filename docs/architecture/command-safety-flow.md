# Command Safety Flow (S-14 Integration with S-12)

This flow is simulation-only in S-14. No production MQTT publisher, hardware
endpoint or automatic physical loop exists.

## ON command from an allocation plan

```mermaid
sequenceDiagram
    participant A as S-12 ActuationService
    participant G as S-14 SafetyService
    participant E as Rule engine S1-S8
    participant DB as SQLite (SafetyEvaluation + CommandRecord)
    participant ALT as S-09 AlertService
    participant WS as EventManager
    participant T as Simulation transport

    A->>A: convert_plan creates CommandRecord CREATED
    A->>G: dispatch_simulated(cmd_id) -> authorize(SafetyCommandRequest)
    G->>G: acquire SafetyService RLock
    G->>G: load pack config (fail closed on error)
    G->>DB: read last evaluation for cmd_id (preserve original request)
    G->>G: build authoritative context (S-08/S-09/S-12/S-13 state)
    G->>E: evaluate S1-S8
    E-->>G: structured ALLOW / CLAMP / BLOCK
    G->>DB: insert immutable SafetyEvaluation
    G->>DB: link command, set safety_outcome; CLAMP updates duration + payload
    G->>G: release RLock (reservation now committed)
    G->>ALT: apply/resolve safety alert conditions (dedupe keys)
    G->>WS: publish safety_result and changed safety_alert
    G-->>A: SafetyResult
    alt BLOCK
        A->>DB: mark command CANCELLED, failure_reason SAFETY_BLOCK:...
        A->>WS: publish command_update
        Note over A,T: Transport is never called
    else ALLOW or CLAMP
        A->>DB: mark SIMULATED_DISPATCHED, link evaluation, record dispatch metadata
        A->>T: dispatch authorised contract payload
        T-->>A: simulated dispatch result
        A->>G: mark_dispatch(evaluation_id, DISPATCHED_SIMULATED)
        A->>WS: publish command / command_update
    end
```

## Retry flow

```mermaid
flowchart TD
    R[S-12 monitor_once retry due] --> C{still eligible?}
    C -- no --> X[Existing timeout handling unchanged]
    C -- yes --> Q[SafetyService.authorize same cmd_id]
    Q --> E[S1-S8 with current context; original requested duration preserved]
    E --> D{Outcome}
    D -- BLOCK --> B[New SafetyEvaluation row<br/>previous_evaluation_id linked]
    B --> K[Mark command CANCELLED<br/>failure_reason SAFETY_BLOCK:...<br/>No transport call; retry_count unchanged]
    D -- ALLOW/CLAMP --> P[New SafetyEvaluation row linked<br/>Approved duration applied]
    P --> T[Simulation transport retry with same cmd_id]
    T --> U[dispatch_outcome DISPATCHED_SIMULATED_RETRY]
```

## OFF command flow

```mermaid
flowchart LR
    O[create_off_command node/actuator] --> G[Safety gateway]
    G --> V{Origin and farm/pump identity valid?}
    V -- no --> B[BLOCK; no dispatch]
    V -- yes --> N[S1-S7 NOT_APPLICABLE<br/>S8 node check]
    N --> W[ALLOW with OFF_DELIVERY_UNCONFIRMED warning]
    W --> T[Simulation transport records OFF]
    T --> A[Audit links evaluation; no done ack fabricated]
```

OFF is permitted while the kill switch is active, while concurrency is full,
without moisture/reservoir data and with an offline node. Delivery evidence is
explicitly `delivery_confirmed=false`; an offline node is a WARN, not a claim
that a physical pump stopped.

## Gateway rules

- Every S-12 ON dispatch passes `dispatch_simulated` → `safety.authorize`.
- `_retry` calls `safety.authorize` again before transport.
- A missing gateway creates a default `SafetyService` with `UNKNOWN` kill-switch
  state and live context, so ON fails closed and is audited.
- A non-simulated transport is rejected at `ActuationService` construction and
  again if the transport does not confirm simulation.
- The gateway lock covers context retrieval, rule evaluation, audit insert and
  command reservation update. Two simultaneous requests cannot both observe the
  same stale concurrency count and both pass.
- If context changes before dispatch or retry, the fresh evaluation decides. A
  failed reevaluation, missing evidence or exception blocks.
- No caller flag (`safety_passed`, force flags, kill-switch override) exists.
- S-12 command lifecycle statuses and acknowledgement transitions are unchanged.
