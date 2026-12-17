import { fireEvent, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { useControlStore } from "@/store/useControlStore";
import { activeKillSwitch, controlStatus } from "@/test/control";
import { renderWithProviders } from "@/test/render";

import { ControlPanel } from "./control-panel";

afterEach(() => {
  useControlStore.getState().reset();
});

describe("ControlPanel", () => {
  it("shows the active mode, drought state and manual controls", () => {
    useControlStore.getState().applyStatus(controlStatus());
    renderWithProviders(<ControlPanel />);

    expect(screen.getByText(/Current mode: MANUAL/)).toBeInTheDocument();
    expect(screen.getByText("Drought mode")).toBeInTheDocument();
    expect(screen.getByText("INACTIVE")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Submit manual request" })).toBeEnabled();
    expect(screen.getByText(/Request: farm_a for 20 s/)).toBeInTheDocument();
  });

  it("shows drought critical-only policy and incomplete reserve warning", () => {
    const base = controlStatus();
    useControlStore.getState().applyStatus(
      controlStatus({
        drought: {
          ...base.drought,
          active: true,
          activation_reason: "Calibrated reservoir level 20.00% is below 30.00%.",
          evidence: { reservoir: { value: 20 } },
          reserve_escalation_status: "CONFIGURATION_INCOMPLETE",
          configuration_complete: false,
          effective_reserve_floor_l: null,
        },
      }),
    );
    renderWithProviders(<ControlPanel />);
    expect(screen.getByText(/Critical-only policy is active/)).toBeInTheDocument();
    expect(screen.getByText(/Drought reserve configuration is incomplete/)).toBeInTheDocument();
    expect(screen.getByText(/Reservoir evidence: 20%/)).toBeInTheDocument();
  });

  it("shows kill-switch confirmation, per-pump truth and blocks manual ON controls", () => {
    useControlStore.getState().applyStatus(activeKillSwitch());
    renderWithProviders(<ControlPanel />);

    expect(screen.getByText(/Kill switch active/)).toBeInTheDocument();
    expect(screen.getByText("Confirmed stopped")).toBeInTheDocument();
    expect(screen.getByText("Unconfirmed")).toBeInTheDocument();
    expect(screen.getByText(/One or more pump stops are unconfirmed/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Submit manual request" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Release kill switch" })).toBeInTheDocument();
  });

  it("requires confirmation before activating the kill switch", () => {
    useControlStore.getState().applyStatus(controlStatus());
    renderWithProviders(<ControlPanel />);
    fireEvent.click(screen.getByRole("button", { name: "Activate emergency stop" }));
    expect(screen.getByRole("button", { name: "Confirm emergency stop" })).toBeInTheDocument();
    expect(screen.getByText(/sends OFF requests to every known simulated pump/)).toBeInTheDocument();
  });

  it("shows an honest error state when control state cannot load", () => {
    useControlStore.getState().setError("backend unreachable");
    renderWithProviders(<ControlPanel />);
    expect(screen.getByText("Control state could not be loaded.")).toBeInTheDocument();
  });
});
