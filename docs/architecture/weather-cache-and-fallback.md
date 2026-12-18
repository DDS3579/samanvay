# S-19 Weather Cache and Fallback

## Cache rules

- Refresh interval (`WEATHER_CACHE_TTL_S`): 1800 seconds (30 minutes).
- Stale limit (`WEATHER_STALE_AFTER_S`): 7200 seconds (2 hours), must be greater
  than or equal to the refresh interval.
- Last valid cache file (`WEATHER_CACHE_PATH`): `data/weather_cache.json`.
- Writes are atomic (temporary file then replace). An unreadable cache is
  ignored, not fatal.
- A 30-minute refresh interval is not permission to use indefinitely old data.
  After the stale limit the status is `STALE` and operational consumers get no
  feature value.
- Only one refresh runs at a time (`asyncio.Lock`). Concurrent requests and the
  monitor reuse the single in-flight result.
- Transient errors (`TIMEOUT`, `HTTP_ERROR`, `NETWORK_ERROR`) retry up to
  `WEATHER_RETRIES` additional times. Validation errors are not retried.

## State model

```mermaid
stateDiagram-v2
    [*] --> UNAVAILABLE
    UNAVAILABLE --> ERROR: provider failure without cache
    ERROR --> LIVE: refresh success
    UNAVAILABLE --> LIVE: refresh success
    LIVE --> LIVE: refresh success, fresh age
    CACHED --> LIVE: refresh success
    LIVE --> CACHED: refresh fails, cache still usable
    LIVE --> CACHED: persisted cache reloaded before refresh
    CACHED --> STALE: cache age > stale limit or forecast expired
    LIVE --> STALE: cache age > stale limit or forecast expired
    STALE --> LIVE: refresh success
    CACHED --> CACHED: refresh fails again, cache still usable
    ERROR --> ERROR: refresh fails again without cache
```

`LIVE` means a successful request in this process and cache age within the
30-minute refresh interval. `CACHED` means last valid data is served from cache
because the latest request failed or the process loaded persisted cache.
`STALE` means the cache is older than the stale limit or all forecast period
timestamps have passed. `UNAVAILABLE` means no cache and no provider attempt yet
(or weather disabled in test/disabled configuration). `ERROR` means a provider
attempt failed and no cache exists.

## Refresh and fallback flow

```mermaid
sequenceDiagram
    participant Monitor as Monitor/API caller
    participant Service as WeatherService
    participant Provider as Open-Meteo
    participant Cache as weather_cache.json
    participant Events as EventManager
    Monitor->>Service: refresh()
    alt fresh live cache within TTL
        Service-->>Monitor: cached payload, no HTTP
    else due refresh
        Service->>Service: acquire single-flight lock
        Service->>Provider: asynchronous GET with timeout
        alt valid response
            Provider-->>Service: normalized hourly forecast
            Service->>Cache: atomic write
            Service->>Events: weather_update if material change
            Service-->>Monitor: LIVE payload
        else provider error after bounded retries
            Service->>Service: mark attempt failed, keep last forecast
            alt last cache within stale limit
                Service-->>Monitor: CACHED payload with error category
            else no cache
                Service-->>Monitor: ERROR payload without trace
            else cache too old
                Service-->>Monitor: STALE payload, feature unavailable
            end
        end
    end
```

## Operator notes

- Deleting the cache file is safe; the next refresh repopulates it.
- A stale cache is never upgraded to `LIVE` just because a request happens to
  read it. Only a successful provider fetch changes the status to `LIVE`.
- Persisted cache load occurs at startup and is reported as `CACHED` until a
  successful refresh.
- Tests use mocked HTTP and controllable clocks. Offline tests verify that
  `/api/weather`, `/api/forecast` and urgency remain available with explicit
  unavailable/cached/stale states.
