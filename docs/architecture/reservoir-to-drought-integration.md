# S-20 Reservoir Forecast to S-15 Drought Integration

## Single drought implementation

S-15 `ControlService.evaluate_drought()` remains the only drought-mode
implementation. S-20 implements its existing `ForecastProvider` protocol and
is passed as `forecast=reservoir_forecast` in `backend/app/main.py`.

```mermaid
flowchart TD
  A[ReservoirForecastService.forecast] --> B{Valid, trustworthy, not stale?}
  B -- No --> C[ControlService: forecast_status UNKNOWN, reason recorded]
  C --> D[No S-20 activation and no 30% fallback while provider implemented]
  B -- Yes --> E[predicts_reserve_breach_before_refill?]
  E -- No --> F[forecast_status AVAILABLE, no transition]
  E -- Yes --> G[Operator suppressed?]
  G -- Yes --> H[Stay inactive until fresh recovery above threshold]
  G -- No --> I[Activate drought via S-15]
  I --> J[Critical-only allocation, reserve details]
  J --> K[Persist DroughtTransition with triggering forecast]
  K --> L[Publish drought_mode_changed and alerts]
```

## Decision rule

A reserve-floor crossing is relevant when the forecast is available and either
the floor is already reached or status is `valid` within the 48 h horizon.

- If expected refill is available and occurs at or before the crossing:
  `REFILL_EXPECTED_BEFORE_BREACH`, no drought activation.
- If expected refill is available but later than the crossing:
  `BREACH_BEFORE_EXPECTED_REFILL`, activation applies.
- If expected refill is unknown:
  `BREACH_BEFORE_UNKNOWN_REFILL` with `no_known_refill=true`, conservative
  activation.
- Stable, increasing, beyond-horizon or unavailable forecasts do not activate.

```mermaid
flowchart LR
  F[Valid forecast predicts crossing] --> R{Refill known?}
  R -- No --> A[Activate: no-known-refill policy]
  R -- Yes --> T{Refill time <= crossing time?}
  T -- Yes --> N[Do not activate for forecast]
  T -- No --> A
```

## Preserved S-15 behavior

- Transition rows and alerts are created only by `ControlService`; repeated
  forecast cycles return the existing active state without duplicate alerts.
- When S-20 provider exists and forecast is invalid/stale, `forecast_status`
  becomes `UNKNOWN` and the 30% fallback is not used. Fallback remains only
  when no provider is implemented.
- Manual release (`deactivate_drought(confirm=true)`) sets suppression and
  clears the effective drought reserve floor. Suppression clears only after a
  fresh sample at or above the activation threshold; no immediate reactivation
  on the release evaluation.
- Kill-switch checks and critical-only allocation remain inside S-15.
- The forecaster never writes commands or changes the allocator. No pump
  command endpoint is called by S-20.

## Active pack limitation

The active pack has `min_level_pct: 15`, `reserve_floor: 5 L` and
`drought_activation_pct: 30`, but intentionally has no
`resource.drought_reserve_floor_l`. S-15 therefore reports
`reserve_escalation_status="CONFIGURATION_INCOMPLETE"` and
`effective_reserve_floor_l=null` (critical-only restriction still applies) and
raises `ALERT_DROUGHT_CONFIGURATION_INCOMPLETE`. S-20 does not invent this
value.
