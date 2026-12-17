import { screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ForecastProvenanceBadge, ForecastProvenancePanel } from "./forecast-provenance-badge";
import * as api from "@/lib/api";
import type { ForecastProvenance } from "@/lib/types";
import { renderWithProviders } from "@/test/render";

function provenance(overrides: Partial<ForecastProvenance> = {}): ForecastProvenance {
  return {
    schema_version: "1.0.0",
    forecaster_implemented: false,
    training_status: "not_trained",
    badge: "not_trained",
    label: "No forecaster trained",
    requires_simulated_badge: false,
    trained_on_simulated: false,
    includes_simulated: false,
    training_sources: [],
    synthetic_dataset_count: 10,
    synthetic_record_count: 57600,
    synthetic_datasets: [],
    unregistered_real_files: [],
    manifest_file: "sim/data/training_manifest.json",
    manifest_present: false,
    integration_point: "S-17 writes training_manifest.json",
    source: "training_manifest",
    model_name: null,
    trained_at: null,
    ...overrides,
  };
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("ForecastProvenanceBadge", () => {
  it("shows the trained on simulated data badge when required", () => {
    renderWithProviders(
      <ForecastProvenanceBadge
        provenance={provenance({
          badge: "trained_on_simulated",
          training_status: "trained_on_simulated",
          forecaster_implemented: true,
          trained_on_simulated: true,
          requires_simulated_badge: true,
        })}
      />,
    );
    const badge = screen.getByText("Trained on simulated data");
    expect(badge.closest("[data-forecast-provenance]")).toHaveAttribute(
      "data-forecast-provenance",
      "trained_on_simulated",
    );
    expect(badge.closest("[data-requires-simulated-badge]")).toHaveAttribute(
      "data-requires-simulated-badge",
      "true",
    );
  });

  it("shows the mixed label for real and synthetic training", () => {
    renderWithProviders(
      <ForecastProvenanceBadge
        provenance={provenance({
          badge: "includes_simulated",
          includes_simulated: true,
          requires_simulated_badge: true,
        })}
      />,
    );
    expect(screen.getByText("Includes simulated training data")).toBeInTheDocument();
  });
});

describe("ForecastProvenancePanel", () => {
  it("does not claim a forecaster is trained when none exists", async () => {
    vi.spyOn(api, "fetchForecastProvenance").mockResolvedValue(provenance());
    renderWithProviders(<ForecastProvenancePanel />);
    await waitFor(() => {
      expect(screen.getByTestId("forecaster-not-implemented")).toBeInTheDocument();
    });
    expect(screen.getByText("No forecaster trained")).toBeInTheDocument();
    expect(
      screen.getByText(/10 synthetic datasets, 57600 records available/),
    ).toBeInTheDocument();
  });

  it("shows the simulated-data badge even when a real file is on disk", async () => {
    vi.spyOn(api, "fetchForecastProvenance").mockResolvedValue(
      provenance({
        forecaster_implemented: true,
        badge: "trained_on_simulated",
        training_status: "trained_on_simulated",
        trained_on_simulated: true,
        requires_simulated_badge: true,
        unregistered_real_files: ["real_drying.csv"],
      }),
    );
    renderWithProviders(<ForecastProvenancePanel />);
    await waitFor(() => {
      expect(screen.getByText("Trained on simulated data")).toBeInTheDocument();
    });
    expect(screen.getByText(/do not change this badge/i)).toBeInTheDocument();
  });

  it("shows an honest error when provenance cannot be loaded", async () => {
    vi.spyOn(api, "fetchForecastProvenance").mockRejectedValue(new Error("down"));
    renderWithProviders(<ForecastProvenancePanel />);
    await waitFor(() => {
      expect(screen.getByRole("alert")).toBeInTheDocument();
    });
  });
});
