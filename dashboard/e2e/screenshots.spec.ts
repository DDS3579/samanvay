import { test, expect } from "@playwright/test";
import { mkdirSync } from "node:fs";
import path from "node:path";

import { WIDTHS, gotoStep, resize, setTheme, type Theme } from "./helpers";

const ROOT = path.resolve("qa/screenshots");

function shotPath(route: string, width: number, theme: Theme) {
  const dir = path.join(ROOT, route);
  mkdirSync(dir, { recursive: true });
  return path.join(dir, `${width}-${theme}.png`);
}

const OPERATOR_ROUTES = [
  { route: "home", url: "/" },
  { route: "farms", url: "/farms" },
  { route: "control", url: "/control" },
  { route: "preflight", url: "/preflight" },
] as const;

const BOTH_THEMES = new Set(["home", "control", "preflight"]);

for (const { route, url } of OPERATOR_ROUTES) {
  test(`screenshots: ${route}`, async ({ page }) => {
    const themes: Theme[] = BOTH_THEMES.has(route) ? ["light", "dark"] : ["light"];

    for (const width of WIDTHS) {
      await resize(page, width);
      await page.goto(url);
      await expect(page.locator("main")).toBeVisible();

      for (const theme of themes) {
        await setTheme(page, theme);
        await page.screenshot({
          path: shotPath(route, width, theme),
          fullPage: true,
          animations: "disabled",
        });
      }
    }
  });
}

const STEPS = ["attract", "status", "decision", "benchmark", "try"] as const;

for (const step of STEPS) {
  test(`screenshots: presentation-${step}`, async ({ page }) => {
    const themes: Theme[] = step === "attract" ? ["light", "dark"] : ["light"];

    for (const width of WIDTHS) {
      await resize(page, width);
      await gotoStep(page, step);

      for (const theme of themes) {
        await setTheme(page, theme);
        await page.screenshot({
          path: shotPath(`presentation-${step}`, width, theme),
          fullPage: true,
          animations: "disabled",
        });
      }
    }
  });
}
