import { screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AnalyticsView } from "@/components/analytics/analytics-view";
import { renderWithProviders } from "@/test/render";
import type { SeriesResponse } from "@/lib/types";
import { useWorldStore } from "@/store/useWorldStore";
import { worldSnapshot } from "@/test/fixtures";

const BASE = "http://127.0.0.1:8000";

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const SERIES: SeriesResponse = {
  node_id: "farm_a",
  metric: "soil_temp_c",
  start: 1_797_059_000,
  end: 1_797_060_000,
  requested_bucket_seconds: 0,
  bucket_seconds: 0,
  limit: 1200,
  gap_threshold_seconds: 30,
  provenance: "sim",
  sample_count: 3,
  point_count: 3,
  invalid_count: 2,
  first_ts: 1_797_059_010,
  last_ts: 1_797_059_030,
  series: [
    {
      unit: "C",
      raw_unit: "C",
      calibrated: false,
      calibration_id: null,
      calibration_version: null,
      point_count: 3,
      sample_count: 3,
      invalid_count: 0,
      min: 21.5,
      max: 22.5,
      points: [
        { kind: "sample", ts: 1_797_059_010, end_ts: null, value: 21.5, raw: 21.5, quality: "ok", samples: 1, min: 21.5, max: 21.5, avg: 21.5 },
        { kind: "sample", ts: 1_797_059_020, end_ts: null, value: 22, raw: 22, quality: "ok", samples: 1, min: 22, max: 22, avg: 22 },
        { kind: "sample", ts: 1_797_059_030, end_ts: null, value: 22.5, raw: 22.5, quality: "ok", samples: 1, min: 22.5, max: 22.5, avg: 22.5 },
      ],
      gaps: [],
    },
    {
      unit: "%",
      raw_unit: "adc",
      calibrated: true,
      calibration_id: "cal-soil-a",
      calibration_version: 2,
      point_count: 2,
      sample_count: 2,
      invalid_count: 0,
      min: 30,
      max: 32,
      points: [
        { kind: "sample", ts: 1_797_059_010, end_ts: null, value: 30, raw: 2100, quality: "raw", samples: 1, min: 30, max: 30, avg: 30 },
        { kind: "sample", ts: 1_797_059_020, end_ts: null, value: 32, raw: 2150, quality: "raw", samples: 1, min: 32, max: 32, avg: 32 },
      ],
      gaps: [{ start: 1_797_059_020, end: 1_797_059_030 }],
    },
  ],
};

function stubFetch(series: SeriesResponse | { status: number }) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/analytics/series")) {
        if ("status" in series) {
          return jsonResponse({ error: "Server error", code: "INTERNAL" }, series.status);
        }
        return jsonResponse(series);
      }
      if (url.includes("/api/analytics/events")) {
        return jsonResponse({
          count: 1,
          start: SERIES.start,
          end: SERIES.end,
          events: [
            {
              id: "evt-1",
              ts: 1_797_059_015,
              kind: "node_status",
              severity: "info",
              title: "farm_a went offline",
              description: "LWT reported offline.",
              source: "node_status_events",
              node_id: "farm_a",
              details: { state: "offline" },
            },
          ],
        });
      }
      throw new Error(`Unexpected request ${url}`);
    }),
  );
}

describe("AnalyticsView", () => {
  beforeEach(() => {
    vi.stubEnv("NEXT_PUBLIC_BACKEND_URL", BASE);
    useWorldStore.getState().applySnapshot(worldSnapshot());
  });

  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
  });

  it("plots stored series with provenance, quality and gaps", async () => {
    stubFetch(SERIES);
    renderWithProviders(<AnalyticsView />);

    expect(await screen.findByText(/Calibrated estimate \(%\)/)).toBeInTheDocument();
    expect(screen.getByText(/Measured value \(C\)/)).toBeInTheDocument();
    expect(screen.getByText("Estimated")).toBeInTheDocument();
    expect(screen.getByText(/2 invalid readings excluded/)).toBeInTheDocument();
    expect(screen.getByText(/1 gaps kept as gaps/)).toBeInTheDocument();
    expect(screen.getAllByText("Simulated — per configuration").length).toBeGreaterThan(0);
    expect(screen.getByText(/calibration cal-soil-a v2/)).toBeInTheDocument();
  });

  it("shows the persisted event list and its details", async () => {
    stubFetch(SERIES);
    renderWithProviders(<AnalyticsView />);

    expect(await screen.findByText("farm_a went offline")).toBeInTheDocument();
    expect(screen.getByText(/node_status_events/)).toBeInTheDocument();
  });

  it("shows an honest empty state when the backend has no readings", async () => {
    stubFetch({ ...SERIES, sample_count: 0, point_count: 0, series: [], first_ts: null, last_ts: null });
    renderWithProviders(<AnalyticsView />);

    expect(await screen.findByText("No stored readings in this range")).toBeInTheDocument();
    expect(screen.queryByText(/Calibrated estimate/)).toBeNull();
  });

  it("shows an error state when the analytics request fails", async () => {
    stubFetch({ status: 500 });
    renderWithProviders(<AnalyticsView />);

    expect(await screen.findByText("History could not be loaded")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});
