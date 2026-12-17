import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen } from "@testing-library/react";

import type { SimStatus } from "@/lib/types";
import { useSimStore } from "@/store/useSimStore";
import { renderWithProviders } from "@/test/render";

const apiMocks = vi.hoisted(() => ({
  fetchSimStatus: vi.fn(),
  fetchSimScenarios: vi.fn(),
  startSimulation: vi.fn(),
  pauseSimulation: vi.fn(),
  resumeSimulation: vi.fn(),
  stopSimulation: vi.fn(),
  resetSimulation: vi.fn(),
  setSimulationSpeed: vi.fn(),
}));

vi.mock("@/lib/api", () => apiMocks);

import { SimulationPanel } from "./simulation-panel";

function status(overrides: Partial<SimStatus> = {}): SimStatus {
  return {
    simulation_mode: true,
    available: true,
    provenance: "SIMULATED",
    simulation_only: true,
    state: "running",
    run_id: "sim-abc123",
    scenario_id: "heatwave",
    seed: 42,
    speed: 10,
    paused: false,
    virtual_now: 1767225600 + 3600,
    virtual_start: 1767225600,
    elapsed_s: 3600,
    duration_s: 172800,
    remaining_s: 169200,
    active_nodes: ["farm_a", "farm_b", "reservoir"],
    active_faults: [],
    fault_timeline: [
      {
        id: "f1",
        type: "STUCK_SENSOR",
        node_id: "farm_a",
        sensor: "soil_raw",
        start_s: 3600,
        duration_s: 1800,
        params: {},
        state: "active",
      },
    ],
    pumps: {
      farm_a: { pump_on: true, active_cmd_id: "cmd-1", remaining_s: 25, flow_lps: 0.06 },
      farm_b: { pump_on: false, active_cmd_id: null, remaining_s: null, flow_lps: 0 },
    },
    reservoir: { volume_l: 296.4, capacity_l: 500, level_pct: 59.28, geometry: "constant_cross_section" },
    weather: {
      air_temp_c: 31.2,
      humidity_pct: 41,
      rain_mm_per_hour: 0,
      heatwave: true,
      forecast_probability_pct: null,
    },
    ...overrides,
  };
}

beforeEach(() => {
  useSimStore.getState().resetStore();
  apiMocks.fetchSimStatus.mockResolvedValue(status());
  apiMocks.fetchSimScenarios.mockResolvedValue({
    count: 1,
    provenance: "SIMULATED",
    scenarios: [
      {
        id: "heatwave",
        name: "Heatwave",
        description: "Simulated heatwave scenario",
        provenance: "SIMULATED",
        duration_s: 172800,
        seed: 404,
        default_speed: 60,
        active_farms: ["farm_a", "farm_b"],
        active_nodes: ["farm_a", "farm_b", "reservoir"],
        faults: [],
      },
    ],
  });
  apiMocks.startSimulation.mockResolvedValue(status());
  apiMocks.pauseSimulation.mockResolvedValue(status({ state: "paused", paused: true }));
});

describe("simulation panel", () => {
  it("shows simulation status, run id, virtual clock, pumps and fault timeline", async () => {
    useSimStore.getState().setStatus(status());
    renderWithProviders(<SimulationPanel />);

    expect(screen.getByText("SIMULATION")).toBeInTheDocument();
    expect(screen.getByTestId("sim-run-id")).toHaveTextContent("sim-abc123");
    expect(screen.getByTestId("sim-clock")).toHaveTextContent("2026-01-01 01:00:00Z");
    expect(screen.getByTestId("sim-speed-value")).toHaveTextContent("10x");
    expect(screen.getByText(/Simulated ON/)).toBeInTheDocument();
    expect(screen.getByText(/STUCK_SENSOR/)).toBeInTheDocument();
    expect(screen.getByText(/simulated fault/)).toBeInTheDocument();
    expect(screen.getByText(/constant_cross_section/)).toBeInTheDocument();
    expect(screen.getByText(/Never sends a command|never sends a command|isolated simulator/)).toBeInTheDocument();
  });

  it("uses explicit simulation labels for every control", async () => {
    useSimStore.getState().setStatus(status({ state: "paused", paused: true }));
    renderWithProviders(<SimulationPanel />);

    for (const name of [
      "Start simulation",
      "Pause simulation",
      "Resume simulation",
      "Stop simulation",
      "Reset simulation",
    ]) {
      expect(screen.getByRole("button", { name })).toBeInTheDocument();
    }
    expect(
      screen.queryByRole("button", { name: /start pump|water now|relay/i }),
    ).not.toBeInTheDocument();
  });

  it("starts only the selected simulation scenario with seed and speed", async () => {
    useSimStore.getState().setStatus(status({ state: "idle", run_id: null }));
    apiMocks.fetchSimStatus.mockResolvedValue(status({ state: "idle", run_id: null }));
    renderWithProviders(<SimulationPanel />);

    await screen.findByDisplayValue("Heatwave");
    fireEvent.change(screen.getByLabelText("Seeds"), { target: { value: "77" } });
    fireEvent.click(screen.getByRole("button", { name: "Start simulation" }));

    expect(apiMocks.startSimulation).toHaveBeenCalledWith({
      scenario_id: "heatwave",
      seed: 77,
      speed: 60,
    });
  });

  it("disables controls in hardware mode", async () => {
    useSimStore.getState().setStatus(
      status({
        simulation_mode: false,
        available: false,
        state: "unavailable",
        error: "Hardware mode",
      }),
    );
    renderWithProviders(<SimulationPanel />);

    expect(screen.getByText(/hardware mode/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start simulation" })).not.toBeInTheDocument();
  });
});
