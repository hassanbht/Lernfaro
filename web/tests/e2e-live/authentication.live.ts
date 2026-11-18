/**
 * Live authentication browser acceptance (Phase 4.34).
 *
 * Runs against a real FastAPI backend and a real Next.js frontend with auth
 * enabled. Nothing is mocked: login goes through the rendered form, the browser
 * cookie jar, and the real /api/auth/status endpoint.
 *
 *   DEEPTUTOR_HOME=<runtime home> \
 *   E2E_LIVE_API=http://127.0.0.1:8331 \
 *   E2E_LIVE_WEB=http://127.0.0.1:3331 \
 *   npx playwright test --project=live-e2e tests/e2e-live/authentication.live.ts
 */
import { expect, test } from "@playwright/test";

import { loginThroughForm, resolveHome, runFixture } from "./runtime";

const API = process.env.E2E_LIVE_API || "";
const WEB = process.env.E2E_LIVE_WEB || "";
const API_SKIP = !API;
const WEB_SKIP = !WEB;
const SUITE_HOME = resolveHome("authentication");

// Provisioned by this suite, in its own home, before anything signs in: the
// suite no longer depends on an account another run happened to create.
let ADMIN_USER = "";
let LEARNER_USER = "";
let PASSWORD = "";

test.describe.configure({ mode: "serial" });

test.beforeAll(async ({ playwright }) => {
  test.skip(API_SKIP, "E2E_LIVE_API unset");
  const provisioned = runFixture("authentication", "tests.e2e_fixtures.auth_fixture", [
    "provision",
  ]);
  ADMIN_USER = String(provisioned.admin.username);
  LEARNER_USER = String(provisioned.learner.username);
  PASSWORD = String(provisioned.password);
  expect(ADMIN_USER).not.toBe(LEARNER_USER);
  test.info().annotations.push({
    type: "fixture",
    description: `accounts provisioned in ${SUITE_HOME} (audience ${provisioned.audience})`,
  });

  const probe = await playwright.request.newContext({ baseURL: API });
  const status = await probe.get("/api/auth/status");
  await probe.dispose();
  expect(status.status()).toBe(200);
});

// ---------- Journey A: successful login ----------
test("A: successful browser login stores and sends the cookie", async ({ page }) => {
  test.skip(WEB_SKIP);
  await loginThroughForm(page, WEB, LEARNER_USER, PASSWORD);
  expect(page.url()).not.toContain("/login");

  const status = await page.evaluate(async () => {
    const r = await fetch("/api/auth/status", { credentials: "include" });
    return { http: r.status, body: await r.json() };
  });
  expect(status.http).toBe(200);
  expect(status.body.authenticated).toBe(true);
  expect(status.body.username).toBe(LEARNER_USER);

  // A protected learner surface is reachable *because* the session is real, so
  // the cookie is proven against a gated route rather than the status endpoint
  // alone. An adults-only deployment gates this route behind the declaration the
  // fixture already recorded.
  const protectedRoute = await page.request.get(`${WEB}/api/mastery-paths/progress`);
  expect(protectedRoute.status()).toBe(200);

  await page.reload();
  await page.waitForTimeout(1500);
  expect(page.url()).not.toContain("/login");
  const status2 = await page.evaluate(async () => {
    const r = await fetch("/api/auth/status", { credentials: "include" });
    return { http: r.status, body: await r.json() };
  });
  expect(status2.body.authenticated).toBe(true);
});

