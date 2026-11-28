/**
 * Live AI usage dashboard acceptance (Phase 1J.3-C5).
 *
 * The learner figures asserted here are not seeded rows: the fixture makes the
 * learner dispatch through the pinned get-tok gateway, and the settlement of
 * that dispatch is what the dashboard must show. Everything is opt-in through
 * ``E2E_LIVE_API``/``E2E_LIVE_WEB`` like the other live suites.
 */
import fs from "node:fs";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { REPO_ROOT, loginThroughForm, runFixture } from "./runtime";

const API = process.env.E2E_LIVE_API || "";
const WEB = process.env.E2E_LIVE_WEB || "";
const SUITE = "ai-usage";
const EVIDENCE = path.resolve(
  process.env.E2E_EVIDENCE_DIR ||
    path.join(REPO_ROOT, "evidence", "c5", "screenshots"),
);
fs.mkdirSync(EVIDENCE, { recursive: true });

interface Fixture {
  accounts: {
    admin: { username: string; password: string; id: string };
    learner_a: { username: string; password: string; id: string };
    learner_b: { username: string; password: string; id: string };
  };
  confirmed_tokens: number;
  held_tokens: number;
  reservations: Array<{ reservation_id: string; state: string; status: string }>;
  learner_ledger: string;
  learner_b_ledger: string;
}

let F: Fixture;

test.describe.configure({ mode: "serial" });

async function shot(page: Page, name: string): Promise<void> {
  await page.screenshot({ path: path.join(EVIDENCE, `${name}.png`), fullPage: true });
}

function num(text: string | null): number {
  return Number((text || "0").replace(/[^0-9-]/g, ""));
}

test.beforeAll(async ({ playwright }) => {
  test.skip(!API || !WEB, "E2E_LIVE_API/E2E_LIVE_WEB unset: live suite is opt-in");
  const probe = await playwright.request.newContext({ baseURL: API });
  const status = await probe.get("/api/auth/status");
  await probe.dispose();
  expect(status.status(), `backend at ${API} is not reachable`).toBe(200);
  F = runFixture(SUITE, "tests.e2e_fixtures.ai_usage_fixture", ["seed"]) as unknown as Fixture;
  expect(F.confirmed_tokens, "the fixture produced real confirmed usage").toBeGreaterThan(0);
});

test("B1/B2 learner reaches their own usage and sees nonzero consumption", async ({ page }) => {
  await loginThroughForm(page, WEB, F.accounts.learner_a.username, F.accounts.learner_a.password);

  // Navigate through the product's own settings navigation, not a direct URL.
  await page.goto(`${WEB}/settings/general`, { waitUntil: "domcontentloaded" });
  await page.getByRole("link", { name: /AI usage/i }).first().click();
  await expect(page).toHaveURL(/\/settings\/ai-usage/);
  await expect(page.getByTestId("ai-usage-page")).toBeVisible();

  const confirmed = page.getByTestId("confirmed-total");
  await expect(confirmed).toContainText(/\d/);
  await expect
    .poll(async () => num(await confirmed.textContent()))
    .toBeGreaterThan(0);
  await shot(page, "B1-learner-ai-usage");
});

