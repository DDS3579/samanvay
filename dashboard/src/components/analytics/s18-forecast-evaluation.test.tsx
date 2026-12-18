import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { MoistureForecastSection } from "@/components/analytics/forecast-overlay";
import { PredictionAccuracySection } from "@/components/analytics/prediction-accuracy";
import { renderWithProviders } from "@/test/render";
import type {
  ForecastEvaluationResponse,
  ForecastFarm,
  ForecastResponse,
  SeriesGroup,
} from "@/lib/types";

const BASE = "http://127.0.0.1:8000";

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function pngResponse() {
  const bytes = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
  return new Response(new Blob([bytes], { type: "image/png" }), {
    status: 200,
    headers: {
      "Content-Type": "image/png",
      "Content-Disposition": 'attachment; filename="s18_overlay_farm_a.png"',
      "X-Export-Filename": "s18_overlay_farm_a.png",
    },
  });
}

function farm(overrides: Partial<ForecastFarm> = {}): ForecastFarm {
  const ts = 1_797_060_000;
  return {
    farm_id: "farm_a",
    configured: true,
    deployment_status: "active",
    status: "valid",
    status_reason: null,
    reasons: [],
    forecast_timestamp: ts,
    last_input_timestamp: ts - 30,
    current_moisture: 31,
    current_calibrated_moisture: 31,
    moisture_unit: "%",
    critical_threshold: 20,
    wilt_threshold: 15,
    m_min: 10,
    target_moisture: 40,
    predicted_moisture_30m: 30.2,
    predicted_moisture_60m: 29.5,
    forecast_30m: {
      value: 30.2,
      model: "ridge",
      status: "valid",
      clipped: false,
      raw_value: 30.2,
      bounds: {},
      warning: null,
      reason: null,
      fallback_reason: null,
    },
    forecast_60m: {
      value: 29.5,
      model: "ridge",
      status: "valid",
      clipped: false,
      raw_value: 29.5,
      bounds: {},
      warning: null,
      reason: null,
      fallback_reason: null,
    },
    ttc_hours: 6,
    ttc_status: "available",
    ttc_reason: null,
    ttc_model: "exponential_decay",
    ttc_source: {},
    selected_model: { moisture_30m: "ridge", moisture_60m: "ridge" },
    model_training_timestamp: ts - 3600,
    model_version: "2026-01-01T00:00:00Z",
    validation_metrics: {},
    training_provenance: {
      provenance: "SYNTHETIC",
      sources: [],
      badge: "trained_on_simulated",
      label: "Trained on simulated data",
      trained_on_simulated: true,
      includes_simulated: false,
      trained_on_real: false,
    },
    data_quality: { age_seconds: 30 },
    prediction_bounds: { min: 0, max: 100 },
    clipping_warning: false,
    warnings: [],
    ...overrides,
  };
}

function forecastResponse(item: ForecastFarm): ForecastResponse {
  return {
    generated_at: 1_797_060_000,
    active_pack: "default",
    forecast_version: "s17-v1",
    model_name: "ridge",
    weather_available: false,
    rain_probability_available: false,
    feature_schema: [],
    rain_feature_schema: [],
    prediction_bounds: { min: 0, max: 100 },
    ttc_step_s: 300,
    ttc_horizon_h: 24,
    count: 1,
    farms: [item],
  };
}

function group(overrides: Partial<SeriesGroup> = {}): SeriesGroup {
  return {
    unit: "%",
    raw_unit: "adc",
    calibrated: true,
    calibration_id: "cal-soil-a",
    calibration_version: 2,
    point_count: 4,
    sample_count: 4,
    invalid_count: 0,
    min: 29,
    max: 32,
    points: [
      { kind: "sample", ts: 1_797_059_100, end_ts: null, value: 32, raw: 2150, quality: "ok", samples: 1, min: 32, max: 32, avg: 32 },
      { kind: "sample", ts: 1_797_059_200, end_ts: null, value: 31.5, raw: 2130, quality: "ok", samples: 1, min: 31.5, max: 31.5, avg: 31.5 },
      { kind: "sample", ts: 1_797_059_600, end_ts: null, value: 30.8, raw: 2110, quality: "ok", samples: 1, min: 30.8, max: 30.8, avg: 30.8 },
      { kind: "sample", ts: 1_797_059_700, end_ts: null, value: 31, raw: 2120, quality: "ok", samples: 1, min: 31, max: 31, avg: 31 },
    ],
    gaps: [{ start: 1_797_059_200, end: 1_797_059_600 }],
    ...overrides,
  };
}

