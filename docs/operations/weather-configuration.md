# Weather Configuration and Operations

## Environment variables

| Variable | Default | Meaning |
| --- | --- | --- |
| `WEATHER_ENABLED` | `true` | Enable the Open-Meteo provider and monitor in non-test runtime. |
| `LATITUDE` / `WEATHER_LATITUDE` | `27.7172` | Site latitude, -90..90. `LATITUDE` wins when set. |
| `LONGITUDE` / `WEATHER_LONGITUDE` | `85.3240` | Site longitude, -180..180. `LONGITUDE` wins when set. |
| `WEATHER_LOCATION_NAME` | `Project site` | Display name in API and dashboard. |
| `WEATHER_CACHE_TTL_S` | `1800` | Refresh interval; cache is used without a request inside it. |
| `WEATHER_STALE_AFTER_S` | `7200` | Maximum age for cached data to remain operational; must be >= TTL. |
| `WEATHER_TIMEOUT_S` | `5` | HTTP timeout per attempt. |
| `WEATHER_RETRIES` | `2` | Additional transient retries (0..3). |
| `WEATHER_CACHE_PATH` | `data/weather_cache.json` | Last valid cache file. |
| `WEATHER_MONITOR_POLL_S` | `60` | Monitor wake-up interval; refresh happens only when due. |

Invalid coordinates or non-positive TTL/timeout fail configuration validation.
`Settings.from_env()` raises `ConfigurationError`; the HTTP app stays up in
degraded mode.

## Deployment model

```mermaid
flowchart TB
    ENV[.env / environment] --> CFG[Settings validation]
    CFG --> APP[FastAPI lifespan]
    APP -->|APP_ENV=test or WEATHER_ENABLED=false| OFF[WeatherService unavailable<br/>no network, no runtime cache]
    APP -->|non-test and enabled| MON[Weather monitor task<br/>initial refresh + 30 min cadence]
    MON --> API[Open-Meteo HTTPS]
    MON --> FILE[data/weather_cache.json]
    APP --> ROUTE[GET /api/weather]
    APP --> FORECAST[ForecastService]
    APP --> URGENCY[UrgencyService]
```

- In `APP_ENV=test`, the app uses a disabled provider and no persisted runtime
  cache. Tests never call the live API.
- In the hardware/deployment path the monitor runs at startup and refreshes
  according to the TTL. Shutdown cancels the monitor task.
- Simulator weather is never replaced by Open-Meteo. Hybrid views must label
  each value's source.
- Open-Meteo precipitation is **not** a reservoir refill model. S-20 still uses
  its separate validated refill provider hook and has no configured refill
  source by default.

## Verification and troubleshooting

1. `GET /api/weather` returns `status`:
   - `LIVE`: current process fetched successfully and cache is within TTL.
   - `CACHED`: last valid data served from cache (provider failed or startup
     cache load); check `error_category` / `error_reason`.
   - `STALE`: cache too old or forecast timestamps expired; not used for
     decisions.
   - `UNAVAILABLE`: no cache and no attempt (or disabled).
   - `ERROR`: provider attempt failed with no cache; check `error_category`.
2. Check `last_successful_fetch_iso`, `last_attempted_fetch_iso`,
   `cache_age_s`, `error_message`, `derived_rain_feature.reason`.
3. On the dashboard, the WeatherCard shows explicit live/cached/stale/provider
   failure/unavailable notices, the nearest hour, six-hour max rain probability,
   expected precipitation, upcoming hourly rows, last update and
   `Weather data: Open-Meteo`.
4. To reset cache manually, stop the backend and remove
   `data/weather_cache.json`; the next successful refresh recreates it.

## Security and privacy

- Only outbound HTTPS GET to `api.open-meteo.com` is used; no API key.
- The API response never includes exceptions, stack traces or internal file
  paths, and provider error messages are short generic descriptions.
- Weather events are read-only; no actuator command path is connected to S-19.
