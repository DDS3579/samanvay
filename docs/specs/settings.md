# Settings specification (S-07, spec only)

Status: **Spec only**. No Settings page and no configuration write endpoint.
Target: S-08 to S-21.

## Real vs Unavailable in current backend

- The backend exposes no configuration read or write endpoint.
- The dashboard can read only `health`, `state`, `nodes` and `readings`.
- MQTT host and port appear in `/api/health`, but are shown as information only.
- There is no credential endpoint, no pack endpoint and no calibration endpoint.

## Sections

| Section | Content | Access |
| --- | --- | --- |
| General | Project name, version, stage, active pack, operating mode (read-only), language | Operator (read), Engineer (write when endpoint exists) |
| Hardware and node registry | Node IDs, node type, deployment status, last seen, firmware version, IP | Engineer only |
| Calibration | Sensor selection, calibration state, calibration history | Engineer only |
| Policies and thresholds | Target and critical thresholds, policy parameters | Engineer only |
| Crop configuration | Crop name, growth stage, water needs | Engineer only |
| Languages | English, Nepali; default language | Operator |
| Scenario packs | Active pack, available packs | Engineer only |
| System health | Backend status, broker, database, uptime | Operator (read) |

## Credentials

- The browser never receives secret values: MQTT password, database password,
  API tokens, simulator credentials.
- Settings shows presence or absence only: "Configured" or "Not configured",
  plus the last change time if the backend supplies it.
- No partial value, no masked prefix, no length hint.

## View guards

- Settings is not reachable from Presentation View. The route guard redirects to
  Operator View.
- Calibration editing, node registry editing and policy editing require Engineer
  View. The guard is enforced on the route, not only by hiding a link.
- Every write action is disabled with a reason when its endpoint is missing.

## Save and apply semantics

Each field is labelled with one of these behaviours, taken from the backend
contract when it exists:

- **Immediate**: takes effect on save, no restart.
- **Restart required**: saved, and the backend says a restart is needed.
- **Awaiting acknowledgement**: the backend must confirm the change; the field
  shows "Saving", then "Confirmed" or "Rejected" from the backend only.

Rules:

- No optimistic success. "Saved" appears only after the backend confirms.
- A failed save keeps the previous value visible and shows the error.
- Unsaved changes are visible and are discarded on navigation after a warning.

## Must not be invented

- Pack lists, threshold defaults, node capabilities, credential values, restart
  times.
