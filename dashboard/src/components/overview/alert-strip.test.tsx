import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import { AlertStrip } from "@/components/overview/alert-strip";
import { useWorldStore } from "@/store/useWorldStore";
import { worldSnapshot } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";

function withAlerts(available: boolean) {
  const snapshot = worldSnapshot({
    intelligence: {
      decision: { available: false, reason: "not_implemented" },
      forecast: { available: false, reason: "not_implemented" },
      urgency: { available: false, reason: "not_implemented" },
      alerts: { available, reason: available ? null : "not_implemented" },
    },
  });
  useWorldStore.getState().reset();
  useWorldStore.getState().applySnapshot(snapshot);
}

describe("AlertStrip", () => {
  beforeEach(() => {
    useWorldStore.getState().reset();
  });

  it("shows the unavailable state when the alert source is missing", () => {
    withAlerts(false);
    renderWithProviders(<AlertStrip />);

    expect(screen.getByText("Alerts are not yet available")).toBeInTheDocument();
    expect(screen.queryByText("No active alerts")).toBeNull();
  });

  it("does not claim an all-clear from source availability alone", () => {
    withAlerts(true);
    renderWithProviders(<AlertStrip />);

    expect(screen.getByText("Alerts are not yet available")).toBeInTheDocument();
    expect(screen.queryByText("No active alerts")).toBeNull();
  });

  it("never offers an acknowledge button", () => {
    withAlerts(true);
    renderWithProviders(<AlertStrip />);

    expect(screen.queryByRole("button", { name: /acknowledge/i })).toBeNull();
  });

  it("does not claim an all-clear when no snapshot has arrived", () => {
    renderWithProviders(<AlertStrip />);

    expect(screen.getByText("Alerts are not yet available")).toBeInTheDocument();
  });
});
