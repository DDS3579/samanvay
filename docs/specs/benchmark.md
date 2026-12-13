# Benchmark specification (S-07, spec only)

Status: **Spec only**. No benchmark pipeline, no benchmark UI content. Target:
S-19 to S-21.

## Real vs Unavailable in current backend

- No benchmark endpoint, no `bench_progress` event, no result record.
- No seed list, no policy configuration in the API, no simulated-versus-hardware
  run metadata.
- The dashboard shows one honest upcoming state: "Benchmark results will appear
  here once the benchmark pipeline is available. Nothing is shown yet to avoid
  inventing numbers."

## Layout

1. **Headline** — one sentence, taken from the stored result. Example shape:
   "Samanvay delivered <measured quantity> in <scenario> over <n> runs." The
   numbers come from the backend, never from the UI.
2. **Primary comparison chart** — one chart, one measure, four policy bars or
   lines: fixed timer, equal split, threshold-only, Samanvay.
3. **Run metadata** — scenario, duration, number of seeds, date, pack version.

## Policy axis

- Fixed timer: delivers on a fixed schedule.
- Equal split: divides the resource equally between consumers.
- Threshold-only: reacts to a single threshold.
- Samanvay: the coordinated policy.

Each policy is labelled with the exact name the backend returns. If a policy did
not run, its slot says "not run", not zero.

## Seeds and spread

- When the backend supplies seeds, show every run as a point plus the spread
  (min, median, max or the supplied interval).
- When seeds are absent, show a single run and label it "single run".
- Never draw a spread that was not measured.

## Simulated vs hardware

- Simulated runs and hardware runs are separate series, distinct stroke pattern
  and distinct legend label.
- A mixed chart must label each series, never merge them into one average.

## Prediction vs actual

- Only when the backend supplies both values for the same run.
- Predicted: dashed. Actual: solid. Difference shown only as stored.
- No predicted value is drawn when the actual run is missing.

## Percentages

- A percentage improvement is shown only when both the baseline and the result
  are measured and the denominator is stored.
- With partial data the view shows the runs that exist and marks the rest
  "awaiting results".
- No percentage is computed in the browser from invented baselines.

## Side-by-side replay (future)

Architecture only, out of scope for the first implementation:

- Two synchronised timelines replaying sampled state at the same time offset.
- A shared clock control; each side reads its own run record.
- Not built until run records exist. No mock replay in the meantime.
