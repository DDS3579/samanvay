import { fireEvent, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { useAlertsStore } from "@/store/useAlertsStore";
import { useSafetyStore } from "@/store/useSafetyStore";
import {
  blockedSafetyEvaluation,
  safetyAlert,
  safetyEvaluation,
  safetyStatus,
} from "@/test/safety";
import { renderWithProviders } from "@/test/render";

import { SafetyPanel } from "./safety-panel";

afterEach(() => {
  useSafetyStore.getState().reset();
  useAlertsStore.getState().reset();
});

function load() {
  useSafetyStore.getState().applyStatus(safetyStatus());
  useSafetyStore.getState().applyEvaluations([
    blockedSafetyEvaluation(),
    safetyEvaluation(),
  ]);
  useAlertsStore.getState().applyAlerts([safetyAlert()]);
}

describe("safety panel", () => {
  it("shows availability, thresholds, counts, kill-switch state and provenance", () => {
    load();
    renderWithProviders(<SafetyPanel />);

    expect(screen.getByText("Safety engine")).toBeInTheDocument();
    expect(screen.getByText("Available")).toBeInTheDocument();
    expect(screen.getAllByText("Configuration valid").length).toBeGreaterThan(0);
    expect(screen.getByText("15%")).toBeInTheDocument();
    expect(screen.getByText("20 min")).toBeInTheDocument();
    expect(screen.getByText("2", { selector: "dd" })).toBeInTheDocument();
    expect(screen.getByText("85%")).toBeInTheDocument();
    expect(screen.getByText(/60 s \(Protocol runtime limit: 60 s\)/)).toBeInTheDocument();
    expect(screen.getByText("UNKNOWN — ON commands fail closed")).toBeInTheDocument();
    expect(screen.getByText(/kill-switch interface is read-only/)).toBeInTheDocument();
    expect(screen.getByText(/ALLOW means the software checks passed/)).toBeInTheDocument();
    expect(screen.getAllByText("Block").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Clamp").length).toBeGreaterThan(0);
    expect(screen.getByText("Safety: reservoir level")).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /override|kill switch|disable safety/i })).not.toBeInTheDocument();
  });

  it("expands a recent decision to show requested vs approved and rules S1-S8", () => {
    load();
    renderWithProviders(<SafetyPanel />);

    const clamp = screen.getAllByText("Clamp")[0].closest("button");
    expect(clamp).not.toBeNull();
    fireEvent.click(clamp as HTMLElement);
    expect(screen.getAllByText("Clamped").length).toBeGreaterThan(0);
    expect(screen.getByText("Rule results S1–S8")).toBeInTheDocument();
    for (const ruleId of ["S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8"]) {
      expect(screen.getAllByText(ruleId).length).toBeGreaterThan(0);
    }
    expect(screen.getByText("90 s")).toBeInTheDocument();
    expect(screen.getByText("60 s")).toBeInTheDocument();
    expect(screen.getByText(/RUNTIME_CLAMPED/)).toBeInTheDocument();
    expect(screen.getByText(/Dispatched to simulator/)).toBeInTheDocument();
    expect(screen.getAllByText(/SIMULATED/).length).toBeGreaterThan(0);
  });

  it("shows blocked plain-language reasons and internal codes only in the audit detail", () => {
    load();
    renderWithProviders(<SafetyPanel />);
    expect(screen.getByText("Reservoir level is below the safe minimum.")).toBeInTheDocument();
    const block = document.querySelector(
      '[data-evaluation-id="safe-block-001"] button',
    );
    expect(block).not.toBeNull();
    fireEvent.click(block as HTMLElement);
    expect(screen.getAllByText(/Blocked — not dispatched/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/RESERVOIR_BELOW_MINIMUM/).length).toBeGreaterThan(0);
  });

  it("shows an honest unavailable state when status cannot load", () => {
    useSafetyStore.getState().setError("backend unreachable");
    renderWithProviders(<SafetyPanel />);
    expect(screen.getByText("Safety status could not be loaded.")).toBeInTheDocument();
  });
});