const EVALUATION: ForecastEvaluationResponse = {
  generated_at: 1_797_070_000,
  status: "available",
  reason: null,
  counts: { total: 3, matched: 2, awaiting_actual: 1, unmatched: 0 },
  matching: { tolerance_s: 300 },
  filters: {},
  groups: [
    {
      farm_id: "farm_a",
      horizon_s: 1800,
      horizon_minutes: 30,
      training_provenance: "SYNTHETIC",
      source: "sim",
      model_name: "ridge",
      model_version: "v1",
      sample_count: 2,
      mae: 0.4,
      r2: 0.91,
      interval_start: 1_797_061_800,
      interval_end: 1_797_063_600,
      status: "valid",
      reason: null,
    },
  ],
  matches: [
    {
      id: "fs-1",
      farm_id: "farm_a",
      forecast_timestamp: 1_797_060_000,
      target_timestamp: 1_797_061_800,
      horizon_s: 1800,
      horizon_minutes: 30,
      predicted_moisture: 30.2,
      model_name: "ridge",
      model_version: "v1",
      training_provenance: "SYNTHETIC",
      source_reading_timestamp: 1_797_059_700,
      forecast_status: "valid",
      quality_status: "valid",
      source: "sim",
      actual_moisture: 30.6,
      actual_timestamp: 1_797_061_830,
      match_status: "MATCHED",
      match_reason: "WITHIN_TOLERANCE",
      match_distance_s: 30,
      matched_at: 1_797_062_000,
      created_at: 1_797_060_000,
    },
    {
      id: "fs-2",
      farm_id: "farm_a",
      forecast_timestamp: 1_797_060_000,
      target_timestamp: 1_797_063_600,
      horizon_s: 1800,
      horizon_minutes: 30,
      predicted_moisture: 29.5,
      model_name: "ridge",
      model_version: "v1",
      training_provenance: "SYNTHETIC",
      source_reading_timestamp: 1_797_059_700,
      forecast_status: "valid",
      quality_status: "valid",
      source: "sim",
      actual_moisture: 29.0,
      actual_timestamp: 1_797_063_580,
      match_status: "MATCHED",
      match_reason: "WITHIN_TOLERANCE",
      match_distance_s: 20,
      matched_at: 1_797_064_000,
      created_at: 1_797_060_000,
    },
  ],
  offline_validation: [
    {
      farm_id: "farm_a",
      horizon_s: 1800,
      horizon_minutes: 30,
      model_name: "ridge",
      model_version: "v1",
      training_provenance: "SYNTHETIC",
      evaluation_source: "offline_synthetic_validation",
      sample_count: 14011,
      mae: 0.7268,
      r2: 0.9365,
      interval_start: 1_797_000_000,
      interval_end: 1_797_060_000,
      persistence_baseline: { mae: 0.9283, r2: 0.8971 },
      trained_at: "2026-01-01T00:00:00Z",
      status: "available",
    },
  ],
};

