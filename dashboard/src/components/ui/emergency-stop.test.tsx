import { act, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { EmergencyStop } from "@/components/ui/emergency-stop";
import { useUiStore } from "@/store/useUiStore";
import { renderWithProviders, resetUiStore } from "@/test/render";

describe("EmergencyStop", () => {
  it("is disabled in Operator view and says it is not connected yet", () => {
    resetUiStore();
    renderWithProviders(<EmergencyStop />);

    const button = screen.getByRole("button", { name: /not connected yet/i });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByText(/physical kill switch/i, { exact: false })).toBeInTheDocument();
  });

  it("is not rendered in Presentation view", () => {
    resetUiStore();
    renderWithProviders(<EmergencyStop />);
    expect(screen.queryByRole("button", { name: /not connected yet/i })).not.toBeNull();

    act(() => {
      useUiStore.setState({ view: "presentation" });
    });

    expect(screen.queryByRole("button", { name: /not connected yet/i })).toBeNull();
  });

  it("explains the reason through the described-by element", () => {
    resetUiStore();
    renderWithProviders(<EmergencyStop />);

    const button = screen.getByRole("button", { name: /not connected yet/i });
    const describedBy = button.getAttribute("aria-describedby");
    expect(describedBy).toBeTruthy();
    const reason = document.getElementById(describedBy as string);
    expect(reason?.textContent).toMatch(/physical kill switch/i);
  });
});
