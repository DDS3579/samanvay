import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { ThemeMenu } from "@/components/layout/theme-menu";
import { renderWithProviders } from "@/test/render";

describe("ThemeMenu", () => {
  it("applies the dark class and persists the choice", async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    renderWithProviders(<ThemeMenu />);

    await user.click(screen.getByRole("button", { name: /change theme/i }));
    await user.click(await screen.findByRole("menuitemradio", { name: /dark/i }));

    await waitFor(() => {
      expect(document.documentElement).toHaveClass("dark");
    });
    expect(window.localStorage.getItem("samanvay-theme")).toBe("dark");
  });

  it("switches back to light and persists that too", async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    renderWithProviders(<ThemeMenu />);

    await user.click(screen.getByRole("button", { name: /change theme/i }));
    await user.click(await screen.findByRole("menuitemradio", { name: /light/i }));

    await waitFor(() => {
      expect(document.documentElement).not.toHaveClass("dark");
    });
    expect(window.localStorage.getItem("samanvay-theme")).toBe("light");
  });

  it("offers system, light and dark only", async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    renderWithProviders(<ThemeMenu />);

    await user.click(screen.getByRole("button", { name: /change theme/i }));

    const items = await screen.findAllByRole("menuitemradio");
    expect(items).toHaveLength(3);
    expect(items.map((item) => item.textContent)).toEqual(["Light", "Dark", "System"]);
  });
});
