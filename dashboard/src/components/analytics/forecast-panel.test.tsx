import { screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ForecastPanel } from "./forecast-panel";
import * as api from "@/lib/api";
import type { ForecastFarm, ForecastResponse } from "@/lib/types";
import { renderWithProviders } from "@/test/render";

function output(value: number | null, model = "ridge") {
  return {
    value,
    model: value === null ? "none" : model,
    status: value === null ? "unavailable" : "valid",
    clipped: false,
    raw_value: value,
    bounds: { min: 0, max: 100 },
    warning: null,
    reason: value === null ? "NO_VALID_MODEL" : null,
    fallback_reason: null,
  };
}

function farm(overrides: Partial<ForecastFarm> = {}): ForecastFarm {
  return {
    farm_id: "farm_a",
    configured: true,
    deployment_status: "active",
    status: "valid",
    status_reason: "OK",
    reasons: ["OK"],
    forecast_timestamp: 1_700_000_000,
    last_input_timestamp: 1_699_999_700,
    current_moisture: 42.5,
    current_calibrated_moisture: 42.5,
    moisture_unit: "%",
    critical_threshold: 25,
    wilt_threshold: 25,
    m_min: 15,
    target_moisture: 60,
    predicted_moisture_30m: 40.1,
    predicted_moisture_60m: 37.8,
    forecast_30m: output(40.1),
    forecast_60m: output(37.8),
    ttc_hours: 4.2,
    ttc_status: "available",
    ttc_reason: null,
    ttc_model: "exponential_decay_fallback",
    ttc_source: {},
    selected_model: {
      moisture_30m: "ridge",
      moisture_60m: "ridge",
      ttc: "exponential_decay_fallback",
    },
    model_training_timestamp: 1_699_900_000,
    model_version: "v1",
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
    data_quality: {},
    prediction_bounds: { min: 0, max: 100 },
    clipping_warning: false,
    warnings: [],
    ...overrides,
  };
}

function payload(farms: ForecastFarm[]): ForecastResponse {
  return {
    generated_at: 1_700_000_000,
    active_pack: "irrigation",
    forecast_version: "1.0.0",
    model_name: "samanvay-forecaster-v1",
    weather_available: false,
    rain_probability_available: false,
    feature_schema: [],
    rain_feature_schema: [],
    prediction_bounds: { min: 0, max: 100 },
    ttc_step_s: 300,
    ttc_horizon_h: 48,
    count: farms.length,
    farms,
  };
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("ForecastPanel", () => {
  it("shows 30m, 60m, TTC, model and simulated provenance for a valid farm", async () => {
    vi.spyOn(api, "fetchForecast").mockResolvedValue(payload([farm()]));
    renderWithProviders(<ForecastPanel />);
    await waitFor(() => {
      expect(screen.getByTestId("forecast-farm-farm_a")).toBeInTheDocument();
    });
    expect(screen.getByText("40.1%")).toBeInTheDocument();
    expect(screen.getByText("37.8%")).toBeInTheDocument();
    expect(screen.getByText("4.2 h")).toBeInTheDocument();
    expect(screen.getByText("Trained on simulated data")).toBeInTheDocument();
  });

  it("shows an explicit unavailable state instead of a number", async () => {
    vi.spyOn(api, "fetchForecast").mockResolvedValue(
      payload([
        farm({
          farm_id: "farm_b",
          status: "insufficient_data",
          predicted_moisture_30m: null,
          predicted_moisture_60m: null,
          forecast_30m: output(null),
          forecast_60m: output(null),
          ttc_hours: null,
          ttc_status: "unavailable",
          training_provenance: {
            provenance: "NONE",
            sources: [],
            badge: "not_trained",
            label: "No trained model",
            trained_on_simulated: false,
            includes_simulated: false,
            trained_on_real: false,
          },
          model_training_timestamp: null,
        }),
      ]),
    );
    renderWithProviders(<ForecastPanel />);
    await waitFor(() => {
      expect(screen.getByText("Insufficient data")).toBeInTheDocument();
    });
    expect(screen.getByText(/not available for this farm/i)).toBeInTheDocument();
    expect(screen.getAllByText(/No trained model/).length).toBeGreaterThan(0);
  });

  it("shows an honest error when the forecast cannot be loaded", async () => {
    vi.spyOn(api, "fetchForecast").mockRejectedValue(new Error("down"));
    renderWithProviders(<ForecastPanel />);
    await waitFor(() => {
      expect(screen.getByRole("alert")).toBeInTheDocument();
    });
  });
});
