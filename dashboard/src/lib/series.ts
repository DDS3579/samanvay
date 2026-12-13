/**
 * Chart data helpers. Pure functions only: no values are invented here.
 *
 * A series keeps its gaps. The chart draws one path segment per continuous run
 * of points, so a missing interval never looks like a continuous line.
 */

import type { SeriesGroup, SeriesPoint } from "@/lib/types";

export type RangeId = "15m" | "1h" | "6h" | "24h";

export interface RangeOption {
  id: RangeId;
  seconds: number;
  /** Server-side bucket in seconds. 0 keeps individual samples. */
  bucket: number;
}

export const RANGES: readonly RangeOption[] = [
  { id: "15m", seconds: 15 * 60, bucket: 0 },
  { id: "1h", seconds: 60 * 60, bucket: 60 },
  { id: "6h", seconds: 6 * 3600, bucket: 300 },
  { id: "24h", seconds: 24 * 3600, bucket: 900 },
];

export function rangeFor(id: RangeId): RangeOption {
  return RANGES.find((option) => option.id === id) ?? RANGES[0];
}

export const FARM_METRICS = ["soil_raw", "soil_temp_c", "air_temp_c", "humidity_pct"] as const;
export const RESERVOIR_METRICS = ["dist_cm"] as const;

export function metricOptionsFor(nodeId: string, reservoirId: string): string[] {
  return nodeId === reservoirId ? [...RESERVOIR_METRICS] : [...FARM_METRICS];
}

/** Contiguous runs of points, split at every recorded gap. */
export function segmentPoints(
  points: SeriesPoint[],
  gaps: { start: number; end: number }[],
): SeriesPoint[][] {
  if (points.length === 0) {
    return [];
  }
  const sorted = [...points].sort((left, right) => left.ts - right.ts);
  const segments: SeriesPoint[][] = [];
  let current: SeriesPoint[] = [];

  for (const point of sorted) {
    const previous = current[current.length - 1];
    const previousEnd = previous ? (previous.end_ts ?? previous.ts) : null;
    const inGap =
      previousEnd !== null &&
      gaps.some((gap) => gap.start >= previousEnd && gap.end <= point.ts && gap.end > gap.start);

    if (previous && (inGap || point.ts - previousEnd! > gapThreshold(previous))) {
      segments.push(current);
      current = [];
    }
    current.push(point);
  }
  if (current.length > 0) {
    segments.push(current);
  }
  return segments;
}

function gapThreshold(previous: SeriesPoint): number {
  const span = previous.end_ts !== null ? previous.end_ts - previous.ts : 0;
  return Math.max(span * 4, 120);
}

export interface YDomain {
  min: number;
  max: number;
}

/** Value domain with padding. Percentage values stay inside 0-100. */
export function yDomain(groups: SeriesGroup[]): YDomain {
  const values: number[] = [];
  for (const group of groups) {
    for (const point of group.points) {
      if (point.value !== null && Number.isFinite(point.value)) {
        values.push(point.value);
      }
    }
  }
  if (values.length === 0) {
    return { min: 0, max: 1 };
  }

  const onlyPercent = groups.length > 0 && groups.every((group) => group.unit === "%");
  let min = Math.min(...values);
  let max = Math.max(...values);

  if (onlyPercent) {
    min = Math.max(0, Math.min(0, min) - 5);
    max = Math.min(100, Math.max(100, max) + 5);
    if (max - min < 10) {
      min = Math.max(0, min - 5);
      max = Math.min(100, max + 5);
    }
    return { min, max };
  }

  if (max === min) {
    const pad = Math.abs(max) * 0.1 || 1;
    return { min: min - pad, max: max + pad };
  }
  const pad = (max - min) * 0.1;
  return { min: min - pad, max: max + pad };
}

export function nearestIndex(points: SeriesPoint[], ts: number): number {
  if (points.length === 0) {
    return -1;
  }
  let best = 0;
  let bestDistance = Math.abs(points[0].ts - ts);
  for (let index = 1; index < points.length; index += 1) {
    const distance = Math.abs(points[index].ts - ts);
    if (distance < bestDistance) {
      best = index;
      bestDistance = distance;
    }
  }
  return best;
}

/** Label for the series provenance in the legend. */
export function seriesKind(group: SeriesGroup): "calibrated" | "raw" | "measured" {
  if (group.calibrated) {
    return "calibrated";
  }
  if (group.unit === "adc" || group.unit === "cm") {
    return "raw";
  }
  return "measured";
}

export function formatPointValue(point: SeriesPoint): string {
  if (point.value === null || !Number.isFinite(point.value)) {
    return "—";
  }
  const digits = Math.abs(point.value) >= 100 ? 0 : 1;
  return point.value.toFixed(digits);
}

export function totalGapCount(groups: SeriesGroup[]): number {
  return groups.reduce((total, group) => total + group.gaps.length, 0);
}
