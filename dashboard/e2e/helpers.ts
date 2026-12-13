import type { Page } from "@playwright/test";

export type Theme = "light" | "dark";
export type Width = 1440 | 1366 | 768 | 390;

export const WIDTHS: Width[] = [1440, 1366, 768, 390];

/** Heights chosen to look like real laptop and phone viewports. */
const HEIGHTS: Record<Width, number> = {
  1440: 900,
  1366: 768,
  768: 1024,
  390: 844,
};

export async function resize(page: Page, width: Width) {
  await page.setViewportSize({ width, height: HEIGHTS[width] });
}

/**
 * Set the theme deterministically. The app uses next-themes with a class on
 * <html>; setting the class avoids any dependency on stored preferences.
 */
export async function setTheme(page: Page, theme: Theme) {
  await page.evaluate((value) => {
    const root = document.documentElement;
    root.classList.remove("light", "dark");
    root.classList.add(value);
    root.style.colorScheme = value;
  }, theme);
  await page.waitForTimeout(150);
}

export async function openPresentation(page: Page) {
  await page.goto("/?view=presentation");
  await page.getByRole("button", { name: "Begin Demonstration" }).waitFor();
}

export async function gotoStep(page: Page, step: string) {
  await openPresentation(page);
  if (step === "attract") {
    return;
  }
  await page.getByRole("button", { name: "Begin Demonstration" }).click();
  const order = ["status", "decision", "benchmark", "try"];
  const target = order.indexOf(step);
  for (let index = 0; index < target; index += 1) {
    await page.getByRole("button", { name: "Next", exact: true }).click();
  }
  await page.locator(`[data-step="${step}"]`).waitFor();
}
