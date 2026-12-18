# S-20 Reservoir Forecast Results

All simulator numbers below are SIMULATED ground truth from `sim/` mass
balance. Forecast values are calibrated **percentage-based** estimates unless a
validated litre mapping is explicitly present. The active `irrigation` pack has
no validated volume mapping and no `drought_reserve_floor_l`, so default API
responses contain no litre rate and drought reserve escalation reports
`CONFIGURATION_INCOMPLETE`.

Raw data: `docs/evidence/s20_results.json`.

## Scenario results

| Scenario | Sim ground truth | Forecast output |
|---|---|---|
| A Normal depletion (`reservoir_depletion`, 3600 s) | 275 L -> 131 L (26.2%); pumped 144 L, refill/rain 0, mass-balance residual 0 | `valid`, level 26.15%, rate 28.8 pp/h, ~0.39 h (23 min) to 15% floor, confidence high, breach before unknown refill |
| B Drought (`reservoir_drought`, 660 s) | 230 L -> 197 L (39.4%); pumped 33 L, residual 0 | `valid`, level 39.46%, rate 36.1 pp/h, ~0.68 h to floor, breach before unknown refill; S-15 activated from `S20_FORECAST` while level >30% |
| C Refill (`reservoir_refill`, 7200 s) | 200 L -> 500 L (100%); configured refill +360 L, spill 60 L, residual 0 | `increasing`, level 99.91%, net rate -71.8 pp/h, time-to-floor null, no countdown |
| D No consumption (`reservoir_no_consumption`, 1500 s) | 250 L (50.0%) unchanged | `stable`, rate -0.075 pp/h (within stable threshold), time-to-floor null |
| E Sensor failure (`reservoir_sensor_failure`, 7000 s) | 250 L (50.0%); telemetry dropped 6300-8100 s | `unavailable`, reason `RESERVOIR_STALE`, stale=true, time-to-floor null, no countdown |

## S-15 integration evidence

Unit/integration test (`test_s15_valid_forecast_triggers_early_drought_before_refill`)
feeds calibrated observations from 45% declining at 4 pp/h. The forecast
predicts a reserve-floor breach while the current level is ~44.3%, above the
30% fallback. `ControlService.evaluate_drought()` returns:

- `active=true`, `activation_source="S20_FORECAST"`, `forecast_status="AVAILABLE"`
- `critical_only=true`, `reserve_escalation_status="CONFIGURATION_INCOMPLETE"`
- evidence contains the triggering forecast payload
- repeated evaluations do not create duplicate transition events or alerts

Simulator test (`test_sim_scenario_drought_activates_s15_before_30_fallback`)
repeats this through the simulated reservoir at 39.46% and confirms activation
source `S20_FORECAST`.

Stale/invalid forecast test confirms `forecast_status="UNKNOWN"`, no
activation, no fallback and no pump command events. Manual release test confirms
operator suppression prevents immediate reactivation and clears only after a
fresh recovery sample above threshold.

## Volume calibration separation

- **Percentage estimate (default):** calibrated level `%` and net rate in
  `pp_per_hour`. `volume_basis="percentage"`, `litres_per_hour=null`.
- **Validated litre estimate:** only with a valid mapping whose reservoir ID
  matches and whose points cover the queried levels. Tests confirm piecewise
  interpolation, retained mapping version, and rejection of extrapolation and
  unsupported geometry.
- **Simulator ground truth:** litres and mass-balance residual from the
  simulator only. These values are not shown by the API as measured litres.

## Example API response (trimmed)

`GET /api/forecast/reservoir` for 60 minutes of calibrated observations
declining from 60% to 56%, active pack (no volume mapping):

```json
{
  "version": "1.0.0",
  "method": "theil_sen_60min_median_bins",
  "reservoir_id": "reservoir",
  "status": "valid",
  "available": true,
  "trustworthy": true,
  "reason": "RESERVE_FLOOR_CROSSING_ESTIMATED",
  "reserve_floor_pct": 15.0,
  "reserve_floor_source": "min_level_pct",
  "horizon_h": 48.0,
  "current_level_pct": 56.0,
  "net_depletion_rate_pp_per_hour": 4.0,
  "net_depletion_rate_unit": "pp_per_hour",
  "litres_per_hour": null,
  "volume_basis": "percentage",
  "volume_mapping": {
    "available": false,
    "version": null,
    "reason": "VOLUME_MAPPING_NOT_CONFIGURED"
  },
  "time_to_floor_hours": 10.25,
  "crossing_timestamp": 1797096900,
  "confidence": "high",
  "data_quality": "GOOD",
  "input_timestamp": 1797066000,
  "input_age_s": 0.0,
  "last_update": 1797066000,
  "expected_refill": {
    "available": false,
    "status": "UNKNOWN",
    "reason": "REFILL_UNKNOWN"
  },
  "predicts_reserve_breach_before_refill": true,
  "decision_reason": "BREACH_BEFORE_UNKNOWN_REFILL",
  "no_known_refill": true,
  "pump": {
    "completed_commands": 0,
    "incomplete_commands_ignored": 0,
    "gross_consumption_l": 0.0,
    "double_counting_prevented": true,
    "counted_in_depletion_rate": false
  },
  "drought": {
    "active": false,
    "forecast_status": "AVAILABLE"
  }
}
```

## Dashboard screenshot

See `docs/evidence/screenshots/s20-home-reservoir-forecast-2026-12-18.png`
(full Home page) and `docs/evidence/screenshots/s20-resource-card-2026-12-18.png`
(close-up of the reservoir card). They were captured from the running dashboard
against a local backend populated with a temporary seeded database (56.0%
level, 4.00 pp/h depletion, 15.0% floor, ~10.3 h estimate, percentage basis,
unknown refill, drought mode active via `S20_FORECAST`). They are illustrative
SIMULATED data, not hardware telemetry.

## Dependencies verified and limitations

- S-08 calibration/quality: verified and consumed (`dist_cm` -> `%`).
- S-09 telemetry/node health: verified via existing `readings` and state.
- S-11 pack resource reserve floor: `min_level_pct=15`; no volume mapping; no
  drought reserve litres (intentional).
- S-12 completed command history: verified (`CommandRecord` lifecycle fields).
- S-13 reservoir simulator mass balance: verified; normal/drought/refill/stable/
  sensor-failure scenarios added.
- S-15 drought mode: verified and reused through `ControlService`; forecast hook
  wired in `main.py`.
- S-19 weather integration: **not implemented/unavailable**; no Open-Meteo
  calls and no rainfall-to-refill assumptions.
