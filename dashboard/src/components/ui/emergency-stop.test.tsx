import { act, fireEvent, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { EmergencyStop } from "@/components/ui/emergency-stop";
import { useControlStore } from "@/store/useControlStore";
import { useUiStore } from "@/store/useUiStore";
import { controlStatus } from "@/test/control";
import { renderWithProviders, resetUiStore } from "@/test/render";

afterEach(() => {
  useControlStore.getState().reset();
  resetUiStore();
});

describe("EmergencyStop", () => {
  it("requires a confirmation step before activating the software kill switch", () => {
    renderWithProviders(<EmergencyStop />);
    const button = screen.getByRole("button", { name: "Emergency stop" });
    fireEvent.click(button);
    expect(screen.getByRole("button", { name: "Confirm stop" })).toBeInTheDocument();
  });

  it("shows the active state and disables activation when the kill switch is latched", () => {
    useControlStore.getState().applyStatus(controlStatus({ kill_switch: { ...controlStatus().kill_switch, state: "on", active: true } }));
    renderWithProviders(<EmergencyStop />);
    const button = screen.getByRole("button", { name: "Kill switch active" });
    expect(button).toBeDisabled();
  });

  it("is not rendered in Presentation view", () => {
    renderWithProviders(<EmergencyStop />);
    expect(screen.queryByRole("button", { name: "Emergency stop" })).not.toBeNull();
    act(() => {
      useUiStore.setState({ view: "presentation" });
    });
    expect(screen.queryByRole("button", { name: "Emergency stop" })).toBeNull();
  });
});
