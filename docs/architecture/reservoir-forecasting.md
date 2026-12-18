# S-20 Reservoir Forecasting

## Scope

S-20 estimates **time to the configured reserve floor** from recent calibrated
reservoir telemetry. It does not predict a completely empty tank, does not
calibrate measurements, and does not issue pump commands.

Service: `backend/app/forecast/reservoir.py` (`ReservoirForecastService`).

## Pipeline

```mermaid
flowchart LR
  A[Reservoir telemetry dist_cm] --> B[S-08 two-point calibration to %]
  B --> C[(readings: calibrated_value, quality)]
  C --> D[Window query: last 60 min]
  D --> E{Latest reading valid, fresh and calibrated?}
  E -- No --> U[Unavailable with reason code]
  E -- Yes --> F[Filter valid same-revision readings]
  F --> G[1-minute median bins]
  G --> H[Theil-Sen robust slope]
  H --> I{Stable / insufficient / noisy?}
  I -- Yes --> S[Stable, increasing or unavailable]
  I -- No --> J[time_to_floor = (level - floor) / depletion_rate]
  J --> K{time <= 48 h horizon?}
  K -- Yes --> V[status = valid, finite crossing]
  K -- No --> B2[status = beyond_horizon, no precise UI countdown]
  V --> P[Expected refill and S-15 decision fields]
  B2 --> P
```

## Formula and units

For percentage mode (default):

`net_depletion_rate = -TheilSenSlope(level_pct vs hours)`

`time_to_floor = (current_level_pct - reserve_floor_pct) / depletion_rate`

Units: level in calibrated `%` (percentage of measured sensor range), rate in
percentage points per hour (`pp_per_hour`), time in hours.

For validated volume mode, litres and litres per hour are used through the
piecewise-linear mapping; the trend itself remains measured in calibrated
level and is mapped only when the mapping covers the relevant levels.

## Configuration

- Reserve floor: `resource.reserve_floor_pct` when present, else
  `resource.min_level_pct` (active `irrigation` pack: 15).
- Window: 60 minutes (`reservoir_forecast.window_minutes`, 5 to 1440).
- Maximum horizon: 48 hours (`reservoir_forecast.horizon_h`, >0 to 168).
- Minimum meaningful depletion: 0.1 pp/h.
- Freshness limit: 60 seconds, shared with S-08 `FRESHNESS_THRESHOLD_S`.
- Minimum samples: 4 valid observations spanning at least 600 seconds.

## Estimator, confidence and limitations

- Readings are valid when `calibrated_value` is finite, unit is `%`,
  calibrated flag/unit are valid, S-08 quality is `valid`, 0 <= level <= 100,
  and calibration version matches the latest reading.
- Observations are grouped into 60-second bins using the median level. This
  reduces noise and irregular-timestamp spikes.
- The Theil-Sen estimator is the median of all pairwise slopes. It is
  deterministic and robust to isolated outliers.
- Residual MAD (median absolute deviation from the fitted line) above 2.0 pp
  or an absolute slope above 100 pp/h makes the trend `unstable`.
- Confidence: `high` needs >=12 samples, >=1800 s span, MAD <=0.5; `medium`
  needs >=6 samples, >=900 s span, MAD <=1.0; otherwise `low`. Beyond-horizon
  forecasts are always `low`.
- Statuses: `valid`, `stable`, `increasing`, `beyond_horizon`,
  `reserve_floor_reached`, `unavailable`.
- Zero or negative depletion, insufficient history, stale/invalid data and
  unstable trends never produce a countdown.
- Values are rounded (level 2 dp, rate 3 dp, hours 2 dp) and the UI shows one
  decimal, avoiding false precision.
- Expected refill is `UNKNOWN` unless an explicit configured provider supplies
  a future time, source and evidence. Rain probability is never refill.

## Unavailable behavior

`available=false` with `trustworthy=false`, null rate/time/crossing, an explicit
`reason` code and null litre fields when no mapping exists. Reasons include
`NO_RESERVOIR_OBSERVATIONS`, `RESERVOIR_STALE`, `RESERVOIR_UNCALIBRATED`,
`RESERVOIR_INVALID_READING`, `RESERVOIR_OUT_OF_RANGE`,
`INSUFFICIENT_HISTORY`, `UNSTABLE_TREND`, `INVALID_RESERVE_FLOOR`,
`INVALID_HORIZON`, `RESERVOIR_CONFIGURATION_INVALID` and
`TELEMETRY_READ_FAILED`.

## API and WebSocket

`GET /api/forecast/reservoir` returns the payload in
`ReservoirForecastResponse` and adds the current S-15 drought relationship
from `ControlService.evaluate_drought()` without leaking exceptions.
`ReservoirForecastService.refresh()` publishes `reservoir_forecast_update` only
when the rounded forecast signature changes.
