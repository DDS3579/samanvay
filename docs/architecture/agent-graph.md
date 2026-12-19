# S-22 Agent Graph Architecture

## Purpose

S-22 adds one authoritative orchestration graph for automatic decisions in Samanvay. The graph is built with LangGraph `StateGraph` and runs a fixed sequence of eleven nodes:

`observe → forecast → irrigation_agent → climate_agent → crop_agent → soil_agent → arbiter → safety → act → explain → log`

The graph is an orchestrator, not a new decision engine. It consumes the real S-10 urgency outputs, calls the real S-11 deterministic allocator, routes every ON request through the authoritative S-14 safety gateway, and executes only through the existing S-12 actuation service on the isolated simulation transport. No node calls an LLM, publishes MQTT directly, or holds an actuator handle.

## Authoritative execution path

| Path | Role |
| --- | --- |
| `AgentGraphService` (`backend/app/agents/service.py`) | The single scheduled automatic decision path. The background `AgentCycleMonitor` starts only outside `app_env="test"` and never overlaps cycles. |
| `POST /api/agents/run` | Runs one bounded, isolated decision cycle on demand (tests, operator trigger from the Agents page). |
| `AllocationService.preview()` (`/api/allocation/preview`) | Preview-only S-11 plan for dashboards. It calls the same `AllocationService.build_plan()` but never dispatches. |
| `ControlService` manual endpoint | Existing operator OFF/ON manual path. Not replaced by the graph. |

There is no second automatic control loop. `act` calls `ActuationService.convert_plan(..., dispatch=True)` only in `AUTO` mode and only for safety/control-approved allocated ON requests.

## Complete LangGraph execution

```mermaid
flowchart LR
    START([START]) --> observe
    observe --> forecast
    forecast --> irrigation_agent
    irrigation_agent --> climate_agent
    climate_agent --> crop_agent
    crop_agent --> soil_agent
    soil_agent --> arbiter
    arbiter --> safety
    safety --> act
    act --> explain
    explain --> log
    log --> END([END])
```

## Node responsibilities at a glance

| Node | Reads/uses | Produces | Never does |
| --- | --- | --- | --- |
| `observe` | `WorldState.snapshot()`, S-15 control status, simulation reservoir status | Frozen world snapshot, `snapshot_ref`, provenance, mode/drought/kill-switch policy, resource volume | Fabricates missing volume or sensor values |
| `forecast` | S-17 `ForecastService`, S-20 `ReservoirForecastService`, S-19 `WeatherService.feature` | Compact forecast map, reservoir forecast, weather feature, explicit unavailable reasons | Converts unavailable forecasts to zero or creates a second forecast model |
| `irrigation_agent` | Frozen snapshot, S-10 `UrgencyService.evaluate_all`, forecast and rain context | Validated irrigation proposals with urgency, request litres, reasons, evidence and quality limits | Changes the S-10 formula or issues commands |
| `climate_agent` | Valid calibrated/direct environmental observations and weather feature | Observation-only proposal (air temperature, humidity, rain probability) or unavailable result | Implements S-26 climate rules or thresholds |
| `crop_agent` | Interface only | Explicit `unavailable` proposal with `CROP_AGENT_NOT_CONFIGURED` | Invents crop thresholds or recommendations (S-26 owns these) |
| `soil_agent` | Calibrated soil observations | Explicit `unavailable` proposal with `SOIL_AGENT_NOT_CONFIGURED`; reports honest observation limits | Invents nutrients or fertilizer recommendations (S-27 owns these) |
| `arbiter` | S-11 `AllocationService.build_plan`, urgency payload, resource observation, simulation-scaled policy | Existing S-11 plan format and per-farm reasons | Lets proposals, confidence or LLM scores override allocation rules |
| `safety` | Real S-14 `SafetyService.authorize` per allocated ON and `ControlService.authorize_command` | Evaluations, rule results, outcomes (ALLOW/CLAMP/BLOCK), control eligibility | Treats unknown safety inputs as passed or bypasses S-14 |
| `act` | `SafetyResult` eligibility, mode, S-12 `ActuationService.convert_plan` | Command lifecycle records and honest dispatch/completion counters | Reports dispatch as confirmed completion or uses production MQTT/hardware |
| `explain` | Only values in graph state | Deterministic template explanation and advisory items | Calls an LLM (S-23/S-24 own LLM explanation and grounding) |
| `log` | Complete graph state | Validated immutable `decision_cycles` record and `decision`/`advice_new` events | Rewrites history or duplicates telemetry |

## Proposals versus decisions versus commands

The three layers are stored in separate graph-state fields and shown separately on the Agents page:

1. **Proposals** (`proposals`): advisory structured outputs from agents. They cannot allocate water or call actuation.
2. **Decision** (`plan`, `safety`): deterministic S-11 allocation preview plus S-14/control eligibility evaluation.
3. **Commands** (`commands`): S-12 lifecycle records created only for approved `AUTO` commands on the simulation transport. `dispatched` does not imply `confirmed_complete`; only a `done` acknowledgement sets `DONE`.

## Simulation and provenance

- `observe` reads the simulation reservoir volume and capacity only when `SimulationService.status()` reports `provenance == "SIMULATED"` and a valid reservoir payload. Otherwise the resource volume is unavailable and is never invented.
- When the simulation tank capacity differs from the pack capacity, the arbiter scales the pack reserve ratio to the tank capacity (the S-21 benchmark convention) and runs the real S-11 allocator with that policy override.
- Hardware mode has no simulation reservoir, so the graph reports unavailable resource data and fail-closed safety behaviour.
- `AGENT_GRAPH_VERSION = "s22-1.0.0"`.

## Execution isolation and locking

- Every call to `AgentGraphService.run_cycle()` creates a new cycle ID (`dec-<uuid>`) and fresh initial graph state. LangGraph state is never shared across cycles.
- A non-blocking process lock rejects overlapping runs with `CYCLE_IN_PROGRESS` / HTTP 409.
- Repeated explicit `cycle_id` values return the stored record with `already_recorded: true` and never rewrite or duplicate history.
- `AgentCycleMonitor` is the only automatic scheduler and interval (30 s default). Tests run with `app_env="test"` and no monitor.
