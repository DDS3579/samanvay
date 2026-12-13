import { test, expect } from "@playwright/test";

import { gotoStep } from "./helpers";

const BACKEND = process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://127.0.0.1:8000";

/**
 * Data-integrity checks, run against the live backend on :8000.
 * Every assertion follows the S-07 rules: no invented value, no zero fill,
 * no calibration claim and no fabricated decision or benchmark.
 */
test.describe("data integrity", () => {
  test("1-3: raw values are not shown as calibrated, and missing values are not zero", async ({
    page,
  }) => {
    await page.goto("/");
    await expect(page.locator("main")).toBeVisible();

    const main = page.locator("main");
    await expect(main.getByText(/not a fill level/i)).toBeVisible();
    await expect(main.getByText(/no calibrated level is available/i)).toBeVisible();
    await expect(main.getByText(/not a moisture percentage/i).first()).toBeVisible();

    const text = await main.innerText();
    expect(text).not.toMatch(/\d+(\.\d+)?\s*%\s*(full|fill)/i);
    expect(text).not.toMatch(/\b0\s*(cm|L)\b/);
    expect(text).not.toMatch(/\d+(?:\.\d+)?\s*(?:cm|%)\s+(?:as\s+)?(?:fill|filled)\s*level/i);
  });

  test("4: reserved farms have no readings, no offline badge and no pump controls", async ({
    page,
  }) => {
    await page.goto("/farms");
    await expect(page.locator("main")).toBeVisible();

    const reserved = page.locator("[aria-disabled='true']").filter({ hasText: /Expansion Ready/ });
    await expect(reserved).toHaveCount(2);
    await expect(reserved.first()).toHaveAttribute("aria-label", /Not Deployed/i);
    await expect(page.locator("main")).not.toContainText(/Farm C[^.]*Offline/i);
  });

  test("5: simulated telemetry is labelled per configuration", async ({ page }) => {
    await page.goto("/");
    await expect(page.locator("main").getByText(/Simulated — per configuration/i).first()).toBeVisible();
  });

  test("6: old readings are stale and the label is marked stale", async ({ page }) => {
    await page.goto("/");
    await expect(page.locator("main")).toBeVisible();

    const stale = page.locator('[data-stale="true"]').first();
    await expect(stale).toBeVisible();
    const before = await stale.innerText();
    expect(before).toMatch(/stale/i);
  });

  test("7: offline nodes are not shown as Healthy", async ({ page }) => {
    await page.goto("/");

    const cards = page.locator("[data-status]");
    await expect(cards.first()).toBeVisible();
    const statuses = await cards.evaluateAll((nodes) =>
      nodes.map((node) => node.getAttribute("data-status")),
    );
    expect(statuses.length).toBeGreaterThan(0);
    expect(statuses).not.toContain("healthy");
  });

  test("8: no decision is shown before the decision engine exists", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByText(/No decision available yet/i).first()).toBeVisible();

    await gotoStep(page, "decision");
    await expect(page.getByText(/No decision to show yet\./i).first()).toBeVisible();
    await expect(page.locator("[data-decision-state]")).toHaveAttribute(
      "data-decision-state",
      "waiting",
    );
  });

  test("9: no forecast values are shown", async ({ page }) => {
    await page.goto("/");
    await expect(page.locator("main")).toBeVisible();

    const text = await page.locator("main").innerText();
    expect(text).not.toMatch(/forecast[^.]*\d/i);
    await expect(page.getByText(/forecast/i)).toHaveCount(0);
  });

  test("10: no benchmark improvement is invented", async ({ page }) => {
    await gotoStep(page, "benchmark");
    await expect(page.getByText(/Nothing is shown yet to avoid inventing numbers/i)).toBeVisible();
    const text = await page.locator("main").innerText();
    expect(text).not.toMatch(/\d+(\.\d+)?\s*%\s*(better|improvement|faster)/i);
  });

  test("11: the emergency stop is disabled, says Not connected yet and is absent in presentation", async ({
    page,
  }) => {
    await page.goto("/control");
    const stop = page.getByRole("button", { name: /Emergency stop: Not connected yet/i }).first();
    await expect(stop).toBeVisible();
    await expect(stop).toBeDisabled();
    await expect(stop).toHaveAttribute("aria-disabled", "true");

    await gotoStep(page, "attract");
    await expect(page.getByRole("button", { name: /Not connected yet/i })).toHaveCount(0);
  });

  test("12: presentation restart does not alter operational data", async ({ page, request }) => {
    const before = await request.get(`${BACKEND}/api/readings?limit=1`);
    const beforeRows = (await before.json()) as { id: number; ts: number }[];

    await gotoStep(page, "status");
    const valuesBefore = await page.getByText(/Air temperature|Sensor distance/).first().innerText();

    await page.getByRole("button", { name: "Restart", exact: true }).click();
    await expect(page.locator('[data-step="attract"]')).toBeVisible();

    const after = await request.get(`${BACKEND}/api/readings?limit=1`);
    const afterRows = (await after.json()) as { id: number; ts: number }[];

    expect(afterRows).toEqual(beforeRows);

    await page.getByRole("button", { name: "Begin Demonstration" }).click();
    await expect(page.locator('[data-step="status"]')).toBeVisible();
    const valuesAfter = await page.getByText(/Air temperature|Sensor distance/).first().innerText();
    expect(valuesAfter).toBe(valuesBefore);
  });
});
