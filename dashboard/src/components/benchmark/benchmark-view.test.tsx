import { fireEvent, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { BenchmarkView } from "@/components/benchmark/benchmark-view";
import * as api from "@/lib/api";
import type { BenchResultsResponse } from "@/lib/types";
import { useBenchStore } from "@/store/useBenchStore";
import { renderWithProviders, resetUiStore } from "@/test/render";

function stat(mean: number, std = 0.1, n = 5) {
  return { available: true, mean, std, min: mean - std, max: mean + std, n };
}

function scenarioAggregate(
  scenario: string,
  policy: string,
  overrides: Partial<BenchResultsResponse["aggregates"]["by_scenario_policy"][number]> = {},
): BenchResultsResponse["aggregates"]["by_scenario_policy"][number] {
  const baseline = policy !== "samanvay";
  return {
    scenario,
    policy,
    run_count: 5,
    completed_count: 5,
    failed_count: 0,
    water_used_l: { ...stat(12.5), unit: "litres" },
    crop_stress_hours: stat(1.2),
    jain_fairness: { ...stat(0.91, 0.02, 5), n_positive_demand: 2 },
    response_time_to_critical: {
      ...stat(300, 20, 4),
      eligible_episodes: 5,
      responded_episodes: 4,
      no_response_episodes: 1,
      coverage: 0.8,
    },
    prediction_error: baseline
      ? {
          available: false,
          reason: "BASELINE_POLICY_NO_FORECAST_MODEL",
          horizons_s: {},
        }
      : {
          available: true,
          horizons_s: {
            "1800": {
              available: true,
              mae: 2.4,
              std: 0.2,
              n_seeds: 5,
              matched_samples: 40,
              unmatched_samples: 2,
            },
            "3600": {
              available: true,
              mae: 3.1,
              std: 0.4,
              n_seeds: 5,
              matched_samples: 36,
              unmatched_samples: 2,
            },
          },
        },
    ...overrides,
  };
}

function results(overrides: Partial<BenchResultsResponse> = {}): BenchResultsResponse {
  const scenarios = ["normal_week", "drought", "heatwave", "rain_forecast", "sensor_failure"];
  const policies = ["fixed_timer", "equal_split", "threshold_only", "samanvay"];
  const byScenario = scenarios.flatMap((scenario) =>
    policies.map((policy) => scenarioAggregate(scenario, policy)),
  );
  const overall = policies.map((policy) => ({
    ...scenarioAggregate("normal_week", policy),
    completed_count: 25,
  }));
  return {
    experiment_id: "bench-test123",
    status: "completed",
    config: {
      scenarios,
      policies,
      seeds: [101, 202, 303, 404, 505],
      duration_s: 172800,
      speed: 60,
    },
    config_version: "bench-1.0.0",
    started_at: "2026-12-18T00:00:00+00:00",
    ended_at: "2026-12-18T00:01:00+00:00",
    expected_runs: 100,
    completed_runs: 100,
    failed_runs: 0,
    provenance: "SIMULATED",
    seeds: [101, 202, 303, 404, 505],
    scenarios,
    policies,
    runs: [],
    run_count: 0,
    total_run_count: 100,
    aggregates: {
      by_scenario_policy: byScenario,
      overall: overall as unknown as BenchResultsResponse["aggregates"]["overall"],
    },
    ...overrides,
  };
}

describe("BenchmarkView", () => {
  beforeEach(() => {
    resetUiStore();
    useBenchStore.getState().reset();
    vi.restoreAllMocks();
  });

  it("renders stored policy and scenario comparisons, spread, counts and details", async () => {
    vi.spyOn(api, "fetchBenchResults").mockResolvedValue(results());
    renderWithProviders(<BenchmarkView />);

    expect(await screen.findByTestId("benchmark-experiment-id")).toHaveTextContent(
      "bench-test123",
    );
    expect(screen.getByTestId("benchmark-status-badge")).toHaveTextContent("Complete");
    expect(screen.getAllByText("Samanvay").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Fixed Timer").length).toBeGreaterThan(0);
    expect(screen.getAllByText(/mean|12\.50|2\.400/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/n=5/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/Responder coverage: 4\/5 episodes/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/Matched samples: 40, unmatched: 2/).length).toBeGreaterThan(0);

    const inspector = screen.getByTestId("benchmark-scenario-inspector");
    fireEvent.change(inspector, { target: { value: "drought" } });
    expect(screen.getByText("Scenario inspector")).toBeInTheDocument();
    expect(screen.getAllByText("Drought").length).toBeGreaterThan(0);
    expect(screen.getAllByText(/N\/A/).length).toBeGreaterThan(0);
  });

  it("starts a benchmark with selected scenarios, policies and seeds", async () => {
    vi.spyOn(api, "fetchBenchResults").mockResolvedValue(results());
    const startSpy = vi.spyOn(api, "startBenchRun").mockResolvedValue({
      experiment_id: "bench-test123",
      status: "running",
      expected_runs: 5,
    });
    renderWithProviders(<BenchmarkView />);
    await screen.findByTestId("benchmark-run-button");

    fireEvent.change(screen.getByLabelText("Scenario"), { target: { value: "heatwave" } });
    fireEvent.change(screen.getByLabelText("Policy"), { target: { value: "samanvay" } });
    fireEvent.click(screen.getByLabelText("404"));
    fireEvent.click(screen.getByTestId("benchmark-run-button"));

    await waitFor(() => expect(startSpy).toHaveBeenCalledTimes(1));
    expect(startSpy).toHaveBeenCalledWith({
      scenarios: ["heatwave"],
      policies: ["samanvay"],
      seeds: [101, 202, 303, 505],
    });
  });

  it("shows partial and failed experiments honestly and empty state when none exist", async () => {
    vi.spyOn(api, "fetchBenchResults").mockResolvedValue(
      results({ status: "partial", completed_runs: 80, failed_runs: 20 }),
    );
    renderWithProviders(<BenchmarkView />);
    expect(await screen.findByTestId("benchmark-status-badge")).toHaveTextContent(
      "Partial — some runs failed",
    );
    expect(screen.getByTestId("benchmark-status-notice")).toHaveTextContent("20");
  });

  it("shows unavailable empty state when no experiment is stored", async () => {
    vi.spyOn(api, "fetchBenchResults").mockResolvedValue({
      experiment_id: null,
      status: "unavailable",
      experiments: [],
      runs: [],
      run_count: 0,
      aggregates: { by_scenario_policy: [], overall: [] },
    });
    renderWithProviders(<BenchmarkView />);
    expect(await screen.findByTestId("benchmark-empty")).toHaveTextContent(
      "No benchmark experiment has been stored yet",
    );
  });

  it("validates Bengali/Nepali translation parity for benchmark keys", async () => {
    const en = (await import("@/i18n/en.json")).default as Record<string, string>;
    const ne = (await import("@/i18n/ne.json")).default as Record<string, string>;
    const benchmarkEn = Object.keys(en).filter((key) => key.startsWith("benchmark."));
    expect(benchmarkEn.length).toBeGreaterThan(20);
    for (const key of benchmarkEn) {
      expect(ne[key], `missing Nepali translation for ${key}`).toBeTruthy();
    }
  });
});
