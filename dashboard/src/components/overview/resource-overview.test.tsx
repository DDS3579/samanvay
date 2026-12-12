import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import { ResourceOverview } from "@/components/overview/resource-overview";
import { useWorldStore } from "@/store/useWorldStore";
import { reservoir, worldSnapshot } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";

describe("ResourceOverview", () => {
  beforeEach(() => {
    useWorldStore.getState().reset();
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
