import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ConsumerCard } from "@/components/overview/consumer-cards";
import { buildEntities } from "@/lib/entities";
import { packFor } from "@/lib/pack";
import { farm, measurement, NOW, worldSnapshot } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";

const pack = packFor("irrigation");

function entityFor(nodeId: string, snapshot = worldSnapshot()) {
  const entities = buildEntities(snapshot, { now: NOW });
  const entity = entities.find((candidate) => candidate.id === nodeId);
  if (!entity) {
    throw new Error(`missing entity ${nodeId}`);
  }
  return entity;
}

describe("ConsumerCard", () => {
  it("renders a reserved slot neutrally with no readings and no offline badge", () => {
    const { container } = renderWithProviders(
      <ConsumerCard entity={entityFor("farm_d")} pack={pack} />,
    );

    expect(screen.getByText("Farm D")).toBeInTheDocument();
    expect(screen.getByText("Expansion Ready")).toBeInTheDocument();
    expect(screen.queryByText("Offline")).toBeNull();
    expect(screen.queryByText("No value")).toBeNull();
    expect(container.querySelector('[data-reserved="true"]')).not.toBeNull();
  });

  it("shows the latest measurement with provenance and freshness", () => {
    const { container } = renderWithProviders(
      <ConsumerCard entity={entityFor("farm_a")} pack={pack} />,
    );

    expect(screen.getByText("Farm A")).toBeInTheDocument();
    expect(screen.getAllByText("24.1").length).toBeGreaterThan(0);
    expect(screen.getByText("Soil temperature")).toBeInTheDocument();
    // The fixture timestamp is fixed, so the label reflects its real age.
    expect(container.querySelector("[data-stale]")).not.toBeNull();
    expect(container.querySelector("[data-provenance]")).not.toBeNull();
  });

  it("renders the raw ADC as an uncalibrated value, never as a moisture percentage", () => {
    const { container } = renderWithProviders(
      <ConsumerCard entity={entityFor("farm_a")} pack={pack} />,
    );

    expect(screen.getByText("Soil sensor (raw ADC)")).toBeInTheDocument();
    expect(screen.getByText("2310")).toBeInTheDocument();
    expect(screen.getByText(/not a moisture percentage/i)).toBeInTheDocument();
    expect(container.textContent).not.toMatch(/%\s*moisture/i);
    expect(container.textContent).not.toContain("0 L");
  });

  it("renders a missing reading as an unknown state, never as zero", () => {
    const snapshot = worldSnapshot({
      farms: [
        farm({
          node_id: "farm_a",
          metrics: [measurement({ metric: "soil_temp_c", value: null, quality: "missing" })],
        }),
      ],
      reservoir: null,
    });

    const { container } = renderWithProviders(
      <ConsumerCard entity={entityFor("farm_a", snapshot)} pack={pack} />,
    );

    expect(screen.getByText("No valid reading yet.")).toBeInTheDocument();
    expect(screen.getByText("No value")).toBeInTheDocument();
    expect(container.textContent).not.toContain("0.0");
  });

  it("shows the stale badge for a reading older than 60 seconds", () => {
    const snapshot = worldSnapshot({
      farms: [
        farm({
          node_id: "farm_a",
          metrics: [measurement({ metric: "soil_temp_c", value: 22, received_at: NOW - 600 })],
        }),
      ],
      reservoir: null,
    });

    renderWithProviders(<ConsumerCard entity={entityFor("farm_a", snapshot)} pack={pack} />);

    expect(screen.getAllByText("Stale").length).toBeGreaterThan(0);
  });
});
