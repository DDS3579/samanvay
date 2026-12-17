# Drought Mode (S-15)

Drought mode is an additional restriction. It can be active in AUTO, MANUAL or
OBSERVE. It is not a fourth operating mode.

## Activation

S-20 reservoir forecasting does not exist in this repository. The active path is
the specified fallback: the S-08 calibrated reservoir level percentage must be
strictly below `resource.drought_activation_pct` (default 30%). Raw distance and
raw ADC values are never used. Missing, stale, uncalibrated, out-of-range or
sensor-error readings do not activate drought mode.

If an S-20 forecast provider is later injected and reports an unavailable or
stale forecast, the status is `UNKNOWN`; the fallback is not used. A valid
forecast can activate drought mode only when it predicts a reserve-floor breach
before refill and trustworthy reservoir evidence is also present.

## Reserve floor

`resource.drought_reserve_floor_l` is optional. The project plan does not define
a numeric value, so the active pack does not set one. When drought mode is active:

- A valid value greater than or equal to the normal floor and not above capacity
  is applied and reported as `APPLIED`.
- A missing or invalid value is reported as `CONFIGURATION_INCOMPLETE`. The
  normal floor is not silently presented as a raised drought floor. An alert and
  event expose the missing configuration.

## Critical-only policy

When drought mode is active, the allocator and manual command gate allow only
farms with a valid, calibrated, fresh moisture reading strictly below the
configured critical threshold. Equal, above-critical, uncalibrated, missing,
stale, out-of-range and sensor-error readings are not eligible. Unknown moisture
is never treated as zero. Urgency scores are preserved.

## Deactivation

No numeric recovery threshold is invented. An operator must explicitly confirm
deactivation. The normal reserve floor is restored. Operator suppression prevents
immediate reactivation until the reservoir recovers to or above the activation
threshold.

```mermaid
flowchart TD
    A[Evaluate calibrated reservoir] --> B{S-20 implemented?}
    B -- No --> C{Calibrated level < 30%?}
    C -- Yes --> D[Activate drought mode]
    C -- No --> E[Stay inactive]
    B -- Yes --> F{Forecast valid and fresh?}
    F -- No --> G[Report forecast UNKNOWN]
    F -- Yes --> H{Predicts breach before refill?}
    H -- Yes --> D
    H -- No --> E
    D --> I[Set critical-only policy]
    D --> J[Validate drought reserve floor]
    J --> K{Valid value?}
    K -- Yes --> L[Reserve APPLIED]
    K -- No --> M[CONFIGURATION_INCOMPLETE alert]
    D --> N[Operator confirms deactivation]
    N --> O[Restore normal floor and suppress until recovery]
```

Events: `drought_mode_changed`. Alerts: `drought_mode_activated`,
`drought_mode_deactivated`, `drought_configuration_incomplete`.
