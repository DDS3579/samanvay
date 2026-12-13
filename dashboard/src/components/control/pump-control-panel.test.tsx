import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import { PumpControlPanel } from "@/components/control/pump-control-panel";
import { useWorldStore } from "@/store/useWorldStore";
import { NOW, worldSnapshot } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";

describe("PumpControlPanel", () => {
  beforeEach(() => {
    useWorldStore.getState().reset();
    useWorldStore.getState().applySnapshot(worldSnapshot({ timestamp: NOW }));
  });

  it("shows reserved slots as disabled with the expansion reason", () => {
    renderWithProviders(<PumpControlPanel />);

    const reserved = document.querySelectorAll("[data-reserved='true']");
    expect(reserved).toHaveLength(2);
    reserved.forEach((node) => {
      expect(node).toHaveAttribute("aria-disabled", "true");
      expect(node.textContent).toMatch(/Expansion Ready — not deployed/);
    });
  });

  it("disables ON and OFF with 'Endpoint not available' when the endpoint is missing", () => {
    renderWithProviders(<PumpControlPanel />);

    const onButton = screen.getByRole("button", { name: /hold to activate/i });
    const offButton = screen.getByRole("button", { name: /^turn off$/i });

    expect(onButton).toBeDisabled();
    expect(offButton).toBeDisabled();
    expect(screen.getAllByText("Endpoint not available").length).toBeGreaterThan(0);
  });

  it("has no pre-selected farm and asks for an explicit choice", () => {
    renderWithProviders(<PumpControlPanel />);

    const radios = screen.getAllByRole("radio");
    expect(radios).toHaveLength(2);
    radios.forEach((radio) => expect(radio).not.toBeChecked());
    expect(screen.getByText(/select a farm to see its safety preconditions/i)).toBeInTheDocument();
  });

  it("shows real safety preconditions after an explicit selection", async () => {
    const user = userEvent.setup();
    renderWithProviders(<PumpControlPanel />);

    await user.click(screen.getByRole("radio", { name: /farm a/i }));

    expect(screen.getByRole("radio", { name: /farm a/i })).toBeChecked();
    expect(screen.getByText("Safety preconditions")).toBeInTheDocument();

    const panel = screen.getByText("Safety preconditions").parentElement as HTMLElement;
    expect(within(panel).getByText(/node is online/i)).toBeInTheDocument();
    expect(within(panel).getByText(/observe mode does not allow commands/i)).toBeInTheDocument();
    expect(within(panel).getByText(/software kill switch is connected/i)).toBeInTheDocument();
  });

  it("rejects an out-of-range duration", async () => {
    const user = userEvent.setup();
    renderWithProviders(<PumpControlPanel />);

    const input = screen.getByLabelText(/duration \(seconds\)/i);
    await user.clear(input);
    await user.type(input, "9999");

    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByText(/enter a whole number from 5 to 300/i)).toBeInTheDocument();
  });

  it("shows the command state machine with no fabricated success", () => {
    renderWithProviders(<PumpControlPanel />);

    expect(screen.getByText(/command state/i)).toBeInTheDocument();
    expect(screen.getAllByText("Not requested").length).toBeGreaterThan(0);
    expect(screen.getByText(/no command has been confirmed/i)).toBeInTheDocument();
  });
});
