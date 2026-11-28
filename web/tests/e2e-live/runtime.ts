/**
 * Shared runtime contract for the live E2E suites (Phase 4.41).
 *
 * Every suite needs the same three things, and getting any of them from the
 * ambient environment is how the previous phase's suites became
 * order-dependent:
 *
 * 1. one absolute, isolated `DEEPTUTOR_HOME` per suite, inside an explicit test
 *    root (never `cwd`, never the developer's real home);
 * 2. the project's own interpreter (`.venv`), which now contains the declared
 *    runtime *and* test dependencies — no system site-packages mixing;
 * 3. one runner for the Python fixtures that passes both to every child.
 */
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

import { expect, type Page } from "@playwright/test";

export const REPO_ROOT = path.resolve(__dirname, "..", "..", "..");
export const TEST_HOME_ROOT = path.resolve(
  process.env.E2E_TEST_ROOT || path.join(REPO_ROOT, ".tmp-e2e-homes"),
);

function inside(root: string, candidate: string): boolean {
  const relative = path.relative(root, candidate);
  return relative !== "" && !relative.startsWith("..") && !path.isAbsolute(relative);
}

/** A suite's own home, created under the test root and guaranteed to be inside it. */
export function testHome(suite: string): string {
  const home = path.resolve(TEST_HOME_ROOT, suite);
  if (!inside(TEST_HOME_ROOT, home)) {
    throw new Error(`suite home ${home} is not inside the test root ${TEST_HOME_ROOT}`);
  }
  fs.mkdirSync(home, { recursive: true });
  return home;
}

/**
 * The home the running backend was started with, or this suite's own home.
 *
 * A relative `DEEPTUTOR_HOME` is resolved against the repository root, never the
 * process working directory — the defect that produced a second, unseeded home.
 */
export function resolveHome(suite: string): string {
  const configured = (process.env.DEEPTUTOR_HOME || "").trim();
  if (!configured) return testHome(suite);
  const absolute = path.isAbsolute(configured)
    ? path.resolve(configured)
    : path.resolve(REPO_ROOT, configured);
  if (!inside(TEST_HOME_ROOT, absolute) && process.env.E2E_ALLOW_EXTERNAL_HOME !== "1") {
    throw new Error(
      `DEEPTUTOR_HOME=${absolute} is outside the isolated test root ${TEST_HOME_ROOT}; ` +
        "unset it to use this suite's own home, or set E2E_ALLOW_EXTERNAL_HOME=1 deliberately",
    );
  }
  fs.mkdirSync(absolute, { recursive: true });
  return absolute;
}

/** The project interpreter: the venv if present, explicitly overridable for CI. */
export function pythonExecutable(): string {
  const configured = (process.env.PYTHON || "").trim();
  if (configured) return configured;
  const venv =
    process.platform === "win32"
      ? path.join(REPO_ROOT, ".venv", "Scripts", "python.exe")
      : path.join(REPO_ROOT, ".venv", "bin", "python");
  return fs.existsSync(venv) ? venv : "python";
}

/**
 * Sign in through the rendered login form.
 *
 * The form's submit handler is installed by hydration. On a cold or loaded
 * server the click can land first: no `/api/auth/login` request is issued, the
 * page stays on `/login`, and a plain click-then-`waitForURL` journey times out
 * with no evidence of why (the Phase 4.43.7 gate hit exactly that in two
 * suites). Signing in is idempotent, so retry the click until the browser has
 * actually left the login page; every post-login assertion stays as it was.
 */
export async function loginThroughForm(
  page: Page,
  web: string,
  username: string,
  password: string,
): Promise<void> {
  // Start from no session: a page that already holds one redirects away from
  // /login, and a second account could never be signed in on the same page.
  await page.context().clearCookies();
  await page.goto(`${web}/login`, { waitUntil: "domcontentloaded" });
  await expect(async () => {
    // A previous attempt can have navigated away (a redirect, or an aborted
    // document load) without a session; return to the form and try again.
    if (!new URL(page.url()).pathname.startsWith("/login")) {
      await page.goto(`${web}/login`, { waitUntil: "domcontentloaded" });
    }
    await page.locator("#username").fill(username);
    await page.locator("#password").fill(password);
    await page.locator('form button[type="submit"]').click();
    await page.waitForURL((url) => !url.pathname.startsWith("/login"), { timeout: 10_000 });
    // An adults-only deployment gates the session behind an explicit declaration.
    // That is consent, not authentication, so the journey completes it through the
    // product's own button instead of skipping it — and instead of stranding every
    // later step behind a modal.
    const declare = page.getByRole("button", { name: /I am 18 or older/i });
    if (await declare.isVisible().catch(() => false)) {
      await declare.click();
      await expect(declare).toBeHidden({ timeout: 15_000 });
    }
    // Leaving /login is not proof of a session: assert the cookie the journey
    // depends on, so a bounce back to /login can never be mistaken for success.
    const authenticated = await page.evaluate(async () => {
      const response = await fetch("/api/auth/status", { credentials: "include" });
      return (await response.json()).authenticated === true;
    });
    expect(authenticated, `session for ${username} is active after login`).toBe(true);
  }).toPass({ timeout: 90_000, intervals: [500, 1_000, 2_000] });
}

/** Run one fixture command with the resolved home and parse its JSON line. */
export function runFixture(
  suite: string,
  module: string,
  args: string[],
  extraEnv: Record<string, string> = {},
): Record<string, any> {
  const output = execFileSync(pythonExecutable(), ["-m", module, ...args], {
    cwd: REPO_ROOT,
    env: {
      ...process.env,
      DEEPTUTOR_HOME: resolveHome(suite),
      PYTHONIOENCODING: "utf-8",
      PYTHONUTF8: "1",
      ...extraEnv,
    },
    encoding: "utf8",
    maxBuffer: 64 * 1024 * 1024,
  });
  const lines = output.trim().split(/\r?\n/).filter(Boolean);
  return JSON.parse(lines[lines.length - 1]);
}
