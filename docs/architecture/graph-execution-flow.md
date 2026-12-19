# S-22 Graph Execution Flow

## End-to-end flow

```mermaid
flowchart TD
    T["Trigger\nPOST /api/agents/run or AgentCycleMonitor"] --> L{"Process cycle lock\nand cycle_id uniqueness"}
    L -- "running" --> B["Return busy / HTTP 409\nno duplicate loop"]
    L -- "existing cycle_id" --> E["Return stored record\nalready_recorded=true"]
    L -- "acquired" --> I["Fresh isolated initial state\ncycle_id dec-<uuid>"]
    I --> O["observe\nWorldState.snapshot + mode/drought/kill + simulation volume"]
    O --> F["forecast\nS-17 farms + S-20 reservoir + S-19 weather\nkeep unavailable reasons"]
    F --> IA["irrigation_agent\nS-10 urgency + proposals"]
    IA --> CA["climate_agent\nobservations only"]
    CA --> CR["crop_agent\nCROP_AGENT_NOT_CONFIGURED"]
    CR --> SO["soil_agent\nSOIL_AGENT_NOT_CONFIGURED"]
    SO --> AR["arbiter\nreal S-11 build_plan"]
    AR --> SF["safety\nreal S-14 authorize + S-15 control gate"]
    SF --> AC["act\nS-12 simulation lifecycle in AUTO only"]
    AC --> EX["explain\ndeterministic template, no LLM"]
    EX --> LG["log\nvalidate + immutable decision_cycles row + events"]
    LG --> R["Release lock, clear live execution status"]
```

## Integration with existing orchestration

- `main.py` constructs `AgentGraphService` with the same instances of S-10 urgency, S-11 allocation, S-14 safety, S-12 actuation, S-15 control, S-17 forecast, S-20 reservoir forecast, S-19 weather, simulation status and `EventManager`.
- `AgentCycleMonitor` starts a single background scheduler thread only when alerts monitoring is enabled and `app_env != "test"`. It runs a cycle immediately and then every `AGENT_CYCLE_INTERVAL_S = 30` seconds, using the graph's non-blocking lock to prevent overlap.
- `on_change` (ingest → control → urgency → allocation refresh) and manual control endpoints remain unchanged. They are not competing automatic dispatch loops.
- `AllocationService.preview()` and the graph arbiter share `build_plan()`, so there is one allocator implementation and one plan format.
- Decision records are queryable through:
  - `GET /api/agents/status`: engine, graph version, nodes, live execution state, counts and latest summary.
  - `GET /api/agents/decisions?limit=&status=&mode=`: history summaries.
  - `GET /api/agents/decisions/{cycle_id}`: full immutable decision record.
  - `POST /api/agents/run`: on-demand isolated cycle.

## Operating modes and safety enforcement

| Condition | Graph behaviour |
| --- | --- |
| `AUTO` + safety ALLOW/CLAMP + control allowed | Act node calls S-12 `convert_plan(..., dispatch=True)`; S-12 re-checks S-14/S-15 at dispatch; simulation transport only. |
| `MANUAL` | Analysis still completes; S-15 automatic gate rejects ON (`AUTO_MODE_REQUIRED`) and no S-12 dispatch happens. Manual operator commands keep their existing path. |
| `OBSERVE` | No ON dispatch. S-15 returns `OBSERVE_MODE_BLOCKS_ON`; commands are recorded as `CONTROL_BLOCKED`. |
| Kill switch active | S-14 blocks (`KILL_SWITCH_ACTIVE` / kill-switch rule) and S-15 rejects `KILL_SWITCH_ACTIVE`; no S-12 dispatch. |
| Kill switch unknown | Fail closed (`KILL_SWITCH_STATE_UNKNOWN`); no dispatch. |
| Drought active | S-11 receives `critical_only` policy from `ControlService.drought_policy()`; S-15 enforces `DROUGHT_CRITICAL_ONLY_RESTRICTION` for non-critical farms. |
| Safety gateway missing/error | ON fails closed (`SAFETY_GATEWAY_UNAVAILABLE` / `SAFETY_EVALUATION_ERROR`), command lifecycle `BLOCKED_BY_SAFETY`, never reaches S-12. |
| Unknown resource volume | S-11 plan reports `INSUFFICIENT_RESOURCE_DATA`; no allocation and no ON. |

## Error handling and unavailable agents

```mermaid
flowchart TD
    N["Node starts"] --> Q{"Dependency available and valid?"}
    Q -- "yes" --> OK["Node result status ok/valid\nappend node_result and proposals"]
    Q -- "no / exception" --> ERR["Catch at node boundary\nappend GraphError + error node_result"]
    ERR --> ISO["Do not throw away other state\nremaining nodes still run"]
    ISO --> AG{"Agent proposal valid?"}
    AG -- "yes" --> VAL["status valid\nadvisory only"]
    AG -- "missing data" --> UNAV["status unavailable\nreason codes + evidence quality"]
    AG -- "schema/target/finite failure" --> REJ["status rejected\nvalidation_errors + PROPOSAL_VALIDATION_FAILED error"]
    OK --> NEXT["Continue fixed node order"]
    VAL --> NEXT
    UNAV --> NEXT
    REJ --> NEXT
    NEXT --> LOG["log node"]
    LOG --> ST{"Any graph errors?"}
    ST -- "no" --> COMP["status completed"]
    ST -- "yes with plan + explanation" --> PART["status partial"]
    ST -- "yes without plan/explanation" --> FAIL["status failed"]
    COMP --> DB["Persist decision_cycles row"]
    PART --> DB
    FAIL --> DB
    DB --> EV["Publish decision (progress + completion)\nand advice_new"]
```

- Graph dependencies are optional in tests; a missing forecast service yields explicit unavailable field values, never zero or invented data.
- If observe fails, downstream nodes still execute in order and record unavailable/error results; the log node persists a `failed`/`partial` record.
- If the graph invocation itself raises, `AgentGraphService` builds and persists a failed record with a typed `GRAPH_EXECUTION_FAILED` error (when the database is available).
- If the log node cannot persist, the service marks the cycle failed and records `DECISION_NOT_PERSISTED`; it never claims a stored record exists.
- `CROP_AGENT_NOT_CONFIGURED` and `SOIL_AGENT_NOT_CONFIGURED` are normal unavailable results, not system failures; the cycle can still complete while these agents remain honestly unavailable.
- `climate_agent` returns `CLIMATE_OBSERVATIONS_UNAVAILABLE` when no valid environmental observation or weather feature exists.

## Observability events

The graph uses existing WebSocket event names (no new event types were added to `EVENT_TYPES`):

- `decision` with `status: "running"`: published per node with `cycle_id`, `active_node`, `node`, `node_status`, `node_result`, `timestamp`.
- `decision` completion: full decision payload plus `summary` and `timestamp`.
- `advice_new`: advisory payload (`cycle_id`, `advice`, `status`) when advice items exist.

The dashboard `useWorldData` hook dispatches these to `useAgentsStore`; realtime parsing now accepts both event names. The Agents page shows live active node progress and persisted records, with node input/output details in an expandable panel.
