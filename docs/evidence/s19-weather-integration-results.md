# S-19 Weather Integration Results (2026-12-18)

## Live Open-Meteo smoke (manual, outside automated suite)

Real GET to `https://api.open-meteo.com/v1/forecast` with `latitude=27.7172`,
`longitude=85.3240`, hourly `temperature_2m,precipitation_probability,precipitation`,
`forecast_days=2`, `timezone=auto` completed successfully:

- Provider/location returned: `open-meteo`, coordinates `27.732864, 85.34831`,
  timezone `Asia/Kathmandu`, UTC offset `20700`, 48 hourly periods.
- First period: `2026-12-18T00:00`, temperature `3.5 C`, probability `0.0%`,
  precipitation `0.0 mm`.
- Running app endpoint returned `status=LIVE`, timezone `Asia/Kathmandu`,
  six-hour feature `available=true`, value `0.0%`, 48 hourly periods.

This smoke test is separate from the automated suite. Automated tests use
mocked HTTP and controlled clocks only.

## API example shape

```json
{
  "provider": "open-meteo",
  "location": {"name": "Project site", "timezone": "Asia/Kathmandu"},
  "coordinates": {"latitude": 27.732864, "longitude": 85.34831},
  "timezone": "Asia/Kathmandu",
  "utc_offset_seconds": 20700,
  "status": "LIVE",
  "cache_age_s": 42.0,
  "cache_ttl_s": 1800.0,
  "stale_after_s": 7200.0,
  "error_reason": null,
  "hourly": [
    {
      "timestamp": 1766077200,
      "time_local": "2026-12-18T19:00",
      "temperature_c": 8.4,
      "precipitation_probability_pct": 0.0,
      "precipitation_mm": 0.0
    }
  ],
  "derived_rain_feature": {
    "available": true,
    "value": 0.0,
    "unit": "%",
    "aggregation": "max",
    "method": "max_hourly_precipitation_probability",
    "window_hours": 6,
    "periods": ["... six hourly periods ..."],
    "source": "open-meteo (Project site)",
    "freshness": "LIVE",
    "status": "LIVE",
    "stale": false,
    "reason": null
  },
  "attribution": "Weather data: Open-Meteo"
}
```

The payload above is abridged for documentation; the runtime response also
includes fetch timestamps, error category/message, current/nearest hour and
full feature metadata. No internal traces are returned.

## Dashboard screenshot

`docs/evidence/screenshots/s19-home-weather-2026-12-18.png` shows the Home
WeatherCard in LIVE state with location, coordinates, nearest hour temperature,
six-hour maximum rain chance, expected mm, six upcoming hourly rows, last
update, cache age, provider state and `Weather data: Open-Meteo`.

## Automated checks

- Backend: `.venv/Scripts/python.exe -m pytest backend/tests -q`
  -> 868 passed, 2 skipped (skips are pre-existing blueprint-PDF gaps).
- S-19 focused: `backend/tests/test_weather_s19.py` -> 25 passed.
- Dashboard: `npx tsc --noEmit` clean; `npx vitest run` -> 263 passed
  (47 files); `npm run build` passed.
- S-19 automated tests are mocked HTTP + fixed clocks; no live calls.

## Limitations

- No combined event probability is computed; the feature is the six-hour
  maximum hourly probability as required.
- Forecast history coverage limits training rain annotations to timestamps
  covered by the fetched 2-day forecast. Without observed rain features, models
  stay on the no-rain schema and record the reason.
- Open-Meteo precipitation is not used as reservoir refill.
- The live smoke depends on internet availability and is not part of tests.
- Screenshot captured with simulator deployment configuration; external
  Open-Meteo weather is read-only and separate from simulator weather.
