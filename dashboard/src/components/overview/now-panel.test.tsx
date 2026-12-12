import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import { NowPanel } from "@/components/overview/now-panel";
import { useWorldStore } from "@/store/useWorldStore";
import { worldSnapshot } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";

describe("NowPanel", () => {
  beforeEach(() => {
    useWorldStore.getState().reset();
    useWorldStore.getState().applySnapshot(worldSnapshot());
  });

  it("renders the honest waiting state while decisions are not implemented", () => {
    renderWithProviders(<NowPanel />);

    expect(screen.getAllByText("No decision available yet").length).toBeGreaterThan(0);
    expect(screen.getByText(/decision processing is not yet implemented/i)).toBeInTheDocument();
  });

  it("never invents an action, a reason or a consumer", () => {
    const { container } = renderWithProviders(<NowPanel />);

    expect(screen.queryByText(/allocat/i)).toBeNull();
    expect(screen.queryByText(/command sent/i)).toBeNull();
    expect(screen.queryByText(/farm_a|farm_b/i)).toBeNull();
    expect(container.textContent).not.toMatch(/water(ed|ing) farm/i);
  });

  it("is the first panel on the overview page", async () => {
    const { default: Page } = await import("@/app/page");
    const { container } = renderWithProviders(<Page />);

    const now = container.querySelector('[data-slot="now-panel"]');
    expect(now).not.toBeNull();
    const slotOrder = [...container.querySelectorAll("[data-slot]")].map((element) =>
      element.getAttribute("data-slot"),
    );
    expect(slotOrder[0]).toBe("now-panel");
  });
});
