# S-22A Weather Intelligence Scenario Evidence

This evidence file records deterministic simulator results produced by
`sim.engine.weather.WeatherModel` and analyzed by
`backend.app.weather.intelligence.analyze_weather_payload`. These are
**simulated** results labelled `provenance: "SIMULATED"`; they are not live
Open-Meteo observations. Live integration is only wired through the existing
S-19 provider and is tested with mocked/cached payloads offline.

## Scenario configuration summary

| Scenario | Seed | Forecast environment | Relevant S-22A state |
| --- | --- | --- | --- |
| `normal_week` | scenario YAML | Clear forecast initially; forecast of 65% / 1.2 mm/h for 2 h starting at 252000 s immediately before the actual rain event at 259200 s | Low rainfall outlook early; approaching/forecast opportunity around virtual hour 70 |
| `drought` | scenario YAML | No forecast rain, no actual rain, warm 22-39 °C | `low_rainfall_outlook` ("not a drought declaration"), no drought type |
| `heatwave` | scenario YAML | +10 °C heatwave from 43200 s for 43200 s | `heat_conditions` and `temperature_rise` at 21600 s |
| `rain_forecast` | 505 | 0-6 h: 80% / 2.5 mm/h; 18-21 h: 75% / 3.0 mm/h; separate actual rain at 86400 s | High probability opportunity at 0 h, changed low forecast and approaching window at 36000 s, high again at 50400 s |
| `sensor_failure` | 909 | Clear forecast with simulated STALE window at 36000-39600 s and UNAVAILABLE window at 108000-109800 s | Explicit stale and unavailable results with no weather-risk insights |

## Deterministic insights observed in tests

### Rain forecast

- At simulation elapsed 0 s (`now = start_epoch_s`):
  - `rainfall.outlook = "forecast"`
  - `max_probability_6h_pct = 80.0`
  - `expected_precipitation_6h_mm = 15.0`
  - `rainfall_opportunity` severity `high` with
    `evidence.max_probability_pct = 80.0` and
    `evidence.expected_precipitation_mm = 15.0`
  - summary states the forecast is not confirmed rainfall
  - `provenance = "SIMULATED"`, `simulated = true`
- At elapsed 36000 s (10 h):
  - first high-probability forecast window has passed; next 6 h probability
    is below the 60% outlook threshold
  - `rainfall_window_approaching` appears with
    `hours_until_start = 8.0` for the window starting at 64800 s
  - insight list differs from elapsed 0 s, showing forecast changes over time
- At elapsed 50400 s (14 h):
  - maximum 6 h probability returns to 75.0
  - a new `rainfall_opportunity` insight is present
- Actual rain remains a separate simulated event at 86400 s and never enters
  the forecast payload.

### Heatwave

- At elapsed 21600 s (6 h):
  - the following 6-hour temperature block overlaps the +10 °C heatwave
    starting at 43200 s
  - `temperature.trend_direction = "rising"`
  - `temperature.heat_conditions = true`
  - insights contain `heat_conditions` and `temperature_rise`
  - heat summary refers to supporting heat-related water-demand context and
    explicitly says it is not a crop-specific limit or evapotranspiration
    estimate

### Drought

- At elapsed 21600 s:
  - `rainfall.low_rainfall_outlook = true`
  - `rainfall.outlook = "unlikely"`
  - `low_rainfall_outlook` insight summary contains
    "not a drought declaration"
  - no insight has type `drought`

### Sensor failure

- At elapsed 0 s: forecast status `LIVE`, weather intelligence available.
- At elapsed 36600 s (inside STALE window):
  - payload status `STALE`
  - intelligence `status = "stale"`, `available = false`, `insights = []`
  - `provider_issue.type = "forecast_stale"`, `category = "provider_issue"`,
    `is_weather_risk = false`
- At elapsed 108600 s (inside UNAVAILABLE window):
  - payload status `UNAVAILABLE`
  - intelligence `available = false`, `insights = []`
  - `provider_issue.type = "forecast_unavailable"`

### Normal week

- All five scenarios were checked for deterministic identical forecasts and
  insights for the same scenario, seed and simulation time.
- Early in `normal_week`, the absence of forecast rain yields a low rainfall
  outlook; the later 65% forecast window is detected as the forecast advances.

## Graph and climate proposal evidence

The full-graph test runs the existing S-22 LangGraph service against the
deterministic `rain_forecast` simulator scenario with no S-19 live provider.
Observed results:

- `forecast.weather_intelligence.provenance = "SIMULATED"`
- `forecast.weather_intelligence.provider = "simulator"`
- `forecast.weather_intelligence.source` starts with
  `"Simulator (rain_forecast)"`
- `forecast.weather_insights` contains a `rainfall_opportunity` insight
- Climate proposals include system and farm-specific `rainfall_opportunity`
  proposals with recommendations and evidence
- All weather proposals carry `issues_command: false`,
  `changes_allocation: false`, `bypasses_safety: false`, and
  `advisory_only: true`
- The run produces no commands and no allocation preview execution
- Explanation context includes the same simulated weather-intelligence status,
  active insights and the S-10 `weather_adjustment` status

Climate Agent evidence storage keeps weather evidence and recommendation
separate. Farm-specific rainfall proposals are associated with active farms
from the world snapshot under the shared configured site location.
Farm-specific heat proposals require valid soil observations below the
configured target; without that evidence, only the system-level heat proposal
is produced.

## Freshness and unavailable cases covered by automated tests

- `normal_week`, `drought`, `heatwave`, `rain_forecast`, `sensor_failure`
  all produce deterministic simulated forecast payloads.
- Stale and unavailable windows in `sensor_failure` return explicit
  unavailable results.
- Provider `ERROR` and disabled/missing weather return explicit provider
  issues separate from weather risks.
- Invalid units (`°F`) and invalid hourly values/timestamps return explicit
  invalid results.
- Null precipitation values never become zero amounts.
- Repeated insight IDs are deduplicated; expired insights are filtered by
  `valid_until`.
- Identical inputs and timestamps give identical insight IDs and payloads.