describe("S-18 MoistureForecastSection", () => {
  beforeEach(() => {
    vi.stubEnv("NEXT_PUBLIC_BACKEND_URL", BASE);
  });
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("draws observed solid segments with gaps and a dashed forecast at +30/+60 timestamps", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => jsonResponse(forecastResponse(farm()))),
    );
    renderWithProviders(
      <MoistureForecastSection
        farmId="farm_a"
        farmLabel="North field"
        groups={[group()]}
        seriesStart={1_797_059_000}
        seriesEnd={1_797_060_000}
      />,
    );

    expect(await screen.findByTestId("forecast-path")).toBeInTheDocument();
    expect(screen.getByText("Observed")).toBeInTheDocument();
    expect(screen.getByText("Forecast")).toBeInTheDocument();
    expect(screen.getAllByTestId("forecast-point-30")[0]).toHaveAttribute(
      "data-target-timestamp",
      String(1_797_060_000 + 1800),
    );
    expect(screen.getAllByTestId("forecast-point-60")[0]).toHaveAttribute(
      "data-target-timestamp",
      String(1_797_060_000 + 3600),
    );
    expect(screen.getAllByTestId("forecast-point-60")[0]).toHaveAttribute(
      "data-forecast-horizon",
      "60",
    );
    const forecastPath = screen.getByTestId("forecast-path");
    expect(forecastPath).toHaveAttribute("stroke-dasharray", "8 5");
    const observedGroups = document.querySelectorAll('[data-series="observed"] path');
    expect(observedGroups.length).toBeGreaterThanOrEqual(1);
    expect(observedGroups[0]).not.toHaveAttribute("stroke-dasharray");
    expect(screen.getByTestId("overlay-simulated-badge")).toHaveTextContent(
      "SIMULATED DATA",
    );
    expect(screen.getByText(/ridge/)).toBeInTheDocument();
    expect(screen.getByText(/Input freshness/)).toBeInTheDocument();
  });

  it("keeps disconnected observed runs as separate paths", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => jsonResponse(forecastResponse(farm()))),
    );
    const { container } = renderWithProviders(
      <MoistureForecastSection
        farmId="farm_a"
        farmLabel="North field"
        groups={[group()]}
        seriesStart={1_797_059_000}
        seriesEnd={1_797_060_000}
      />,
    );
    await screen.findByTestId("forecast-path");
    expect(container.querySelectorAll('[data-series="observed"] path').length).toBe(2);
  });

  it("shows an honest unavailable state and refuses export when forecast is invalid", async () => {
    const stale = farm({
      status: "stale_input",
      status_reason: "STALE_INPUT",
      predicted_moisture_30m: null,
      predicted_moisture_60m: null,
    });
    const fetchMock = vi.fn(async () => jsonResponse(forecastResponse(stale)));
    vi.stubGlobal("fetch", fetchMock);
    renderWithProviders(
      <MoistureForecastSection
        farmId="farm_a"
        farmLabel="North field"
        groups={[group()]}
        seriesStart={1_797_059_000}
        seriesEnd={1_797_060_000}
      />,
    );

    expect(await screen.findByTestId("forecast-overlay-unavailable")).toHaveTextContent(
      "Forecast unavailable",
    );
    expect(screen.queryByTestId("forecast-path")).toBeNull();
    expect(screen.getByText("No forecast segment is drawn.")).toBeInTheDocument();
    const button = screen.getByRole("button", { name: /Export overlay PNG/i });
    expect(button).toBeDisabled();
  });

  it("downloads a PNG from the export route", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/api/forecast/export")) {
          return pngResponse();
        }
        return jsonResponse(forecastResponse(farm()));
      }),
    );
    URL.createObjectURL = vi.fn(() => "blob:test");
    URL.revokeObjectURL = vi.fn();
    const clickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => undefined);

    renderWithProviders(
      <MoistureForecastSection
        farmId="farm_a"
        farmLabel="North field"
        groups={[group()]}
        seriesStart={1_797_059_000}
        seriesEnd={1_797_060_000}
      />,
    );

    await screen.findByTestId("forecast-path");
    fireEvent.click(screen.getByRole("button", { name: /Export overlay PNG/i }));
    await waitFor(() => expect(clickSpy).toHaveBeenCalled());
    const exportCall = (fetch as unknown as ReturnType<typeof vi.fn>).mock.calls.find(
      (call) => String(call[0]).includes("/api/forecast/export"),
    );
    expect(String(exportCall?.[0])).toContain("kind=overlay");
    expect(String(exportCall?.[0])).toContain("farm_id=farm_a");
  });
});

