import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import { AutonomyPanel } from "@/components/control/autonomy-indicators";
import { useWorldStore } from "@/store/useWorldStore";
import { NOW, worldSnapshot } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";

describe("autonomy indicators", () => {
  beforeEach(() => {
    useWorldStore.getState().reset();
  });

  it("shows Unknown, never AUTO, when the backend has not confirmed a mode", () => {
    renderWithProviders(<AutonomyPanel />);

    const indicator = document.querySelector("[data-mode]");
    expect(indicator).toHaveAttribute("data-mode", "unknown");
    expect(indicator?.textContent).toMatch(/unknown/i);
    expect(screen.queryByText(/^auto$/i)).toBeNull();
  });

  it("shows the mode the backend actually reports", () => {
    useWorldStore.getState().applySnapshot(worldSnapshot({ timestamp: NOW, mode: "observe" }));
    renderWithProviders(<AutonomyPanel />);

    expect(document.querySelector("[data-mode]")).toHaveAttribute("data-mode", "observe");
    expect(screen.getByText("Observe")).toBeInTheDocument();
  });

  it("keeps recommendation authority Unknown because no field exists", () => {
    renderWithProviders(<AutonomyPanel />);

    const authority = document.querySelector("[data-authority]");
    expect(authority).toHaveAttribute("data-authority", "unknown");
    expect(authority?.textContent).toMatch(/unknown/i);
  });
});
