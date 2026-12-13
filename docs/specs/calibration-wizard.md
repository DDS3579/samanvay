# Calibration wizard specification (S-07, spec only)

Status: **Spec only**. Target: S-08. Unavailable in S-07.

## Real vs Unavailable in current backend

- No calibration endpoint, no calibration record, no calibration write path.
- Every measurement in `/api/readings` and `/api/state` reports
  `calibrated: false`.
- The S-07 UI therefore shows "not calibrated yet" wherever calibration would
  matter, and the preflight calibration item is Unknown with a reason.
- No partially implemented wizard, no fake saved state.

## Nine steps

1. **Select sensor** — node and metric, from the registry. Only sensors that the
   backend reports as calibratable are listed.
2. **Live raw** — the current raw value, streaming, with timestamp and quality.
   Clearly labelled raw and uncalibrated.
3. **Dry reference** — operator enters the reference value for the dry point and
   confirms the raw reading is stable. Stability window comes from the backend.
4. **Wet reference** — same for the wet point.
5. **Range** — computed span from the two references, shown as a calculation with
   its inputs. The operator can review but not edit the measured raw values.
6. **Validate** — backend checks the two points are distinct and inside the
   sensor range; errors are shown verbatim.
7. **Preview** — the estimate applied to a few recent readings, labelled
   "estimate — not saved".
8. **Confirm** — explicit confirmation. The wizard states what will change.
9. **Saved status** — the stored calibration result, with version, author and
   time from the backend.

## Visual distinction (required)

These four values never look the same:

| Item | Treatment |
| --- | --- |
| Current raw reading | Widget shows live value, label "raw ADC", provenance "Raw — uncalibrated" |
| Reference measurement | Separate card, operator-entered value, marked "reference" |
| Calibration estimate | Dashed border, label "estimate", never saved styling |
| Saved calibration result | Solid card, label "saved", version and time from backend |

## Rules

- No calibrated value is shown as if it were measured.
- A failed validation blocks progress with the backend error text.
- Cancelling leaves stored calibration untouched.
- The wizard cannot be reached in Presentation View.
- Reduced motion: step transitions are instant.

## S-07 behaviour

Wherever calibration appears (preflight, resource overview, settings target),
the UI says "No calibration evidence exists in the API, so readiness is
Unknown" or "not calibrated yet". There is no wizard entry point.