describe("S-18 PredictionAccuracySection", () => {
  beforeEach(() => {
    vi.stubEnv("NEXT_PUBLIC_BACKEND_URL", BASE);
  });
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("renders scatter points, diagonal, metrics and separate offline validation", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => jsonResponse(EVALUATION)),
    );
    renderWithProviders(
      <PredictionAccuracySection farmId="farm_a" farmLabel="North field" />,
    );

    expect(await screen.findByTestId("accuracy-scatter")).toBeInTheDocument();
    expect(screen.getAllByTestId("accuracy-point")).toHaveLength(2);
    expect(screen.getByTestId("accuracy-diagonal")).toBeInTheDocument();
    expect(screen.getByTestId("metric-mae")).toHaveTextContent("0.4000%");
    expect(screen.getByTestId("metric-r2")).toHaveTextContent("0.9100");
    expect(screen.getByTestId("metric-samples")).toHaveTextContent("2");
    expect(screen.getByTestId("offline-validation")).toHaveTextContent(
      "Offline validation (S-17 held-out)",
    );
    expect(screen.getByTestId("offline-synthetic-badge")).toBeInTheDocument();
    expect(screen.getAllByText(/0\.7268/).length).toBeGreaterThan(0);
    expect(screen.getByTestId("operational-evaluation")).toBeInTheDocument();
    expect(screen.getByTestId("forecast-evaluation-context")).toHaveTextContent(
      "North field",
    );
    expect(screen.getAllByText(/SYNTHETIC|Synthetic/).length).toBeGreaterThan(0);
  });

  it("shows empty state and no fabricated zero metrics when no matches exist", async () => {
    const empty: ForecastEvaluationResponse = {
      ...EVALUATION,
      status: "unavailable",
      reason: "NO_MATCHED_OBSERVATIONS",
      counts: { total: 2, matched: 0, awaiting_actual: 2, unmatched: 0 },
      groups: [],
      matches: [],
      offline_validation: [],
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => jsonResponse(empty)),
    );
    renderWithProviders(
      <PredictionAccuracySection farmId="farm_a" farmLabel="North field" />,
    );

    expect(await screen.findByTestId("accuracy-empty")).toBeInTheDocument();
    expect(screen.getByText("No matched observations yet")).toBeInTheDocument();
    expect(screen.queryByTestId("metric-mae")).toBeNull();
    expect(screen.queryByTestId("accuracy-diagonal")).toBeNull();
    expect(
      screen.getByRole("button", { name: /Export accuracy PNG/i }),
    ).toBeDisabled();
    expect(
      screen.getByRole("button", { name: /Export summary PNG/i }),
    ).toBeDisabled();
    expect(screen.getByTestId("offline-validation")).toHaveTextContent(
      "No offline validation metrics are available",
    );
  });

  it("shows undefined R-squared for one sample and switches 30/60 horizons separately", async () => {
    const oneSample: ForecastEvaluationResponse = {
      ...EVALUATION,
      groups: [
        {
          ...EVALUATION.groups[0],
          sample_count: 1,
          r2: null,
        },
      ],
      matches: [EVALUATION.matches[0]],
    };
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("horizon_minutes=60")) {
        return jsonResponse({
          ...oneSample,
          generated_at: 1_797_080_000,
          groups: [
            {
              ...EVALUATION.groups[0],
              horizon_s: 3600,
              horizon_minutes: 60,
              model_name: "exponential_decay",
              sample_count: 3,
              mae: 0.8,
              r2: 0.5,
            },
          ],
          offline_validation: [],
        });
      }
      return jsonResponse(oneSample);
    });
    vi.stubGlobal("fetch", fetchMock);
    renderWithProviders(
      <PredictionAccuracySection farmId="farm_a" farmLabel="North field" />,
    );

    expect(await screen.findByTestId("metric-r2")).toHaveTextContent("Undefined");
    expect(screen.getByText(/R-squared is undefined/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "60 minutes" }));
    await waitFor(() =>
      expect(screen.getByTestId("evaluation-group")).toHaveAttribute(
        "data-model",
        "exponential_decay",
      ),
    );
    expect(
      fetchMock.mock.calls.some((call) => String(call[0]).includes("horizon_minutes=60")),
    ).toBe(true);
    expect(screen.getByTestId("metric-samples")).toHaveTextContent("3");
  });

  it("requests an accuracy PNG export with farm and horizon", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/api/forecast/export")) {
          return pngResponse();
        }
        return jsonResponse(EVALUATION);
      }),
    );
    URL.createObjectURL = vi.fn(() => "blob:test");
    URL.revokeObjectURL = vi.fn();
    const clickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => undefined);

    renderWithProviders(
      <PredictionAccuracySection farmId="farm_a" farmLabel="North field" />,
    );
    await screen.findByTestId("accuracy-scatter");
    fireEvent.click(screen.getByRole("button", { name: /Export accuracy PNG/i }));
    await waitFor(() => expect(clickSpy).toHaveBeenCalled());
    const exportCall = (fetch as unknown as ReturnType<typeof vi.fn>).mock.calls.find(
      (call) => String(call[0]).includes("/api/forecast/export"),
    );
    expect(String(exportCall?.[0])).toContain("kind=accuracy");
    expect(String(exportCall?.[0])).toContain("horizon_minutes=30");
  });
});
