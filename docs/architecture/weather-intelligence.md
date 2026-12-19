# S-22A Weather Intelligence Architecture

## Purpose and scope

Weather intelligence is the deterministic analysis layer between the existing
S-19 normalized weather forecast and the existing S-22 Climate Agent. It turns
normalized hourly forecasts into rainfall, temperature and trend features and
into structured, evidence-backed insights.

It is implemented in `backend/app/weather/intelligence.py` and is consumed by:

- `WeatherService.payload()` (S-19) which adds `weather_intelligence` and
  `insights` to the existing `/api/weather` response and `weather_update`
  WebSocket event.
- `AgentGraphNodes.forecast()` which analyzes either the S-19 payload or the
  deterministic simulator forecast and stores the result in graph state.
- `AgentGraphNodes.climate_agent()` which creates advisory Climate Agent
  proposals from active insights and preserves provenance and timestamps.

There is no second weather provider and no second agent graph. S-19's
Open-Meteo provider, cache, freshness states and six-hour rain feature are
unchanged.

## Pipeline

```mermaid
flowchart LR
    A[Open-Meteo HTTP via S-19 OpenMeteoProvider] --> B[normalize_open_meteo_payload]
    B --> C[WeatherForecastData normalized hourly]
    C --> D[WeatherService cache TTL 1800s / stale 7200s]
    D --> E[Existing S-19 payload and six-hour rain feature]
    E --> F[S-22A analyze_weather_payload]
    S[Simulator WeatherModel deterministic forecast] --> F
    F --> G[Rainfall intelligence]
    F --> H[Temperature intelligence]
    F --> I[Trend analysis]
    G --> J[Structured insights with evidence and provenance]
    H --> J
    I --> J
    J --> K[S-22 forecast state and Climate Agent]
    J --> L[/api/weather and weather_update events]
    K --> M[Advisory climate proposals]
```

The simulator payload is selected by the graph only while a simulated scenario
is active or paused and only when its `simulated` provenance is explicit. A
live Open-Meteo forecast cannot silently replace scenario weather, and
simulator weather is labelled `provider: "simulator"`, `simulated: true`,
`provenance: "SIMULATED"` and `source: "Simulator (<scenario>)"`.

## Input contract

The input is a normalized payload with:

- `status` / `freshness`: `LIVE`, `CACHED`, `STALE`, `UNAVAILABLE` or `ERROR`.
- `hourly`: list of periods with `timestamp`, `temperature_c`,
  `precipitation_probability_pct` and `precipitation_mm`. Values are already
  normalized to `°C`, `%` and `mm` by S-19.
- `current` (optional nearest hour), `location`, `coordinates`, `provider`,
  `source`, `simulated`, `forecast_created_at`, `cache_age_s`, `stale_after_s`.
- Optional `hourly_units` / explicit units: if present, only `°C`/`C`,
  `%` and `mm` are accepted. Any other unit returns an explicit
  `status: "invalid"` result with `reason: "INVALID_UNITS"`.

Null precipitation probability or amount is kept null. It is never converted
to zero. Invalid numeric values, duplicate timestamps or malformed timestamps
return an explicit invalid result.

## Freshness and unavailable handling

- `STALE`, `UNAVAILABLE`, `ERROR` and disabled payloads produce
  `available: false`, `insights: []`, an explicit `provider_issue` with
  `category: "provider_issue"` and `is_weather_risk: false`, and an unavailable
  rainfall/temperature object. No weather-risk insight is generated from
  missing or stale data.
- Provider failures are therefore separated from actual weather risks.
- A cached forecast (`CACHED`) is usable but labelled `provenance: "CACHED"`;
  it is never presented as live.
- `freshness` preserves provider status, data state, forecast creation time,
  age and stale flag. Insights copy the relevant freshness, source and
  provenance.

## Rainfall derivation

```mermaid
flowchart TD
    A[Hourly periods from current hour start] --> B[Next 6 periods]
    A --> C[Next 12 periods]
    A --> D[Next 24 periods]
    B --> E[Max hourly probability 6h, separate from amount]
    B --> F[Sum precipitation_mm 6h]
    C --> G[Sum precipitation_mm 12h]
    D --> H[Sum precipitation_mm 24h and max 24h probability]
    A --> I[Top probability hours]
    A --> J[Contiguous significant hours >= probability threshold or mm >= 0.1]
    J --> K[Rainfall start/end windows]
    E --> L[Outlook: forecast / unlikely / unavailable]
    F --> L
    G --> M[Low-rainfall outlook uses 24h probability and 24h amount]
    H --> M
    M --> N[Low rainfall insight: not a drought declaration]
```

- Maximum six-hour probability is the maximum of the six individual hourly
  probabilities, matching S-19's existing derivation. It is not a combined
  probability of any rain.
- Expected precipitation is the sum of forecast millimetres over complete
  6, 12 and 24 hour windows. If any required period is missing or null, the
  amount is unavailable with `MISSING_PRECIPITATION_AMOUNT` or
  `INSUFFICIENT_HOURLY_PERIODS`; it is not treated as zero.
- Probability and amount are always separate fields. A 90% probability with
  0 mm stays 90% and 0 mm.
- Outlook is `forecast` when the 6-hour maximum probability reaches the
  configured rainfall probability threshold or the 6-hour expected amount
  reaches the configured meaningful precipitation threshold. It is `unlikely`
  when valid data exists and neither threshold is met, and `unavailable` when
  the six-hour data needed for the outlook is unavailable.
