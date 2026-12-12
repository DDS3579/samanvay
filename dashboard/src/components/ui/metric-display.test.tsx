import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { MetricDisplay } from "@/components/ui/metric-display";
import { renderWithProviders } from "@/test/render";

describe("MetricDisplay", () => {
  it("uses tabular figures for the value", () => {
    const { container } = renderWithProviders(
      <MetricDisplay
        label="Soil moisture (raw)"
        value={2322}
        unit="adc"
        timestampSec={Math.floor(Date.now() / 1000) - 5}
      />,
    );

    const value = screen.getByText("2322.0");
    expect(value.className).toContain("tabular-nums");
    expect(container.textContent).toContain("adc");
  });

  it("never renders a missing reading as zero", () => {
    renderWithProviders(<MetricDisplay label="Reservoir distance" value={null} unit="cm" />);

    expect(screen.getByText("No value")).toBeInTheDocument();
    expect(screen.queryByText("0.0")).toBeNull();
  });

  it("shows a stale freshness label for an old timestamp", () => {
    const { container } = renderWithProviders(
      <MetricDisplay
        label="Air temperature"
        value={27.3}
        unit="C"
        timestampSec={Math.floor(Date.now() / 1000) - 3600}
      />,
    );

    expect(container.querySelector('[data-stale="true"]')).not.toBeNull();
    expect(screen.getByText(/stale — last reading/i)).toBeInTheDocument();
  });

  it("marks the value with a provenance label", () => {
    const { container } = renderWithProviders(
      <MetricDisplay label="Soil temperature" value={24.1} unit="C" provenance="estimated" />,
    );

    expect(container.querySelector('[data-provenance="estimated"]')).not.toBeNull();
    expect(screen.getByText("Estimated")).toBeInTheDocument();
  });
});
