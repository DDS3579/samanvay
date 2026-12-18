# S-19 Weather Integration

## Scope

S-19 adds Open-Meteo hourly weather as an external, read-only data source. It is
separate from the simulator. Simulator weather keeps its seed and behavior; live
Open-Meteo weather is used only by the hardware/deployment runtime path, and
hybrid data is never silently mixed. Weather never issues commands and does not
become reservoir refill.

## Provider and service boundary

`backend/app/weather/open_meteo.py` contains HTTP handling and response
validation. `backend/app/weather/service.py` owns cache, states, persistence,
the six-hour rain feature, API payload construction and change-only events.

```mermaid
flowchart LR
    OM[Open-Meteo /v1/forecast] --> P[OpenMeteoProvider<br/>AsyncClient + timeout]
    P --> V[Validation and normalization<br/>coords, units, arrays, timestamps, ranges]
    V --> S[WeatherService<br/>live state + persisted cache]
    S --> API[GET /api/weather]
    S --> WS[weather_update event<br/>only on material change]
    S --> F[S-17 ForecastService]
    S --> U[S-10 UrgencyService]
    API --> D[Dashboard WeatherCard]
    WS --> D
```

The request is:

`GET https://api.open-meteo.com/v1/forecast?latitude=27.7172&longitude=85.3240&hourly=temperature_2m,precipitation_probability,precipitation&forecast_days=2&timezone=auto`

Coordinates default to `27.7172, 85.3240` and are validated to
`[-90, 90]` / `[-180, 180]`. Provider timestamps are local wall-clock values;
the response `utc_offset_seconds` converts them to UTC epoch seconds. The
original provider timezone name, abbreviation and offset are preserved in the
API payload.

## Response validation

Before a response is accepted, the provider verifies:

- JSON object shape and required hourly variables;
- units contain `C`, `%` and `mm` for temperature, probability and precipitation;
- arrays have equal length, valid increasing ISO timestamps and finite values;
- probability is 0..100, temperature -90..60 C, precipitation 0..1000 mm;
- returned coordinates are valid and within 1.5 degrees of the requested point;
- timezone name and numeric offset are present and valid;
- null hourly values remain `null`; missing data is never converted to zero.

A failed request never overwrites the last valid forecast. Provider errors are
classified as `TIMEOUT`, `HTTP_ERROR`, `NETWORK_ERROR`, `MALFORMED_JSON` or a
validation code such as `INVALID_UNITS`, `MISMATCHED_ARRAYS`,
`INVALID_TIMESTAMP`, `INVALID_VALUE`, `MISSING_VARIABLE`, `INVALID_TIMEZONE`,
`COORDINATE_MISMATCH` or `INVALID_RESPONSE`.

## Runtime states and API

States are `LIVE`, `CACHED`, `STALE`, `UNAVAILABLE` and `ERROR`. The API payload
includes provider, location, coordinates, timezone, state, last success/attempt
times, cache age, hourly periods, current/nearest hour, derived six-hour rain
feature, error reason/category (no stack trace) and attribution
`Weather data: Open-Meteo`.

`weather_update` is published through the existing WebSocket manager only when
the state, error category or hourly forecast values materially change. A new
successful fetch with identical forecast values does not broadcast again.

## Source isolation

```mermaid
flowchart TB
    subgraph Simulator path
        SIM[sim/runtime.py seeded weather] --> SIMREAD[sim_state / simulator API]
        SIMREAD --> UI1[Simulation UI]
    end
    subgraph Hardware and deployment path
        OM[Open-Meteo live provider] --> WSVC[WeatherService]
        WSVC --> WAPI[/api/weather/]
        WSVC --> WUI[WeatherCard]
    end
    WSVC -. explicit provenance only .-> ML[S-17 model weather_input]
    WSVC -. explicit provenance only .-> DISC[S-10 rain discount]
```

The S-19 service never writes simulator weather and the simulator never reads
the Open-Meteo cache. Each model output records provider, freshness, source,
feature value and whether the model actually used the feature. Tests set
`APP_ENV=test`, disable the provider and do not load the runtime cache, so test
runs make no live HTTP calls.

## Offline behavior

When Open-Meteo is unreachable, the service serves the persisted last valid
forecast while it is within the stale limit (`CACHED`), then reports `STALE`.
With no cache it reports `ERROR` or `UNAVAILABLE`. Forecast, urgency, simulator,
alerts and API routes continue normally. No stale or unavailable weather feeds
the rain discount or model inputs; the reason is recorded.