- A rainfall window is a contiguous run of hours with probability at or above
  the configured threshold or forecast precipitation at or above 0.1 mm/h.
  Windows are bounded to the next 24 hours.
- All summaries say a forecast is not confirmed rainfall.

## Temperature derivation

```mermaid
flowchart LR
    A[Current nearest valid temperature] --> E[Temperature summary]
    B[Mean/min/max of next 6 valid hours] --> E
    C[Mean/min/max of next 12 valid hours] --> E
    D[Daily min/max over next 24 hours] --> E
    F[Mean hours 6-12 minus mean hours 0-6] --> G{abs change vs threshold}
    G -->|>= rise threshold| H[temperature_rise]
    G -->|<= -drop threshold| I[temperature_drop]
    G -->|otherwise| J[stable]
    K[Max over heat window vs configured heat threshold] --> L[heat_conditions]
```

- `current_c` uses the payload `current` value when valid, otherwise the
  nearest valid upcoming hourly temperature.
- `expected_6h_c` and `expected_12h_c` are the mean of valid forecast hours in
  those windows; min and max are also preserved. Daily min/max use the next 24
  forecast hours.
- The six-hour trend compares the mean of the first 6-hour block with the mean
  of the following 6-hour block. Changes at or above the configured rise/drop
  threshold create `temperature_rise` / `temperature_drop`.
- Heat conditions use configurable temperature thresholds. There are no
  crop-specific heat limits in S-22A; those belong to S-26.

## Trend analysis and thresholds

Trends are computed over documented 6-hour blocks to avoid minor hourly noise:

| Trend | Evaluation window | Trigger |
| --- | --- | --- |
| `rain_probability_increasing` / `decreasing` | max of next 6 h vs max of hours 6-12 | absolute difference >= `rain_probability_change_pct` (default 20 points) |
| `rainfall_window_approaching` | next 12 h, first 6 h not currently significant | a significant window starts after the current hour and within 12 h |
| `temperature_rise` / `temperature_drop` | mean hours 0-6 vs mean hours 6-12 | change >= `temperature_rise_c` / <= `-temperature_drop_c` (default 4 °C) |
| `precipitation_absent` | next 24 h | max 24 h probability < 25% and expected 24 h amount < 0.5 mm |
| `provider_data_stale` | payload freshness | `STALE` / provider issue, kept separate from risk insights |

Thresholds are loaded from `packs/irrigation.yaml` under
`policy.weather_intelligence` by `load_weather_intelligence_config()`. Invalid
pack values fall back to defaults for the affected field and record an error
in the config; they never raise into a weather request.

## Structured insight schema

Each insight contains:

- `id`: deterministic `wi-` SHA-256 prefix over type, location, provider,
  simulation flag, supporting timestamps and evidence values.
- `type`, `severity` (`low`, `medium`, `high`), `status` (`active`).
- `created_at`, `valid_from`, `valid_until`, `expires_at`.
- `location` (name, timezone, latitude, longitude).
- `supporting_timestamps` and `evidence` with separate numeric values.
- `units` for the evidence fields (for example `%`, `mm`, `°C`).
- `source`, `provider`, `provenance`, `simulated`, `freshness`.
- `confidence`: deterministic evidence status and method with
  `percentage: null`; no confidence percentage is invented.
- `evidence_quality`: `valid`, `partial`, `stale` or `unavailable`.
- `summary`, `reason_codes`.

Active insights are deduplicated by ID and filtered by `valid_until` in
`active_insights()`. Insights expire at `valid_until`; a newer forecast
replaces an older insight list on the dashboard. Forbidden insight types
(`drought`, `drought_declaration`, `irrigation_command`) are filtered out and
are never generated.

## Example insights

Simulated rain forecast (illustrative values from the simulator):

```json
{
  "id": "wi-4f4e...deterministic",
  "type": "rainfall_opportunity",
  "severity": "high",
  "created_at": 1767225600,
  "valid_until": 1767247200,
  "location": {"name": "Simulated site (rain_forecast)", "timezone": "UTC"},
  "supporting_timestamps": [1767225600, 1767229200, 1767232800],
  "evidence": {
    "max_probability_pct": 80.0,
    "expected_precipitation_mm": 15.0,
    "expected_precipitation_12h_mm": 15.0,
    "expected_precipitation_24h_mm": 15.0
  },
  "units": {"max_probability_pct": "%", "expected_precipitation_mm": "mm"},
  "source": "Simulator (rain_forecast)",
  "provider": "simulator",
  "provenance": "SIMULATED",
  "simulated": true,
  "freshness": {"status": "LIVE", "data_state": "simulated"},
  "confidence": {"status": "evidence_based", "percentage": null},
  "status": "active"
}
```

Low rainfall outlook from a dry forecast has type `low_rainfall_outlook`,
severity `low`, `expected_precipitation_mm_24h`, and a summary that states it
is a short-term outlook and **not a drought declaration**.

## Limitations

- Open-Meteo is accessed only by the existing S-19 provider. Tests use mocked
  payloads or the deterministic simulator; no live network result is claimed.
- Forecasts are not observations and never replenish the reservoir.
- No crop-specific thresholds, no drought activation, no automatic irrigation
  delays and no alternative rain-discount formula are calculated here.