test("B3 confirmed and estimated stay separate", async ({ page }) => {
  await loginThroughForm(page, WEB, F.accounts.learner_a.username, F.accounts.learner_a.password);
  await page.goto(`${WEB}/settings/ai-usage`, { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("confirmed-total")).toBeVisible();
  // Both categories exist as their own figures; neither is folded into the other.
  await expect(page.getByTestId("estimated-usage")).toBeVisible();
  const confirmed = num(await page.getByTestId("confirmed-total").textContent());
  const estimated = num(await page.getByTestId("estimated-usage").textContent());
  expect(confirmed).toBeGreaterThan(0);
  // The two are separate cards, so the page never presents one merged number.
  await expect(page.getByTestId("confirmed-total")).not.toHaveText(
    String(confirmed + estimated),
  );
  await expect(page.getByTestId("coverage-notice")).toContainText(/instrumented|measured|spending/i);
  await shot(page, "B3-categories");
});

test("B4 reserved and held capacity are labelled, never shown as consumption", async ({ page }) => {
  await loginThroughForm(page, WEB, F.accounts.learner_a.username, F.accounts.learner_a.password);
  await page.goto(`${WEB}/settings/ai-usage`, { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("reserved-capacity")).toBeVisible();
  await expect(page.getByTestId("held-capacity")).toBeVisible();
  await expect(page.getByTestId("released-capacity")).toBeVisible();
  // The labels must say these are not consumption.
  await expect(page.locator("body")).toContainText(/not consumption|unknown|never sent/i);
});

test("B5 reporting-period filters work", async ({ page }) => {
  await loginThroughForm(page, WEB, F.accounts.learner_a.username, F.accounts.learner_a.password);
  await page.goto(`${WEB}/settings/ai-usage`, { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("confirmed-total")).toBeVisible();
  await page.getByTestId("period-today").click();
  await expect(page.getByTestId("period-today")).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByTestId("confirmed-total")).toBeVisible();
  await page.getByTestId("period-all").click();
  await expect(page.getByTestId("period-all")).toHaveAttribute("aria-pressed", "true");
  await expect.poll(async () => num(await page.getByTestId("confirmed-total").textContent())).toBeGreaterThan(0);
  await shot(page, "B5-period-filter");
});

test("B6 request pagination works", async ({ page }) => {
  await loginThroughForm(page, WEB, F.accounts.learner_a.username, F.accounts.learner_a.password);
  await page.goto(`${WEB}/settings/ai-usage`, { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("request-history")).toBeVisible();
  const rows = page.getByTestId("history-row");
  const count = await rows.count();
  expect(count).toBeGreaterThan(0);
  // Page size is 10; with fewer rows the next control is correctly disabled.
  if (count >= 10) {
    await page.getByTestId("history-next").click();
    await expect(page.getByTestId("history-range")).not.toContainText("1–");
  } else {
    await expect(page.getByTestId("history-next")).toBeDisabled();
    await expect(page.getByTestId("history-prev")).toBeDisabled();
  }
});

test("B7/B8 administrator sees installation usage that matches the backend", async ({
  page,
  playwright,
}) => {
  const request = await playwright.request.newContext({ baseURL: API });
  const login = await request.post("/api/auth/login", {
    data: { username: F.accounts.admin.username, password: F.accounts.admin.password },
  });
  expect(login.ok(), "admin login").toBeTruthy();
  const summary = await request.get("/api/admin/ai/usage/summary?period=last30");
  expect(summary.ok()).toBeTruthy();
  const backend = (await summary.json()) as { totals: { confirmed: { total_tokens: number } } };
  await request.dispose();
  test.info().annotations.push({
    type: "backend-confirmed",
    description: String(backend.totals.confirmed.total_tokens),
  });

  await loginThroughForm(page, WEB, F.accounts.admin.username, F.accounts.admin.password);
  await page.goto(`${WEB}/admin/users`, { waitUntil: "domcontentloaded" });
  await page.getByTestId("admin-ai-usage-link").click();
  await expect(page).toHaveURL(/\/admin\/ai-usage/);
  await expect(page.getByTestId("admin-ai-usage-page")).toBeVisible();
  await expect(page.getByTestId("admin-confirmed")).toBeVisible();
  const shown = num(await page.getByTestId("admin-confirmed").textContent());
  expect(shown).toBe(backend.totals.confirmed.total_tokens);
  await expect(page.getByTestId("admin-coverage-notice")).toContainText(/spending|instrumented/i);
  await shot(page, "B7-admin-installation-usage");
});

test("B9 reconciliation review works and B10 unsafe release is unavailable", async ({ page }) => {
  await loginThroughForm(page, WEB, F.accounts.admin.username, F.accounts.admin.password);
  await page.goto(`${WEB}/admin/ai-usage`, { waitUntil: "domcontentloaded" });
  await page.getByTestId("tab-reconciliation").click();
  await expect(page.getByTestId("reconciliation-queue")).toBeVisible();

  const reviewButtons = page.getByTestId("review-row");
  if ((await reviewButtons.count()) === 0) {
    await expect(page.getByTestId("queue-empty")).toBeVisible();
    return;
  }
  await reviewButtons.first().click();
  await expect(page.getByTestId("reconciliation-detail")).toBeVisible();
  // A dispatched reservation must never offer release.
  await expect(page.getByTestId("action-release")).toBeDisabled();
  await expect(page.getByTestId("release-unavailable")).toBeVisible();

  await page.getByTestId("justification").fill("e2e review: confirmed dispatch, hold retained");
  await page.getByTestId("action-review").click();
  await expect(page.getByTestId("audit-events")).toBeVisible();
  await shot(page, "B9-reconciliation-review");
});

test("B11 a learner cannot read administrator usage", async ({ page, playwright }) => {
  await loginThroughForm(page, WEB, F.accounts.learner_a.username, F.accounts.learner_a.password);
  const anonymousAdmin = await page.evaluate(async () => {
    const response = await fetch("/api/admin/ai/usage/summary", { credentials: "include" });
    return response.status;
  });
  expect([401, 403]).toContain(anonymousAdmin);

  await page.goto(`${WEB}/admin/ai-usage`, { waitUntil: "domcontentloaded" });
  await expect(page).not.toHaveURL(/\/admin\/ai-usage/);

  // The other learner's ledger is never reachable through the learner surface.
  const other = await page.evaluate(
    async ({ id }) => {
      const response = await fetch(`/api/ai/usage/me?period=all`, { credentials: "include" });
      const body = await response.json();
      return { owner: body?.scope?.owner_id ?? null, leaked: JSON.stringify(body).includes(id) };
    },
    { id: F.accounts.learner_b.id },
  );
  expect(other.owner).toBe(F.accounts.learner_a.id);
  expect(other.leaked).toBe(false);
  const request = await playwright.request.newContext({ baseURL: API });
  await request.dispose();
});

test("B12 empty history and missing pricing display correctly", async ({ page }) => {
  await loginThroughForm(page, WEB, F.accounts.learner_b.username, F.accounts.learner_b.password);
  await page.goto(`${WEB}/settings/ai-usage`, { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("history-empty")).toBeVisible();
  // An unavailable cost is never rendered as zero currency.
  await expect(page.locator("body")).not.toContainText(/€\s?0(\.00)?/);
  await shot(page, "B12-empty-learner");
});

test("B13 localization works in a supported locale", async ({ page }) => {
  await loginThroughForm(page, WEB, F.accounts.learner_a.username, F.accounts.learner_a.password);
  await page.goto(`${WEB}/settings/ai-usage`, { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("confirmed-total")).toBeVisible();
  const englishHeading = await page.getByRole("heading", { level: 1 }).first().textContent();

  await page.evaluate(() => {
    window.localStorage.setItem("i18nextLng", "de");
  });
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect
    .poll(async () => page.getByRole("heading", { level: 1 }).first().textContent())
    .not.toBe(englishHeading);
  await expect(page.locator("body")).toContainText(/Bestätigt|KI-Nutzung|Anfragen/i);
  await shot(page, "B13-german");
});

test("B14 backend failures show a sanitized message", async ({ page }) => {
  await loginThroughForm(page, WEB, F.accounts.learner_a.username, F.accounts.learner_a.password);
  await page.route("**/api/ai/usage/me**", (route) =>
    route.fulfill({
      status: 500,
      contentType: "application/json",
      body: JSON.stringify({ detail: "Usage reporting is temporarily unavailable." }),
    }),
  );
  await page.goto(`${WEB}/settings/ai-usage`, { waitUntil: "domcontentloaded" });
  const alert = page.getByTestId("ai-usage-error");
  await expect(alert).toBeVisible();
  await expect(alert).toContainText(/temporarily unavailable/i);
  // No stack trace, module path or internal identifier reaches the page.
  await expect(alert).not.toContainText(/Traceback|deeptutor\.|sqlite3|File "/);
  await shot(page, "B14-sanitized-error");
});
