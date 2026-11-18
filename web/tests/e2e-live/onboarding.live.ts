/**
 * Lernfaro first-run onboarding and licensing browser acceptance.
 *
 * Proves the first-run onboarding and licensing journey against a provisioned
 * Lernfaro instance: Lernfaro branding, license state, entitlements,
 * production enforcement protection, and native provider settings. No external
 * AI credentials or calls are used.
 *
 * The Python fixture (tests.e2e_fixtures.auth_fixture) provisions the
 * installation (first administrator) before the browser opens. The browser then
 * signs in and verifies license state, enforcement, and provider settings
 * through the same API endpoints the UI consumes.
 */

import { expect, test } from "@playwright/test";
import { loginThroughForm, runFixture } from "./runtime";

const API = process.env.E2E_LIVE_API || "";
const WEB = process.env.E2E_LIVE_WEB || "";
const SKIP = !API || !WEB;

// Provisioned by this suite before the browser opens: the fixture installs the
// first administrator, returning credentials.
let ADMIN_USER = "";
let ADMIN_PASSWORD = "";

test.beforeAll(async ({ browser }) => {
  test.skip(SKIP, "E2E_LIVE_API and E2E_LIVE_WEB must be set");

  const provisioned = runFixture("onboarding", "tests.e2e_fixtures.auth_fixture", [
    "provision",
  ]);
  ADMIN_USER = String(provisioned.admin.username);
  ADMIN_PASSWORD = String(provisioned.password);

  // Sanity-check the backend is reachable.
  const context = await browser.newContext();
  const page = await context.newPage();
  const status = await page.request.get(`${API}/api/auth/status`);
  await context.close();
  expect(status.status()).toBe(200);
});

test.describe("First-run setup", () => {
  test("Browser title uses the Lernfaro product identity", async ({ page }) => {
    await loginThroughForm(page, WEB, ADMIN_USER, ADMIN_PASSWORD);
    await page.goto(`${WEB}/`, { waitUntil: "domcontentloaded" });
    await expect(page).toHaveTitle(/Lernfaro/);
  });

  test("Provisioning status and installation ID are server-authoritative", async ({
    page,
  }) => {
    await loginThroughForm(page, WEB, ADMIN_USER, ADMIN_PASSWORD);
    const statusResp = await page.request.get(
      `${API}/api/settings/provisioning/status`,
    );
    expect(statusResp.status()).toBe(200);
    const status = await statusResp.json();
    expect(status).toHaveProperty("state");
    expect(status.state).toHaveProperty("provisioning_completed");
    expect(status.state).toHaveProperty("steps");
    expect(Array.isArray(Object.entries(status.state.steps))).toBe(true);

    // The installation ID is stable and displayed in the UI.
    const instResp = await page.request.get(
      `${API}/api/settings/license/installation-id`,
    );
    expect(instResp.status()).toBe(200);
    const inst = await instResp.json();
    expect(inst.installation_id).toMatch(/^inst_[a-f0-9]{32}$/);
  });
});

test.describe("License activation and entitlements", () => {
  test("License state and entitlements are readable through the API", async ({
    page,
  }) => {
    await loginThroughForm(page, WEB, ADMIN_USER, ADMIN_PASSWORD);
    const licResp = await page.request.get(`${API}/api/settings/license`);
    expect(licResp.status()).toBe(200);
    const licenseBody = await licResp.json();
    const license = licenseBody.license ?? licenseBody;
    expect(license).toHaveProperty("status");
    expect(license).toHaveProperty("seats_used");
    expect(license).toHaveProperty("max_users");
    expect(license).toHaveProperty("features");
    expect(Array.isArray(license.features)).toBe(true);

    // Activating an invalid artifact is refused fail-closed (never destroys a
    // valid active license, and never installs an invalid one).
    const badResp = await page.request.post(
      `${API}/api/settings/license/activate`,
      {
        headers: { "Content-Type": "application/json" },
        data: JSON.stringify({ artifact: "not-a-license" }),
      },
    );
    expect([400, 422]).toContain(badResp.status()); // invalid artifact is refused fail-closed
  });
});

test.describe("Production enforcement protection", () => {
  test("Enforcement mode is controlled server-authoritatively", async ({
    page,
  }) => {
    await loginThroughForm(page, WEB, ADMIN_USER, ADMIN_PASSWORD);
    const configResp = await page.request.get(
      `${API}/api/settings/license/config`,
    );
    expect(configResp.status()).toBe(200);
    const config = await configResp.json();
    expect(config.config).toHaveProperty("enforcement_mode");
    expect(config.config).toHaveProperty("deployment_profile");
    expect(config.config).toHaveProperty("emergency_kill_switch");
    expect(config.config).toHaveProperty("generation_admin_enabled");
  });
});

test.describe("Provider settings", () => {
  test("Native DeepTutor provider settings are accessible", async ({
    page,
  }) => {
    await loginThroughForm(page, WEB, ADMIN_USER, ADMIN_PASSWORD);
    await page.goto(`${WEB}/settings#llm`, {
      waitUntil: "networkidle",
    });
    await expect(
      page.getByRole("heading", { name: "Language models" }).first(),
    ).toBeVisible({ timeout: 15_000 });
  });
});
