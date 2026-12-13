import AxeBuilder from "@axe-core/playwright";
import { test, expect } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";

import { gotoStep, setTheme, type Theme } from "./helpers";

interface AxeSummary {
  page: string;
  theme: Theme;
  violations: {
    id: string;
    impact: string | null;
    help: string;
    nodes: string[];
  }[];
}

const summaries: AxeSummary[] = [];

const TARGETS = [
  { name: "home", url: "/" },
  { name: "farms", url: "/farms" },
  { name: "control", url: "/control" },
  { name: "preflight", url: "/preflight" },
] as const;

function writeSummary() {
  mkdirSync("qa", { recursive: true });
  writeFileSync("qa/axe-results.json", JSON.stringify(summaries, null, 2));
}

for (const target of TARGETS) {
  test(`axe: ${target.name}`, async ({ page }) => {
    for (const theme of ["light", "dark"] as Theme[]) {
      await page.goto(target.url);
      await expect(page.locator("main")).toBeVisible();
      await setTheme(page, theme);

      const results = await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
        .analyze();

      summaries.push({
        page: target.name,
        theme,
        violations: results.violations.map((violation) => ({
          id: violation.id,
          impact: violation.impact ?? null,
          help: violation.help,
          nodes: violation.nodes.map((node) => node.target.join(" ")),
        })),
      });

      writeSummary();

      const blocking = results.violations.filter(
        (violation) => violation.impact === "critical" || violation.impact === "serious",
      );
      expect(blocking.map((violation) => violation.id), `${target.name} ${theme}`).toEqual([]);
    }
  });
}

for (const step of ["attract", "decision"] as const) {
  test(`axe: presentation ${step}`, async ({ page }) => {
    for (const theme of ["light", "dark"] as Theme[]) {
      await gotoStep(page, step);
      await setTheme(page, theme);

      const results = await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
        .analyze();

      summaries.push({
        page: `presentation-${step}`,
        theme,
        violations: results.violations.map((violation) => ({
          id: violation.id,
          impact: violation.impact ?? null,
          help: violation.help,
          nodes: violation.nodes.map((node) => node.target.join(" ")),
        })),
      });

      writeSummary();

      const blocking = results.violations.filter(
        (violation) => violation.impact === "critical" || violation.impact === "serious",
      );
      expect(
        blocking.map((violation) => violation.id),
        `presentation ${step} ${theme}`,
      ).toEqual([]);
    }
  });
}
