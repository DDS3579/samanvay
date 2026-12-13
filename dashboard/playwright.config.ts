import { defineConfig, devices } from "@playwright/test";

const PORT = 3030;
const BASE_URL = `http://127.0.0.1:${PORT}`;

/**
 * End-to-end QA for S-07.
 *
 * The config starts the Next.js dev server on a separate test port so the
 * developer server on 3010 is never disturbed. The backend must already run on
 * 127.0.0.1:8000 (see the completion report for the command).
 */
export default defineConfig({
  testDir: "./e2e",
  timeout: 120_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"], ["json", { outputFile: "qa/playwright-results.json" }]],
  use: {
    baseURL: BASE_URL,
    trace: "off",
    screenshot: "off",
  },
  projects: [
    {
      // The bundled Chromium download is blocked on this machine (the exe
      // cannot be executed), so the tests drive the installed Microsoft Edge,
      // which is Chromium-based. The engine is the same.
      name: "edge",
      use: { ...devices["Desktop Chrome"], channel: "msedge" },
    },
  ],
  // The production server is used instead of `next dev`: the dev server on
  // this machine exited under load during the screenshot run. Run
  // `npm run build` before `npm run test:e2e`.
  webServer: {
    command: `npx next start -p ${PORT}`,
    url: BASE_URL,
    reuseExistingServer: true,
    timeout: 180_000,
    env: {
      NEXT_PUBLIC_BACKEND_URL: "http://127.0.0.1:8000",
      NEXT_PUBLIC_DEPLOYMENT_HARDWARE: "sim",
    },
  },
});
