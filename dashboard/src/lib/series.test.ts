import { describe, expect, it } from "vitest";

import { RANGES, metricOptionsFor, nearestIndex, rangeFor, segmentPoints, seriesKind, totalGapCount, yDomain } from "@/lib/series";
import type { SeriesGroup, SeriesPoint } from "@/lib/types";

function point(ts: number, value: number | null, extra: Partial<SeriesPoint> = {}): SeriesPoint {
  return {
    kind: "sample",
    ts,
    end_ts: null,
    value,
    raw: value,
    quality: "raw",
    samples: 1,
    min: value,
    max: value,
    avg: value,
    ...extra,
  };
}

function group(overrides: Partial<SeriesGroup> = {}): SeriesGroup {
  return {
    unit: "adc",
    raw_unit: "adc",
    calibrated: false,
    calibration_id: null,
    calibration_version: null,
    point_count: 0,
    sample_count: 0,
    invalid_count: 0,
    min: null,
    max: null,
    points: [],
    gaps: [],
    ...overrides,
  };
}

describe("historical series helpers", () => {
  it("offers the four required ranges", () => {
    expect(RANGES.map((range) => range.seconds)).toEqual([900, 3600, 21600, 86400]);
    expect(rangeFor("6h").seconds).toBe(21600);
    expect(rangeFor("24h").bucket).toBeGreaterThan(0);
  });

  it("splits a series at a recorded gap", () => {
    const segments = segmentPoints([point(0, 1), point(10, 2), point(600, 3)], [
      { start: 10, end: 600 },
    ]);
    expect(segments.map((segment) => segment.map((entry) => entry.ts))).toEqual([[0, 10], [600]]);
  });

  it("does not bridge missing time even without an explicit gap record", () => {
    const segments = segmentPoints([point(0, 1), point(10, 2), point(900, 3)], []);
    expect(segments).toHaveLength(2);
  });

  it("keeps bucket spans continuous", () => {
    const segments = segmentPoints(
      [
        point(0, 1, { kind: "bucket", end_ts: 60 }),
        point(60, 2, { kind: "bucket", end_ts: 120 }),
      ],
      [],
    );
    expect(segments).toHaveLength(1);
  });

  it("uses percent bounds for percentage series and skips gap values", () => {
    const domain = yDomain([
      group({ unit: "%", calibrated: true, points: [point(0, 40), point(60, 61), point(120, null)] }),
    ]);
    expect(domain.min).toBeGreaterThanOrEqual(0);
    expect(domain.max).toBeLessThanOrEqual(100);
    expect(domain.min).toBeLessThan(40);
    expect(domain.max).toBeGreaterThan(61);
  });

  it("finds the nearest point and labels series kinds", () => {
    const points = [point(0, 1), point(30, 2), point(90, 3)];
    expect(nearestIndex(points, 32)).toBe(1);
    expect(seriesKind(group({ unit: "adc" }))).toBe("raw");
    expect(seriesKind(group({ unit: "%", calibrated: true }))).toBe("calibrated");
    expect(seriesKind(group({ unit: "C" }))).toBe("measured");
  });

  it("counts gaps across groups", () => {
    expect(totalGapCount([group({ gaps: [{ start: 1, end: 2 }] }), group()])).toBe(1);
  });

  it("offers farm metrics and reservoir diagnostics only where valid", () => {
    expect(metricOptionsFor("farm_a", "reservoir")).toContain("soil_temp_c");
    expect(metricOptionsFor("reservoir", "reservoir")).toEqual(["dist_cm"]);
  });
});
