# S-19 Weather Forecast Features and Model Integration

## Six-hour rain probability feature

The feature is **not** the sum of hourly probabilities and not a combined
probability of rain during the window. It is the maximum hourly
`precipitation_probability` over the next six available hourly forecast periods.

Method name: `max_hourly_precipitation_probability`.

Rules:

1. Select hourly periods starting at the current UTC hour (or later), sorted by
   timestamp, and take the first six.
2. Fewer than six periods: feature is unavailable with
   `INSUFFICIENT_HOURLY_PERIODS`. No value, never zero.
3. Any selected probability is null or out of 0..100: feature is unavailable
   with `MISSING_PRECIPITATION_PROBABILITY`. No value, never zero.
4. Otherwise the value is `max(probabilities)` with unit `%`, plus all six
   individual periods (timestamp, local time, temperature, probability,
   precipitation) for inspection.
5. The feature carries source, forecast creation time, forecast age, freshness,
   status, stale flag and reason. The dashboard displays the maximum and a
   note that it is not a combined total.

```mermaid
flowchart LR
    H[Hourly forecast<br/>2 days, timezone preserved] --> SEL[Filter period start >= current hour<br/>take first 6]
    SEL --> CNT{6 periods available?}
    CNT -- no --> NO[available=false<br/>reason=INSUFFICIENT_HOURLY_PERIODS]
    CNT -- yes --> NUL{Any probability null?}
    NUL -- yes --> NO2[available=false<br/>reason=MISSING_PRECIPITATION_PROBABILITY]
    NUL -- no --> MAX[max of six hourly probabilities]
    MAX --> META[value, %, aggregation=max, method,<br/>periods, source, created_at, freshness]
    NO --> NOMETA[value=null, reason recorded]
    NO2 --> NOMETA
```

The same raw hourly values are preserved in `GET /api/weather`; the feature
does not mutate them. Historical training annotations use the same maximum
method anchored at each observation timestamp, when forecast coverage exists.

## S-17 model schema integration

`backend/app/forecast/features.py` keeps the existing no-rain schema version
`1.0.0` and adds the weather-aware schema version `1.1.0` with
`rain_probability_6h`. Each trained artifact stores:

- `feature_names_used` and `feature_schema_version`;
- `rain_probability_available`;
- `weather_provenance`: provider/source/status/freshness, schema includes rain,
  whether rain was actually observed in the training window, and reason.

Training uses the rain schema only when weather is operationally available AND
historical rain values were observed in the training window. Otherwise it keeps
the no-rain schema and records why (for example `WEATHER_UNAVAILABLE`,
`CACHE_TOO_OLD` or `NO_HISTORICAL_RAIN_FEATURES`).

Prediction uses the loaded artifact's schema, not the current provider state:

- An old no-rain artifact (`1.0.0`) remains compatible. Even if Open-Meteo is
  connected and available, it does not use rain; `weather_input` records
  `model_schema_includes_rain=false`, `used_by_model=false` and
  `MODEL_SCHEMA_WITHOUT_RAIN`.
- A rain artifact (`1.1.0`) uses the feature only when it is fresh and
  available. Stale, unavailable or error weather gives no value and a recorded
  reason. The output field `rain_probability_available` is true only when the
  model actually consumed a valid rain value.
- Top-level forecast output exposes `weather_available`,
  `rain_probability_available`, `feature_schema`, `rain_feature_schema` and
  `weather_provenance`. Provider connection alone never sets
  `rain_probability_available`.

## S-10 urgency integration

The existing rain-discount formula, weights and pack thresholds are unchanged:

- discount applies only when the rain probability is strictly greater than the
  policy threshold (default 60%);
- moisture must be strictly greater than `wilt + margin` (default margin 10);
- score becomes `score_before * factor` (default factor 0.5).

`UrgencyService._rain_input` supplies `RainObservation` only when the weather
feature is operationally available (`LIVE` or usable `CACHED`). Stale,
unavailable, error or missing weather gives `rain=None`, no probability, no
discount and records `unavailable_reason` (for example `CACHE_TOO_OLD`) next to
the existing `RAIN_PROBABILITY_UNAVAILABLE` reason. Unavailable is never
serialized as `0%`.