// ---------- Journey B: invalid credentials ----------
test("B: invalid credentials show an error and allow retry", async ({ page }) => {
  test.skip(WEB_SKIP);
  await page.goto(`${WEB}/login`, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(800);
  await page.locator("#username").fill(LEARNER_USER);
  await page.locator("#password").fill("WrongPass999!");
  await page.locator('button[type="submit"]').click();
  await page.waitForTimeout(2000);
  expect(page.url()).toContain("/login");
  await expect(page.locator("text=Incorrect")).toBeVisible({ timeout: 5000 });

  const status = await page.evaluate(async () => {
    const r = await fetch("/api/auth/status", { credentials: "include" });
    return (await r.json()).authenticated;
  });
  expect(status).toBe(false);

  // retry with valid credentials
  await loginThroughForm(page, WEB, LEARNER_USER, PASSWORD);
  expect(page.url()).not.toContain("/login");
});

// ---------- Journey C: logout ----------
test("C: logout invalidates the session", async ({ page }) => {
  test.skip(WEB_SKIP);
  await page.goto(`${WEB}/login`, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(800);
  await page.locator("#username").fill(LEARNER_USER);
  await page.locator("#password").fill(PASSWORD);
  await page.locator('button[type="submit"]').click();
  await page.waitForURL((u) => !u.pathname.startsWith("/login"), { timeout: 30_000 });

  const logoutStatus = await page.evaluate(async () => {
    const r = await fetch("/api/auth/logout", { method: "POST", credentials: "include" });
    return r.status;
  });
  expect(logoutStatus).toBe(200);

  // The middleware redirects an unauthenticated /chat to /login while the
  // document request is still in flight, which aborts that request. The outcome
  // under test is the redirect itself, so tolerate the abort and still require
  // the learner to land on /login.
  // The middleware answers the unauthenticated /chat document with a redirect
  // while that request is still in flight, so Chromium can surface the
  // superseded document load as ERR_ABORTED — from `goto` *or* from the
  // navigation wait itself. The outcome under test is the redirect, so retry
  // the round trip until the browser has actually landed on /login instead of
  // failing on which of the two calls observed the abort.
  await expect(async () => {
    await page
      .goto(`${WEB}/chat`, { waitUntil: "domcontentloaded" })
      .catch((error: Error) => {
        if (!String(error).includes("ERR_ABORTED")) throw error;
      });
    await page.waitForURL((url) => url.pathname.startsWith("/login"), { timeout: 5_000 });
  }).toPass({ timeout: 20_000, intervals: [500, 1_000] });
  expect(page.url()).toContain("/login");

  const status = await page.evaluate(async () => {
    const r = await fetch("/api/auth/status", { credentials: "include" });
    return (await r.json()).authenticated;
  });
  expect(status).toBe(false);
});

// ---------- Journey D: two independent learners ----------
test("D: two learners have independent sessions", async ({ browser }) => {
  test.skip(WEB_SKIP);
  const ctxA = await browser.newContext();
  const ctxB = await browser.newContext();
  const pageA = await ctxA.newPage();
  const pageB = await ctxB.newPage();

  for (const [page, user] of [
    [pageA, ADMIN_USER],
    [pageB, LEARNER_USER],
  ] as any) {
    await loginThroughForm(page, WEB, user, PASSWORD);
  }

  const userA = await pageA.evaluate(async () => {
    const r = await fetch("/api/auth/status", { credentials: "include" });
    return (await r.json()).username;
  });
  const userB = await pageB.evaluate(async () => {
    const r = await fetch("/api/auth/status", { credentials: "include" });
    return (await r.json()).username;
  });
  expect(userA).toBe(ADMIN_USER);
  expect(userB).toBe(LEARNER_USER);

  // logout A must not affect B
  await pageA.evaluate(async () => {
    await fetch("/api/auth/logout", { method: "POST", credentials: "include" });
  });
  const authA = await pageA.evaluate(async () => {
    const r = await fetch("/api/auth/status", { credentials: "include" });
    return (await r.json()).authenticated;
  });
  const authB = await pageB.evaluate(async () => {
    const r = await fetch("/api/auth/status", { credentials: "include" });
    return (await r.json()).authenticated;
  });
  expect(authA).toBe(false);
  expect(authB).toBe(true);

  await ctxA.close();
  await ctxB.close();
});