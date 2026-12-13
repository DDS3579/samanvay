# Analytics specification (S-07, spec only)

Status: **Spec only**. No analytics page is built in S-07. Target: S-08 to S-12.

## Real vs Unavailable in current backend

Implemented today:

- `GET /api/readings?node_id=&metric=&since=&limit=` returns stored rows
  `{id, ts, node_id, metric, raw, value, unit, quality}` and a bare array.
- `GET /api/nodes` and `GET /api/state` give node status and the newest metric
  per node.
- WebSocket events `reading`, `node_status`, `state_update`, `ack`.

Unavailable today:

- No calibration endpoint, so every stored `value` is uncalibrated.
- No threshold source in the API.
- No decision, advice, alert or forecast events.
- No rain event. `rain_raw` is an uncalibrated ADC value, not a rain event.
- No pack endpoint: thresholds and units cannot be read from the server.

## 1. Default views

Open on one useful chart, not a filter wall.

| Target | Default chart | Default range |
| --- | --- | --- |
| Resource (reservoir) | `dist_cm` (raw distance) over time, with a clear "raw, not a level" label | 1 h |
| Each active consumer (farm_a, farm_b) | Air temperature and humidity, shared axis, then soil raw ADC in a second row | 1 h |

Rules:

- Only metrics that exist for that node type are offered.
- A node with no data shows "No stored readings yet" and the last-known time.
- Reserved consumers have no chart at all (no data, no controls).

## 2. Shared time axis

All charts in one view share one time domain. Hovering one chart shows the same
vertical cursor on every chart. The cursor time is shown once, at the top.

## 3. Event markers

Markers are rendered only from an implemented source:

| Marker | Source | Status |
| --- | --- | --- |
| Pump activation | `ack` event with `state: "started"`, `pump_on: true` | Implemented (ack stream) |
| Pump deactivation | `ack` with `state: "done"` or `pump_on: false` | Implemented (ack stream) |
| Decision event | decision engine | requires backend capability: decision events |
| Rain event | rain classification | requires backend capability: calibrated rain state |
| Alert event | alert source | requires backend capability: alerts endpoint/events |

Unavailable markers are never drawn. The legend lists them with the text
"requires backend capability: …" so the gap is visible, not hidden.

## 4. Thresholds

- Target and critical lines appear **only** when the backend supplies real
  calibrated thresholds for that metric and node.
- No default, no guessed value, no line drawn from a pack file on disk.
- Until then the chart has no threshold layer and the threshold legend is
  absent (not empty).

## 5. Forecast vs actual

- The chart shows **actuals only**.
- Forecast source is not yet available. Do not draw a forecast band, dashed
  forecast line or predicted marker.
- When the forecast source exists, the spec is: same axis, dashed line with a
  distinct marker shape, a confidence band only if the backend supplies bounds,
  and a legend entry that names the forecast source and its generation time.
- Forecast values must never be drawn as measurements.

## 6. Gaps

- Missing readings produce a visible gap: the line stops, the gap is shaded,
  and the gap start/end times are available in a tooltip.
- No interpolation, no forward fill, no zero fill.
- A gap is never labelled "0".

## 7. Time ranges

Presets: 15 m, 1 h, 6 h, 24 h, custom. The selected range is in the URL so a
reload keeps it. Data is fetched with `since` and `limit`; when the row limit
is reached the view says so instead of silently truncating.

## 8. Raw vs calibrated

- Raw series: dashed stroke, hollow markers, legend "raw — uncalibrated".
- Calibrated series: solid stroke, filled markers, legend names the unit.
- Each chart key carries a provenance marker: "Simulated — per configuration",
  "Physical — per configuration", or "Unknown".
- A single chart never mixes raw and calibrated on the same stroke style.

## 9. Motion

- Cursor, legend and range changes use short transitions (120–180 ms).
- `prefers-reduced-motion`: no transitions, no animated cursor; the cursor
  jumps with the pointer. Charts remain fully usable.
