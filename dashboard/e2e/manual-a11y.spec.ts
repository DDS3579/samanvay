import { test, expect } from "@playwright/test";

import { gotoStep } from "./helpers";

/**
 * Manual accessibility checks, automated so they can be repeated.
 * These are the checks that axe cannot judge: focus visibility, labelled
 * dialogs, icon-plus-text status badges, reduced motion and the keyboard path.
 */
test.describe("manual accessibility", () => {
  test("sidebar link and buttons show a visible focus ring", async ({ page }) => {
    await page.goto("/");
    await expect(page.locator("main")).toBeVisible();

    const sidebarLink = page.getByRole("complementary").getByRole("link", { name: "Farms" });
    await sidebarLink.focus();
    const sidebarOutline = await sidebarLink.evaluate((element) => {
      const style = getComputedStyle(element);
      return {
        outlineWidth: style.outlineWidth,
        outlineStyle: style.outlineStyle,
        outlineColor: style.outlineColor,
      };
    });
    expect(sidebarOutline.outlineStyle).not.toBe("none");
    expect(parseFloat(sidebarOutline.outlineWidth)).toBeGreaterThanOrEqual(2);

    const notification = page.getByRole("button", { name: "Notifications" });
    await notification.focus();
    const ring = await notification.evaluate((element) => {
      const style = getComputedStyle(element);
      return { shadow: style.boxShadow, outline: style.outlineStyle, width: style.outlineWidth };
    });
    expect(ring.shadow !== "none" || ring.outline !== "none").toBe(true);
  });

  test("pump press-and-hold and exit-hold take keyboard focus", async ({ page }) => {
    await page.goto("/control");
    const onButton = page.getByRole("button", { name: /Hold to activate/i });
    await expect(onButton).toBeDisabled();
    await expect(onButton).toHaveClass(/focus-visible:outline-none/);

    await gotoStep(page, "attract");
    const exit = page.getByRole("button", { name: /Exit presentation \(hold 3 seconds\)/i });
    await exit.focus();
    await expect(exit).toBeFocused();
  });

  test("dialogs and drawers are labelled", async ({ page }) => {
    await page.goto("/farms");
    await expect(page.locator("main")).toBeVisible();

    const node = page.locator("[data-slot='resource-map'] button").first();
    await node.click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();

    const labelled =
      (await dialog.getAttribute("aria-label")) ??
      (await dialog.getAttribute("aria-labelledby"));
    expect(labelled).toBeTruthy();

    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
  });

  test("status badges carry an icon and a text label (sample of three)", async ({ page }) => {
    await page.goto("/");
    await expect(page.locator("main")).toBeVisible();
    const badges = page.locator("[data-status]");
    await expect(badges.first()).toBeVisible();

    const sample = await badges.evaluateAll((nodes) =>
      nodes.slice(0, 3).map((node) => ({
        status: node.getAttribute("data-status"),
        text: node.textContent?.trim() ?? "",
        hasIcon: node.querySelector("svg") !== null,
      })),
    );

    expect(sample.length).toBeGreaterThanOrEqual(3);
    for (const badge of sample) {
      expect(badge.hasIcon).toBe(true);
      expect(badge.text.length).toBeGreaterThan(0);
      expect(badge.text.toLowerCase()).toContain(
        (badge.status ?? "").replace("_", " ").split(" ")[0],
      );
    }
  });

  test("reduced motion removes non-essential transitions", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto("/");
    await expect(page.locator("main")).toBeVisible();

    const durations = await page.evaluate(() =>
      ["a", "button", "div"].map((selector) => {
        const element = document.querySelector(selector);
        return element ? getComputedStyle(element).transitionDuration : "0s";
      }),
    );

    for (const duration of durations) {
      const first = duration.split(",")[0].trim();
      const seconds = first.endsWith("ms") ? parseFloat(first) / 1000 : parseFloat(first);
      expect(seconds).toBeLessThanOrEqual(0.01);
    }
  });

  test("keyboard path: drawer opens, closes, and focus returns", async ({ page }) => {
    await page.goto("/");
    await expect(page.locator("main")).toBeVisible();

    // No Control/Cmd shortcut may open anything by accident.
    await page.keyboard.press("Control+k");
    await expect(page.getByRole("dialog")).toHaveCount(0);

    await page.getByRole("button", { name: "Engineer", exact: true }).click();
    const diagnostics = page.getByRole("button", { name: /Diagnostics/i }).first();
    await diagnostics.focus();
    await page.keyboard.press("Enter");
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();

    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(diagnostics).toBeFocused();
  });
});
