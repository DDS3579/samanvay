// Temporary diagnostics: print full axe violations for the pages that failed.
import { chromium } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

const BASE = "http://127.0.0.1:3030";
const TARGETS = [
  ["home", "/"],
  ["farms", "/farms"],
  ["control", "/control"],
];

const browser = await chromium.launch({ channel: "msedge" });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await context.newPage();

for (const [name, url] of TARGETS) {
  for (const theme of ["light", "dark"]) {
    await page.goto(`${BASE}${url}`);
    await page.waitForSelector("main");
    await page.evaluate((value) => {
      document.documentElement.classList.remove("light", "dark");
      document.documentElement.classList.add(value);
    }, theme);
    await page.waitForTimeout(200);

    const results = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
      .analyze();

    for (const violation of results.violations) {
      console.log(`\n=== ${name} ${theme} ${violation.id} (${violation.impact})`);
      for (const node of violation.nodes) {
        console.log("target:", node.target.join(" "));
        console.log("html:", node.html.slice(0, 200));
        console.log("summary:", node.failureSummary?.replace(/\n/g, " "));
      }
    }
  }
}

await browser.close();
