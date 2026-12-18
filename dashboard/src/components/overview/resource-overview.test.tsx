import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import { ResourceOverview } from "@/components/overview/resource-overview";
import type { ReservoirForecast } from "@/lib/types";
import { useReservoirForecastStore } from "@/store/useReservoirForecastStore";
import { useWorldStore } from "@/store/useWorldStore";
import { reservoir, worldSnapshot } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";

function forecast(overrides: Partial<ReservoirForecast> = {}): ReservoirForecast {
  return {
    version: "1.0.0",
    method: "theil_sen_60min_median_bins",
    reservoir_id: "reservoir",
    generated_at: 1_797_060_000,
    last_update: 1_797_060_000,
    status: "valid",
    available: true,
    trustworthy: true,
    reserve_floor_pct: 15,
    horizon_h: 48,
    window_minutes: 60,
    current_level_pct: 56,
    input_age_s: 5,
    data_quality: "GOOD",
    stale: false,
    sample_count: 12,
    rate_unit: "pp_per_hour",
    depletion_rate_pp_per_hour: 4,
    net_depletion_rate_pp_per_hour: 4,
    net_depletion_rate_unit: "pp_per_hour",
    litres_per_hour: null,
    volume_basis: "percentage",
    volume_mapping: { available: false, version: null, reason: "VOLUME_MAPPING_NOT_CONFIGURED" },
    time_to_floor_hours: 10.25,
    crossing_timestamp: 1_797_096_900,
    confidence: "high",
    expected_refill: { available: false, status: "UNKNOWN", reason: "REFILL_UNKNOWN" },
    drought: null,
    ...overrides,
  };
}

describe("ResourceOverview", () => {
  beforeEach(() => {
    useWorldStore.getState().reset();
    useReservoirForecastStore.getState().reset();
  });

  it("labels the raw distance as secondary and never converts it to a fill percentage", () => {
    useWorldStore.getState().applySnapshot(worldSnapshot());
    const { container } = renderWithProviders(<ResourceOverview />);

    expect(screen.getByText("Sensor distance (secondary)")).toBeInTheDocument();
    expect(screen.getByText("42.8")).toBeInTheDocument();
    expect(screen.getByText(/not a fill level/i)).toBeInTheDocument();
    expect(container.textContent).not.toContain("%");
  });

  it("uses the pack label for the resource", () => {
    useWorldStore.getState().applySnapshot(worldSnapshot());
    renderWithProviders(<ResourceOverview />);

    expect(screen.getByText(/Reservoir overview/i)).toBeInTheDocument();
  });

  it("reflects an offline reservoir through the status badge", () => {
    useWorldStore.getState().applySnapshot(
      worldSnapshot({ reservoir: reservoir({ connection_state: "offline" }) }),
    );
    renderWithProviders(<ResourceOverview />);

    expect(screen.getAllByText("Offline").length).toBeGreaterThan(0);
    expect(screen.getByText(/node is offline/i)).toBeInTheDocument();
  });

  it("shows a reserve-floor estimate and percentage basis for a valid forecast", () => {
    useWorldStore.getState().applySnapshot(worldSnapshot());
    useReservoirForecastStore.getState().applyForecast(
      forecast({
        available: true,
        status: "valid",
        current_level_pct: 56.0,
        reserve_floor_pct: 15.0,
        net_depletion_rate_pp_per_hour: 4.0,
        time_to_floor_hours: 10.25,
        crossing_timestamp: 1_797_096_900,
        confidence: "high",
      }),
    );
    renderWithProviders(<ResourceOverview />);

    expect(screen.getByText("Reserve-floor forecast")).toBeInTheDocument();
    expect(screen.getByText("Current calibrated level: 56.0%")).toBeInTheDocument();
    expect(screen.getByText("Configured reserve floor: 15.0%")).toBeInTheDocument();
    expect(screen.getByText("Net depletion: 4.00 pp/h")).toBeInTheDocument();
    expect(screen.getByText("Reserve floor in approximately 10.3 h")).toBeInTheDocument();
    expect(screen.getByText(/configured reserve floor, not an empty tank/i)).toBeInTheDocument();
    expect(screen.getByText(/No validated litre mapping exists/i)).toBeInTheDocument();
    expect(screen.queryByText(/Validated volume rate/i)).toBeNull();
    expect(screen.getByText("Expected refill: unknown")).toBeInTheDocument();
  });

  it("shows an explicit reason and no countdown when the forecast is unavailable", () => {
    useWorldStore.getState().applySnapshot(worldSnapshot());
    useReservoirForecastStore.getState().applyForecast(
      forecast({
        available: false,
        status: "unavailable",
        reason: "RESERVOIR_STALE",
        stale: true,
        current_level_pct: 50.0,
        net_depletion_rate_pp_per_hour: null,
        time_to_floor_hours: null,
        crossing_timestamp: null,
        confidence: "unavailable",
      }),
    );
    renderWithProviders(<ResourceOverview />);

    expect(screen.getByText("Reserve-floor estimate unavailable")).toBeInTheDocument();
    expect(screen.getByText("Reason: Reservoir telemetry is stale.")).toBeInTheDocument();
    expect(screen.getByText("Input data is stale.")).toBeInTheDocument();
    expect(screen.queryByText(/Reserve floor in approximately/i)).toBeNull();
  });

  it("shows the active drought notice with reason, refill and configured floor", () => {
    useWorldStore.getState().applySnapshot(worldSnapshot());
    useReservoirForecastStore.getState().applyForecast(
      forecast({
        available: true,
        status: "valid",
        time_to_floor_hours: 8.5,
        crossing_timestamp: 1_797_090_600,
        drought_mode_active: true,
        drought_activation_reason: "S-20 forecast predicts the reservoir will reach the reserve floor before refill.",
        drought_activation_source: "S20_FORECAST",
        drought: {
          active: true,
          activated_at: 1_797_060_000,
          activation_reason: "S-20 forecast predicts the reservoir will reach the reserve floor before refill.",
          activation_source: "S20_FORECAST",
          evidence: {},
          reserve_escalation_status: "APPLIED",
          configuration_complete: true,
          normal_reserve_floor_l: 5,
          effective_reserve_floor_l: 10,
          configured_drought_reserve_floor_l: 10,
          critical_only: true,
          forecast_status: "AVAILABLE",
          operator_suppressed: false,
          deactivated_at: null,
          deactivation_reason: null,
          deactivation_actor: null,
        },
      }),
    );
    renderWithProviders(<ResourceOverview />);

    expect(screen.getByText("Drought mode active")).toBeInTheDocument();
    expect(screen.getByText(/S-20 forecast predicts/i)).toBeInTheDocument();
    expect(screen.getByText("Activation source: S20_FORECAST")).toBeInTheDocument();
    expect(screen.getByText("Forecast reserve-floor estimate: 8.5 h")).toBeInTheDocument();
    expect(screen.getByText(/unknown \(conservative policy\)/i)).toBeInTheDocument();
    expect(screen.getByText("Effective drought reserve floor: 10.0 L")).toBeInTheDocument();
  });

  it("shows no value instead of zero when the distance is missing", () => {
    useWorldStore.getState().applySnapshot(
      worldSnapshot({
        reservoir: reservoir({
          metrics: [
            {
              metric: "dist_cm",
              value: null,
              raw: null,
              unit: "cm",
              received_at: null,
              age_seconds: null,
              quality: "missing",
              calibrated: false,
            },
          ],
        }),
      }),
    );
    renderWithProviders(<ResourceOverview />);

    expect(screen.getByText("No value")).toBeInTheDocument();
    expect(screen.queryByText("0.0")).toBeNull();
  });
});
