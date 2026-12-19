# Weather-Aware Decision Context (S-22A)

## Boundary: intelligence informs, decisions stay authoritative

Weather intelligence supplies context to the existing decision pipeline. It
does not control the pipeline.

```mermaid
flowchart LR
    A[Weather insight] --> B[Climate Agent advisory proposal]
    A --> C[Dashboard Weather Intelligence panel]
    A --> D[Decision explanation context]
    A -.never directly changes.-> W[S-10 urgency weights and rain-discount formula]
    B -.never directly changes.-> U[S-10 urgency]
    B -.never directly changes.-> P[S-11 allocation plan]
    B -.never directly changes.-> S[S-14 safety gateway]
    B -.never directly changes.-> T[S-12 simulation commands]
    W --> U
    U --> P
    P --> S
    S --> T
    A -.never directly changes.-> R[Reservoir volume or drought mode]
    A -.never directly changes.-> K[S-26 crop thresholds]
```

Solid lines are data/context paths that exist in S-22A. Dashed lines are
explicit non-effects: no direct modification of S-10, S-11, S-12, S-14,
drought control, reservoir volume, or crop thresholds.

## S-10 rain adjustment remains unchanged

The established S-10 condition is preserved exactly in
`backend/app/engine/urgency.py`:

- discount applies only when weather probability is strictly greater than
  `policy.rain_discount.probability` (configured 60%)
- moisture must be strictly greater than `wilt + policy.rain_discount.margin`
  (configured margin 10)
- the urgency score is multiplied by the existing factor (configured 0.5)
- gap, TTC, sensitivity and wait weights are unchanged

S-22A adds no alternative rain-discount formula. The Climate Agent's insights
and recommendations are advisory and do not feed a discount calculation.

The decision record now includes `weather_adjustment` with one of:

- `applied`: at least one farm's S-10 rain adjustment applied
- `not_applicable`: weather and rain data were available but the S-10
  probability/moisture conditions were not met
- `unavailable`: weather/rain input was missing or failed
- `excluded_stale`: weather forecast was stale, so the adjustment was excluded

The object also contains per-farm details (rain probability, probability and
moisture condition flags, reason) copied from the existing S-10 output. This
only records the existing S-10 outcome; it does not recalculate it. The
explanation context includes both `weather_intelligence` and
`weather_adjustment` so the Agents page shows the weather contribution without
implying an allocation or command change.

## S-17 feature compatibility

S-17's weather feature schema and version are untouched:

- `RAIN_FEATURE_SCHEMA_VERSION` stays `"1.1.0"`
- `RAIN_PROBABILITY_FEATURE` stays `"rain_probability_6h"`
- the existing six-hour rain feature is produced by the existing S-19
  `derive_six_hour_rain()`
- S-22A's rainfall intelligence matches the same six-hour maximum probability
  but does not overwrite, retrain or re-version trained model inputs

No model is retrained on invented or stale weather. Existing S-17 artifact and
forecast tests continue to pass unchanged.

## Weather-aware irrigation context

### Rainfall opportunity

When meaningful precipitation is forecast, the insight displays the forecast
window, maximum six-hour probability and expected amount separately. The
Climate Agent recommendation suggests considering the window when reviewing
irrigation needs. It never says rain is confirmed, never delays irrigation
automatically and never claims the reservoir was replenished.

### Low rainfall outlook

When the next 24 hours show low probability and expected amount, the
`low_rainfall_outlook` insight identifies the horizon. Its summary explicitly
states it is not a drought declaration. The Climate Agent does not activate
drought mode and does not alter S-11 allocation.

### Heat-related water demand context

Forecast temperatures above the configurable heat threshold create a
`heat_conditions` insight and a `heat_water_demand` proposal. Farms are
associated only when valid soil moisture observations are below configured
targets; this is labelled potential water stress and supporting context. It is
not measured evapotranspiration and does not use crop-specific thresholds,
which belong to S-26.

### Uncertain weather

Stale, unavailable, invalid or missing forecasts produce an explicit
unavailable result and a `weather_uncertain` proposal with status `unavailable`.
Provider failures are marked as provider issues, not weather risks. No strong
recommendation is made from unsupported input.

## Simulator isolation and reproducibility

The simulator's `WeatherModel.forecast_payload()` generates normalized hourly
forecasts deterministically from scenario seed, scenario configuration and
virtual simulation time. Forecast probability/amount windows are separate from
actual rain events.

- Forecasts in `normal_week`, `drought`, `heatwave`, `rain_forecast` and
  `sensor_failure` come from the deterministic scenario environment.
- `sensor_failure` includes simulated `STALE` and `UNAVAILABLE` forecast
  windows.
- `rain_forecast` includes high-probability forecast windows, a changed lower
  forecast, an approaching later window and separate actual rain on day 2.
- Same scenario, seed and simulation time give identical forecasts, insights
  and proposal IDs.
- Simulated payloads carry `simulated: true`, `provider: "simulator"`,
  `provenance: "SIMULATED"` and a simulator source label. Live S-19 payloads
  carry `simulated: false`, `provider: "open-meteo"` and `provenance: "LIVE"`
  or `"CACHED"`.
- While a simulation scenario is active, the graph consumes the simulator
  forecast and a live Open-Meteo result cannot silently replace it.

## Dashboard context

- The existing Weather card shows the Weather Intelligence panel: rainfall
  outlook, six-hour maximum probability, 6/12/24-hour expected millimetres,
  temperature trend, next significant forecast window, source and last update.
- Active insights show severity, summary, evidence values/units, location,
  source and freshness. Repeated insight IDs are deduplicated; expired
  insights are pruned; a new forecast replaces obsolete insights.
- Provider issues are rendered in a separate status block from weather-risk
  insights.
- The existing Agents page adds Climate Agent insights with affected
  system/farm, recommendation, forecast evidence, source, freshness and
  evidence quality. Decision explanations show the weather contribution and
  S-10 weather-adjustment status with an explicit note that allocations and
  irrigation commands did not change.
- English and Nepali dictionaries contain matching keys for all new text.
