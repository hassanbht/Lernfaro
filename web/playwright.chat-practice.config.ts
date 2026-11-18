import { defineConfig, devices } from "@playwright/test";

/**
 * Phase 4.43.6 — Chat Practice browser acceptance.
 *
 * Registered with `scripts/e2e/run_live_acceptance.sh` as the `chat-practice`
 * suite: the shared runner owns the isolated `DEEPTUTOR_HOME`, the backend
 * process, the prebuilt production frontend, the ports, the bounded readiness
 * checks and teardown. This config only selects the four Chat Practice specs,
 * so there is no second service-orchestration path.
 *
 * Tracing stays off on purpose: a live trace records signed-in request headers
 * and cookies, and these artifacts may be uploaded on failure. Screenshots on
 * failure plus Playwright's result files are enough to diagnose a live failure.
 */
const BASE_URL =
  process.env.WEB_BASE_URL ||
  process.env.E2E_LIVE_WEB ||
  "http://127.0.0.1:3331";

export default defineConfig({
  testDir: "./tests",
  testMatch: /e2e-chat-practice-.*\.spec\.ts$/,
  fullyParallel: false,
  retries: 0,
  workers: 1,
  timeout: 180_000,
  expect: { timeout: 20_000 },
  reporter: [["list"]],
  use: {
    baseURL: BASE_URL,
    headless: true,
    trace: "off",
    screenshot: "only-on-failure",
    launchOptions: { args: ["--no-sandbox", "--disable-setuid-sandbox"] },
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
});
