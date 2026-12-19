# S-22A Climate Agent Architecture

## Role in the existing S-22 graph

The Climate Agent remains a deterministic node in the existing LangGraph
workflow. No LLM is introduced and no new orchestration graph is created. Node
order is unchanged:

`observe -> forecast -> irrigation_agent -> climate_agent -> crop_agent -> soil_agent -> arbiter -> safety -> act -> explain -> log`

`climate_agent` receives:

1. The current world snapshot's environmental observations (`air_temp_c`,
   `humidity_pct`, `soil_temp_c`).
2. The forecast node's existing six-hour weather feature (`forecast.weather`).
3. The weather snapshot, derived features and structured insights
   (`forecast.weather_snapshot`, `forecast.weather_features`,
   `forecast.weather_intelligence`, `forecast.weather_insights`).
4. Active farm identifiers and soil observations from the world snapshot.

It returns structured advisory proposals to existing graph state through the
existing `proposals` channel. No node receives an MQTT client, transport or
actuator handle.

## Execution

```mermaid
flowchart TD
    A[observe world snapshot] --> B[forecast: select S-19 or active simulator payload]
    B --> C[analyze_weather_payload: rainfall, temperature, trends, insights]
    C --> D[climate_agent]
    D --> E[climate_observation from environmental observations]
    D --> F{weather intelligence available?}
    F -->|no / stale / invalid| G[weather_uncertain unavailable proposal]
    F -->|yes| H[For each active insight]
    H --> I[System-level proposal target system]
    H --> J[Farm-specific proposal only with supporting world/location/soil context]
    E --> K[Existing _proposal validation]
    G --> K
    I --> K
    J --> K
    K --> L[proposals channel in graph state]
    L --> M[crop_agent -> soil_agent -> arbiter -> safety -> act -> explain -> log]
```

## Structured proposals

The existing `climate_observation` proposal is preserved so environmental
observations continue to be reported. S-22A adds weather-intelligence
proposals with these types:

- `rainfall_opportunity` (also used for approaching windows and rain
  probability trends)
- `low_rainfall_outlook`
- `heat_water_demand`
- `temperature_trend`
- `weather_uncertain` (always `status: "unavailable"`)

Each weather proposal includes:

- `agent: "climate"`, `target_type`, `target_id`, `proposal_type`
- `proposed_values` with numeric forecast context only
- top-level `recommendation` kept separate from `evidence`
- `evidence`: insight IDs, compact insight records, weather evidence values,
  units, source, provider, provenance, simulated flag, freshness, validity,
  advisory flags (`advisory_only: true`, `issues_command: false`,
  `changes_allocation: false`, `bypasses_safety: false`)
- `forecast_refs.weather` with supporting timestamps and insight IDs
- `evidence_quality`, `provenance`, `timestamp`, `status`, `validation_errors`

Example system proposal shape (values come from real forecast analysis):

```json
{
  "agent": "climate",
  "target_type": "system",
  "target_id": "system",
  "proposal_type": "rainfall_opportunity",
  "proposed_values": {"rain_probability_pct": 78.0, "expected_precipitation_mm": 4.2},
  "reason_codes": ["rain_expected_6h", "advisory_only_no_command"],
  "evidence": {
    "insight_ids": ["wi-..."],
    "weather_evidence": {"max_probability_pct": 78.0, "expected_precipitation_mm": 4.2},
    "source": "Open-Meteo",
    "provenance": "LIVE",
    "freshness": {"status": "LIVE", "data_state": "live"}
  },
  "recommendation": "Consider the upcoming rainfall window when reviewing irrigation needs. This is advisory only; it does not delay, start or approve irrigation.",
  "status": "valid"
}
```

## System and farm associations

- Every active weather insight produces a system-level proposal with
  `target_type: "system"`, `target_id: "system"`.
- `rainfall_opportunity` also produces farm-specific proposals for active farms
  present in the world snapshot, because all active farms share the configured
  site weather location. The association records
  `location_association: "shared_configured_site_location"`. Unknown or
  inactive farm IDs are not generated; schema validation rejects them if
  supplied directly.
- `heat_conditions` produces farm-specific `heat_water_demand` proposals only
  when the world snapshot contains a valid soil moisture observation for that
  farm and it is below the configured allocation target from
  `load_allocation_policy`. This identifies potential water stress as
  supporting context. It is not a measured evapotranspiration estimate, not a
  crop-specific threshold, and farms without valid soil evidence receive no
  farm-specific association.
- `low_rainfall_outlook` and temperature/rain-probability trends are
  system-level only. They do not claim drought and do not activate drought
  mode.

## Schema validation and safety constraints

`AgentProposal` in `backend/app/agents/schemas.py` rejects:

- unknown top-level fields such as `command`, `actuator` or `transport`
  (`extra="forbid"`)
- unknown `target_id` values
- valid climate weather proposals without insight IDs/records, weather
  evidence, source, provenance or a recommendation
- `weather_uncertain` proposals with `status: "valid"`
- crop/soil valid proposals while the knowledge bases are not configured

Every weather proposal remains advisory data. The arbiter (S-11) is still the
only allocator, the safety gateway (S-14) is still the authoritative actuator
gate, and S-12 simulation actuation is unchanged. The Climate Agent cannot
issue a command, approve or execute irrigation, change allocations, bypass
safety, change drought mode, or change the S-10 formula.

## Honest missing-weather behaviour

If weather intelligence is stale, unavailable, invalid or missing:

- no weather-risk proposals are generated
- one `weather_uncertain` system proposal is emitted with `status:
  "unavailable"`, `evidence_quality: "unavailable"`, reason codes including
  `WEATHER_INTELLIGENCE_UNAVAILABLE` and the provider reason, and a
  recommendation that states no weather-based recommendation is made
- provider issues remain marked `category: "provider_issue"` separately from
  actual weather-risk insights
- existing deterministic decisions and S-10/S-11/S-14 behaviour remain intact

## Determinism

The agent is a pure function of graph state, world snapshot, configuration and
clock. Identical state and timestamp produce identical proposal dictionaries
and insight IDs. No LLM call or random choice is used.
