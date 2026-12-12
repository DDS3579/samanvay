import { screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { ProvenanceMarker } from "@/components/ui/provenance-marker";
import { HARDWARE_ENV_KEY } from "@/lib/provenance";
import { renderWithProviders } from "@/test/render";

afterEach(() => {
  delete process.env[HARDWARE_ENV_KEY];
});

describe("ProvenanceMarker", () => {
  it('shows "Simulated — per configuration" when the config identifies the simulator', () => {
    process.env[HARDWARE_ENV_KEY] = "sim";

    const { container } = renderWithProviders(<ProvenanceMarker />);

    expect(screen.getByText("Simulated — per configuration")).toBeInTheDocument();
    expect(container.querySelector('[data-provenance="simulated"]')).not.toBeNull();
  });

  it('shows "Unknown" when the config does not identify a source', () => {
    delete process.env[HARDWARE_ENV_KEY];

    const { container } = renderWithProviders(<ProvenanceMarker />);

    expect(screen.getByText("Unknown")).toBeInTheDocument();
    expect(container.querySelector('[data-provenance="unknown"]')).not.toBeNull();
  });

  it("shows Unknown for a mixed deployment, because one value cannot be attributed", () => {
    process.env[HARDWARE_ENV_KEY] = "mixed";

    const { container } = renderWithProviders(<ProvenanceMarker />);

    expect(container.querySelector('[data-provenance="unknown"]')).not.toBeNull();
  });

  it("renders an explicit provenance when one is passed", () => {
    const { container } = renderWithProviders(<ProvenanceMarker provenance="raw" />);

    expect(container.querySelector('[data-provenance="raw"]')).not.toBeNull();
    expect(screen.getByText("Raw — uncalibrated")).toBeInTheDocument();
  });
});
