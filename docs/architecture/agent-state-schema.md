# S-22 Agent State Schema

## State model

`AgentGraphState` is the typed LangGraph state (`backend/app/agents/state.py`) and `GraphStateModel` is the strict Pydantic model used to validate the complete state at the log node and service boundary (`backend/app/agents/schemas.py`). Extra fields are forbidden and non-finite numbers are rejected.

### Required fields

- `world`: frozen World State snapshot from the observe node (or `null` if observe failed).
- `forecast`: S-17 farm forecasts, S-20 reservoir forecast, S-19 weather feature, provenance and unavailable reasons.
- `policy`: pack, operating mode, drought state, kill-switch state, control availability and `llm_enabled: false`.
- `proposals`: validated structured agent proposals (advisory only).
- `plan`: real S-11 allocation plan in the existing allocator format.
- `safety`: authoritative S-14/control-gate evaluations and outcomes.
- `explanation`: deterministic template explanation payload.
- `advice`: advisory items payload; never executable commands.

### Cycle, provenance and observability fields

- `cycle_id`, `trigger`, `status` (`running | completed | partial | failed`)
- `started_at`, `started_monotonic` (internal, stripped from public/persisted payloads), `observed_at`, `executed_at`, `finished_at`, `duration_ms`
- `active_node`, `mode`, `provenance`, `snapshot_ref`
- `resource` (simulation reservoir observation or explicit unavailable reason)
- `urgency` (frozen S-10 payload)
- `commands` (S-12 lifecycle outcomes)
- `node_results` (per-node status, timing, structured summary, error)
- `errors` (explicit typed errors: `{node, code, message}`)

`node_results`, `proposals` and `errors` use additive LangGraph reducers so one agent failure cannot erase other node results or the rest of the decision history. Per-cycle state is a fresh dictionary passed to `StateGraph.invoke()`.

## State flow

```mermaid
stateDiagram-v2
    [*] --> Initial
    Initial --> Observed: observe (world, policy, resource)
    Observed --> ForecastReady: forecast (forecast map + provenance)
    ForecastReady --> AgentProposals: irrigation, climate, crop, soil
    AgentProposals --> Allocated: arbiter -> S-11 plan
    Allocated --> SafetyEvaluated: safety -> S-14 + S-15 gate
    SafetyEvaluated --> CommandsRecorded: act -> S-12 simulation
    CommandsRecorded --> Explained: explain -> deterministic template
    Explained --> Persisted: log -> decision_cycles record
    Persisted --> [*]

    Observed --> Partial: snapshot/control error
    ForecastReady --> Partial: forecast error recorded
    AgentProposals --> Partial: proposal rejected / agent error isolated
    Allocated --> Partial: urgency or allocator unavailable
    SafetyEvaluated --> Partial: safety gateway unavailable (fail closed)
    CommandsRecorded --> Partial: actuation error recorded
    Partial --> Explained: remaining nodes still run
```

## Structured proposal schema

Every proposal validates against `AgentProposal`:

| Field | Type / rule |
| --- | --- |
| `agent` | `irrigation | climate | crop | soil` |
| `target_type` | `farm | reservoir | environment | system` |
| `target_id` | non-empty, max 64 chars, must exist in allowed targets for that type |
| `proposal_type` | `irrigation | climate_observation | crop_advisory | soil_advisory` |
| `proposed_values` | strict numeric/enum object: `request_l` (0..1e6), `urgency` (0..1), `band`, `moisture_pct` (0..100), `air_temperature_c` (-100..100), `humidity_pct` (0..100), `rain_probability_pct` (0..100); all must be finite |
| `reason_codes` | string list |
| `evidence` | supporting observations from the frozen cycle snapshot |
| `forecast_refs` | relevant forecast references or explicit unavailable reason |
| `evidence_quality` | `valid | partial | unavailable | invalid` |
| `provenance` | non-empty (e.g. `SIMULATED`, `PHYSICAL`, `UNKNOWN`, `MIXED`) |
| `timestamp` | finite epoch seconds |
| `status` | `valid | unavailable | rejected | error` |
| `validation_errors` | string list from schema/target validation |

### Validation rules

- Unknown farm/resource identifiers are rejected (`UNKNOWN_TARGET:...`).
- Non-finite numbers (`NaN`, `±Inf`) are rejected by `allow_inf_nan=False` and explicit validators.
- A `valid` irrigation proposal needs an S-10 urgency value; a positive `request_l` needs `valid` evidence quality and a moisture value.
- `valid` irrigation proposals cannot use mismatched proposal types.
- `crop` and `soil` agents cannot produce `valid` proposals while their verified knowledge bases are not configured.
- Validation failures become an explicit `rejected` proposal plus a typed graph error, while other agents continue.
- No schema field represents MQTT, a publish callback, a transport, or an actuator command. Extra fields such as `command` are rejected.

### Example valid irrigation proposal

```json
{
  "agent": "irrigation",
  "target_type": "farm",
  "target_id": "farm_a",
  "proposal_type": "irrigation",
  "proposed_values": {
    "request_l": 25.0,
    "urgency": 0.87,
    "band": "critical",
    "moisture_pct": 22.0
  },
  "reason_codes": ["critical", "ttc_2.0h", "below_target"],
  "evidence_quality": "valid",
  "provenance": "SIMULATED",
  "timestamp": 1767225600.0,
  "status": "valid"
}
```

### Example honest unavailable proposal

```json
{
  "agent": "crop",
  "target_type": "system",
  "target_id": "crop",
  "proposal_type": "crop_advisory",
  "proposed_values": {},
  "reason_codes": ["CROP_AGENT_NOT_CONFIGURED"],
  "evidence": {
    "knowledge_base_available": false,
    "note": "S-26 owns the crop knowledge base and planner."
  },
  "evidence_quality": "unavailable",
  "provenance": "SIMULATED",
  "status": "unavailable"
}
```

## Persisted decision record

`DecisionCycleRecord` stores one immutable row in `decision_cycles` with indexed columns (`cycle_id`, `ts`, `status`, `mode`, `trigger`, `provenance`, `duration_ms`, `world_timestamp`, `snapshot_ref`, `final_decision_status`) and the complete JSON `payload`. The record includes initial world snapshot/reference, forecast inputs and provenance, every agent proposal, unavailable/rejected results, errors, urgency input, S-11 plan and reasons, S-14 evaluations/rule results, S-12 command lifecycles, explanation and source, graph duration and final status. History is insert-only: existing `cycle_id` rows are returned unchanged and never rewritten.
