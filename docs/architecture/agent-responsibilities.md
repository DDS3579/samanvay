# S-22 Agent Responsibilities

## Agent responsibility map

```mermaid
flowchart TB
    subgraph Advisory["Agent proposals (advisory only)"]
        IR["irrigation_agent\nS-10 urgency + forecast context\nrequest litres, evidence, limits"]
        CL["climate_agent\nenvironmental observations\nno S-26 thresholds/rules"]
        CR["crop_agent\ninterface only\nunavailable: CROP_AGENT_NOT_CONFIGURED"]
        SO["soil_agent\ncalibrated soil observations\nunavailable: SOIL_AGENT_NOT_CONFIGURED"]
    end

    subgraph Deterministic["Authoritative deterministic services"]
        AR["arbiter\nreal S-11 AllocationService.build_plan\nbudget + drought + demand + eligibility"]
        SF["safety\nreal S-14 SafetyService.authorize\nplus S-15 ControlService gate"]
        AC["act\nreal S-12 ActuationService.convert_plan\nsimulation transport only"]
    end

    IR --> AR
    CL --> AR
    CR --> AR
    SO --> AR
    AR --> SF
    SF --> AC
```

## Irrigation agent

- Calls the existing S-10 `UrgencyService.evaluate_all()` with the frozen decision-cycle snapshot, S-17 forecast map and S-19 rain observation.
- Uses the active pack's consumer target and `consumer_need()` conversion to compute a proposed `request_l` only when urgency is scored, moisture is calibrated/valid and finite.
- Emits structured proposals with urgency score/band, moisture, trend, rain, watering, reason codes, forecast references, evidence quality and provenance.
- Reports missing calibration, stale/invalid moisture, insufficient urgency data or unavailable forecast honestly as `unavailable` proposals with explicit codes.
- Never changes the S-10 formula and never issues actuator commands.

## Climate agent

- Reads valid environmental measurements from the frozen world snapshot (air temperature, humidity, soil temperature) and the valid S-19 weather feature when available.
- Produces a `climate_observation` proposal containing only observed/provided values such as `air_temperature_c`, `humidity_pct`, and `rain_probability_pct`.
- Does not apply threshold/risk rules or a crop-planning knowledge base; those belong to S-26. When no environmental observation or weather feature is available, returns `status: unavailable` with explicit reasons.

## Crop agent

- Implements the graph node and structured proposal interface.
- No verified crop knowledge base exists in this repository, so the agent never invents crop requirements, thresholds, or recommendations.
- Always returns `status: unavailable` with reason `CROP_AGENT_NOT_CONFIGURED` and evidence `knowledge_base_available: false`. S-26 owns the complete crop knowledge base and planner.

## Soil agent

- Implements the graph node and structured proposal interface.
- Reports calibrated soil observations from the snapshot honestly, when present, and records that verified soil advisory rules and nutrient measurements are unavailable.
- Always returns `status: unavailable` with reason `SOIL_AGENT_NOT_CONFIGURED`; it never fabricates nutrient values or fertilizer recommendations. S-27 owns detailed soil advice.

## Arbiter: deterministic allocation

- Consumes the real S-10 urgency payload, frozen world resource observation and validated proposals only as context; proposals and confidence scores cannot override allocation rules.
- Calls the real `AllocationService.build_plan()`, which delegates to the pure S-11 `allocate()` implementation, so the plan format, `plan_id`, consumer entries, budget and reasons match the existing pipeline for identical inputs.
- Respects available water budget, reserve floor, drought `critical_only` policy (from `ControlService.drought_policy()`), active/reserved deployment eligibility, ranking and demand rules.
- Unknown farms receive no allocation; reserved farms remain reserved.
- For simulation, volume/capacity come from runtime status only when provenance is `SIMULATED`; reserve ratio is scaled to tank capacity as in S-21. No resource volume is invented.

## Safety and control interaction

```mermaid
sequenceDiagram
    participant AR as arbiter (S-11)
    participant SF as safety node
    participant S14 as SafetyService (S-14)
    participant S15 as ControlService (S-15)
    participant ACT as act node
    participant S12 as ActuationService (S-12)
    participant SIM as Simulation transport

    AR->>SF: allocated ON entries (plan PREVIEW)
    loop each allocated ON
        SF->>S14: authorize(SafetyCommandRequest, origin=automatic)
        S14-->>SF: ALLOW / CLAMP / BLOCK + rules + evaluation_id
        SF->>S15: authorize_command(source=automatic, command=on)
        S15-->>SF: allowed + control code/detail
        SF->>SF: dispatch_eligible = safety ALLOW/CLAMP AND control allowed
    end
    alt blocked, control-blocked, or mode != AUTO
        SF-->>ACT: evaluations with not eligible / not dispatchable
        ACT->>ACT: record SAFETY_BLOCK / CONTROL_BLOCK / NOT_DISPATCHED\nnever call S-12
    else eligible in AUTO
        ACT->>S12: convert_plan(plan subset, dispatch=True)
        S12->>S14: re-evaluate safety at dispatch (authoritative)
        S12->>S15: control gate at dispatch
        S12->>SIM: simulated ON command (deterministic cmd_id)
        SIM-->>S12: acknowledgements / done
        S12-->>ACT: created / dispatched / blocked / rejected
        ACT->>S12: read persisted command lifecycle
    end
```

- Every proposed ON command reaches S-14. Missing or failing safety gateway, missing control service, kill switch unknown/active, MANUAL/OBSERVE mode, or drought critical-only restrictions fail closed.
- Clamped durations and BLOCK outcomes are preserved in safety evaluations and command outcomes.
- OFF stop semantics are unchanged; the graph never creates OFF requests. OFF commands continue through the existing S-14 stop path.

## Command execution path

```mermaid
flowchart TD
    A["Allocated ON entry\n(allocated=true, eligible=true, litres>0)"] --> B{"S-14 outcome\nand S-15 control gate"}
    B -- "BLOCK" --> C["lifecycle BLOCKED_BY_SAFETY\nno S-12 call"]
    B -- "not dispatch_eligible" --> D["lifecycle CONTROL_BLOCKED\nno S-12 call"]
    B -- "eligible" --> E{"Operating mode"}
    E -- "OBSERVE / MANUAL / other" --> F["lifecycle NOT_DISPATCHED\nno S-12 call"]
    E -- "AUTO" --> G["S-12 convert_plan\nsimulation transport only"]
    G --> H{"S-12 result"}
    H --> I["CommandRecord persisted\ncmd_id deterministic, idempotent"]
    I --> J["DISPATCHED_SIMULATED\nack received/started\nconfirmed_complete=false"]
    J --> K["DONE after done ack\nconfirmed_complete=true"]
    H --> L["CANCELLED / failed\nfailure_reason recorded"]
```

- Command IDs use `command_id_for(plan_id, node_id, actuator, "on")` so replays are idempotent and match S-12 conventions.
- `dispatched` reflects an actual S-12 dispatch attempt or ack state; `confirmed_complete` is true only for lifecycle `DONE`.
- No production MQTT client or physical hardware control is created by the graph; `simulation_only` and `execution_status: SIMULATED` are recorded.

## Explain and log

- `explain` builds a deterministic template explanation from current graph state only: system-level summary, per-farm allocation reasons, safety blocks/warnings, weather/forecast context, command outcome counts, and advisory items marked `proposal_only`/`executed: false`. No LLM is called.
- `log` formats and validates the complete record, writes the immutable `decision_cycles` row, and emits `decision` and `advice_new` events. Agent errors are preserved in `errors` and `status` becomes `partial` or `failed` without losing other results.
