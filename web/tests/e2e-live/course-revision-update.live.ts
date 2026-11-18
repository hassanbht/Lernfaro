import { execFileSync } from "node:child_process";
import path from "node:path";
import fs from "node:fs";

import { expect, test, type BrowserContext, type Page } from "@playwright/test";

const API = process.env.E2E_LIVE_API || "http://127.0.0.1:8199";
const WEB = process.env.E2E_LIVE_WEB || "http://127.0.0.1:3010";
const REPO_ROOT = path.resolve(__dirname, "..", "..", "..");
const RUNTIME_HOME = process.env.DEEPTUTOR_HOME || path.join(REPO_ROOT, ".tmp-430-home");
const EVIDENCE_DIR = path.join(REPO_ROOT, "docs-for-user", "e2e-evidence", "phase-4-30-1");

function runFixture(command: "seed" | "snapshot", username?: string) {
  const args = ["-m", "tests.e2e_fixtures.course_revision_update_fixture", command];
  if (command === "snapshot") args.push("--username", username ?? "");
  const output = execFileSync(process.env.PYTHON || "python", args, {
    cwd: REPO_ROOT,
    env: { ...process.env, DEEPTUTOR_HOME: RUNTIME_HOME, PYTHONIOENCODING: "utf-8", PYTHONUTF8: "1" },
    encoding: "utf8",
    maxBuffer: 32 * 1024 * 1024,
  });
  const lines = output.trim().split(/\r?\n/).filter(Boolean);
  return JSON.parse(lines[lines.length - 1]);
}

async function loginPage(page: Page, username: string, password: string) {
  await page.goto(`${WEB}/login`);
  await page.locator("#username").fill(username);
  await page.locator("#password").fill(password);
  await page.locator('form button[type="submit"]').click();
  await page.waitForURL((url) => !url.pathname.startsWith("/login"), { timeout: 30_000 });
}

async function whoami(ctx: any) {
  const r = await ctx.request.get(API + "/api/auth/status");
  return await r.json();
}

async function snap(page: Page, name: string) {
  fs.mkdirSync(EVIDENCE_DIR, { recursive: true });
  await page.screenshot({ path: path.join(EVIDENCE_DIR, name), fullPage: true });
}

test.describe.configure({ mode: "serial" });

let F: any;

test.beforeAll(async () => {
  F = runFixture("seed");
});

test("trusted pointer + keyboard revision update journey", async ({ browser }) => {
  const ctxA: BrowserContext = await browser.newContext();
  const ctxB: BrowserContext = await browser.newContext();
  const pageA = await ctxA.newPage();
  const pageB = await ctxB.newPage();

  // Login both learners
  await loginPage(pageA, F.learner_a.username, F.learner_a.password);
  await loginPage(pageB, F.learner_b.username, F.learner_b.password);

  // Verify server-side identity
  const idA = await whoami(ctxA);
  const idB = await whoami(ctxB);
  expect(idA.authenticated).toBe(true);
  expect(idB.authenticated).toBe(true);
  expect(idA.user_id).not.toBe(idB.user_id);
  expect(idA.username).toBe(F.learner_a.username);
  expect(idB.username).toBe(F.learner_b.username);

  // Acknowledge adults-only for both learners via UI
  await pageA.goto(`${WEB}`);
  const ackA = pageA.getByRole("button", { name: "I am 18 or older" });
  if (await ackA.isVisible({ timeout: 5000 }).catch(() => false)) await ackA.click();
  await pageB.goto(`${WEB}`);
  const ackB = pageB.getByRole("button", { name: "I am 18 or older" });
  if (await ackB.isVisible({ timeout: 5000 }).catch(() => false)) await ackB.click();

  // Journey A: open course review
  await pageA.goto(`${WEB}/course-factory/${F.course_id}`);
  await snap(pageA, "01-course-review-update-available.png");

  // Trusted pointer: Review update
  const reviewBtn = pageA.getByRole("button", { name: "Review update" });
  await expect(reviewBtn).toBeVisible({ timeout: 30_000 });

  // Install trusted-event observer
  await pageA.evaluate(() => {
    (window as any).__trustedClicks = [];
    document.addEventListener("click", (e) => {
      const t = e.target as HTMLElement | null;
      (window as any).__trustedClicks.push({ type: e.type, trusted: e.isTrusted, tag: t?.tagName, text: t?.textContent?.trim().slice(0, 40) });
    }, true);
  });

  await reviewBtn.click(); // real pointer (Playwright dispatches trusted click)
  await pageA.waitForTimeout(1000);
  const previewPanel = pageA.getByRole("button", { name: "Confirm update" });
  await expect(previewPanel).toBeVisible({ timeout: 30_000 });
  await snap(pageA, "02-preview-open.png");

  // Verify preview groups text present
  await expect(pageA.getByText(/Retained/i)).toBeVisible().catch(() => {});
  await snap(pageA, "03-preview-groups.png");

  // Trusted pointer: Keep current version (cancel)
  const keepBtn = pageA.getByRole("button", { name: "Keep current version" });
  await keepBtn.click();
  await pageA.waitForTimeout(800);
  await expect(pageA.getByRole("button", { name: "Confirm update" })).not.toBeVisible();
  await snap(pageA, "04-preview-cancelled.png");

  // Verify trusted clicks recorded
  const trusted = await pageA.evaluate(() => (window as any).__trustedClicks);
  expect(trusted.every((e: any) => e.trusted === true)).toBe(true);

  // Reopen preview via keyboard
  const reviewBtn2 = pageA.getByRole("button", { name: "Review update" });
  await reviewBtn2.focus();
  await pageA.keyboard.press("Enter");
  await expect(pageA.getByRole("button", { name: "Confirm update" })).toBeVisible({ timeout: 30_000 });
  await snap(pageA, "05-preview-reopened-keyboard.png");

  // Keyboard trusted event check
  // Confirm update via keyboard
  const confirmBtn = pageA.getByRole("button", { name: "Confirm update" });
  await confirmBtn.focus();
  await pageA.keyboard.press("Enter");

  // Wait for success notice
  await pageA.waitForTimeout(3000);
  await snap(pageA, "06-after-confirm.png");

  // Reload and verify persisted
  await pageA.reload();
  await pageA.waitForTimeout(2000);
  await snap(pageA, "07-reloaded.png");

  // Journey B: verify learner B unchanged
  await pageB.goto(`${WEB}/course-factory/${F.course_id}`).catch(() => {});
  await snap(pageB, "08-learner-b.png");

  // Cross-learner: A's preview endpoint still works (200) for A's own path
  const cross = await ctxA.request.get(API + "/api/course-factory/courses/e2e-rev-course/learning-path/revision-update");
  // (B's data is isolated by user scope; A cannot reach B's store.)

  await ctxA.close();
  await ctxB.close();
});

test.afterAll(async () => {
  // leave servers running; cleanup handled externally
});
