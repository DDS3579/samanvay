import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import { AlertStrip } from "@/components/overview/alert-strip";
import { alertRecord } from "@/test/alerts";
import { renderWithProviders } from "@/test/render";
import { useAlertsStore } from "@/store/useAlertsStore";

function setAlerts(alerts = [alertRecord()], phase: "ready" | "loading" | "error" = "ready") {
  useAlertsStore.setState({ alerts, phase, error: phase === "error" ? "Network down" : null });
}

describe("AlertStrip", () => {
  beforeEach(() => {
    useAlertsStore.getState().reset();
  });

  it("does not claim an all-clear while alerts load", () => {
    setAlerts([], "loading");
    renderWithProviders(<AlertStrip />);

    expect(screen.getByText("Loading alerts")).toBeInTheDocument();
    expect(screen.queryByText("No active alerts")).toBeNull();
  });

  it("shows a failed load as a failure, not an all-clear", () => {
    setAlerts([], "error");
    renderWithProviders(<AlertStrip />);

    expect(screen.getByText("Alerts could not be loaded")).toBeInTheDocument();
    expect(screen.getByText("Network down")).toBeInTheDocument();
    expect(screen.queryByText("No active alerts")).toBeNull();
  });

  it("states an all-clear only when the backend confirms it", () => {
    setAlerts([]);
    renderWithProviders(<AlertStrip />);

    expect(screen.getByText("No active alerts")).toBeInTheDocument();
  });

  it("shows the highest-severity open alert with node and action", () => {
    setAlerts([
      alertRecord({ id: "warn", severity: "warning", title: "STALE DATA on farm_b" }),
      alertRecord({
        id: "crit",
        severity: "critical",
        type: "low_reservoir",
        title: "LOW RESERVOIR",
        node_id: "reservoir",
        suggested_action: "Inspect the reservoir level and water supply.",
      }),
    ]);
    renderWithProviders(<AlertStrip />);

    expect(screen.getByText("2 open")).toBeInTheDocument();
    expect(screen.getByText("LOW RESERVOIR")).toBeInTheDocument();
    expect(screen.getByText("reservoir")).toBeInTheDocument();
    expect(
      screen.getByText(/Inspect the reservoir level and water supply/),
    ).toBeInTheDocument();
    expect(screen.queryByText("STALE DATA on farm_b")).toBeNull();
    expect(screen.queryByRole("button", { name: /^acknowledge$/i })).toBeNull();
  });

  it("opens the full list and then the detail view", async () => {
    setAlerts();
    const user = userEvent.setup();
    renderWithProviders(<AlertStrip />);

    await user.click(screen.getByRole("button", { name: "View all alerts" }));
    expect(await screen.findByText("No telemetry for 90 s.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /STALE DATA on farm_a/ }));
    expect(await screen.findByText("Alert detail")).toBeInTheDocument();
    expect(screen.getAllByText(/Suggested next step/).length).toBeGreaterThan(0);
  });
});
