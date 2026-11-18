/**
 * Shared harness for the Chat Practice browser acceptance (Phase 4.43.6).
 *
 * The four Chat Practice specs run under the repository's shared live runner
 * (`scripts/e2e/run_live_acceptance.sh chat-practice`), which owns the isolated
 * `DEEPTUTOR_HOME`, the backend process, the prebuilt production frontend,
 * ports, bounded readiness checks and teardown. This module adds only what all
 * four specs share: the fixture, the login journey, one chat opening, the
 * practice completion journey and evidence paths.
 */
import { expect, type Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

import { REPO_ROOT, runFixture } from "./e2e-live/runtime";

export const SUITE = "chat-practice";
export const API = (process.env.E2E_LIVE_API || "http://127.0.0.1:8331").replace(/\/+$/, "");
export const WEB = (
  process.env.E2E_LIVE_WEB ||
  process.env.WEB_BASE_URL ||
  "http://127.0.0.1:3331"
).replace(/\/+$/, "");
export const EVIDENCE_DIR =
  process.env.E2E_EVIDENCE_DIR ||
  path.join(REPO_ROOT, "docs-for-user", "e2e-evidence", "phase-4-43-6");

export interface Scenario {
  slug: string;
  course_id: string;
  course_title: string;
  course_revision: number;
  module_id: string;
  concept_id: string;
  concept_name: string;
  objective_id: string;
  learning_path_id: string;
  knowledge_point_id: string;
  item_id: string;
  prompt: string;
  correct_body: string;
  wrong_body: string;
  explanation: string;
}

export type Locale = "en" | "de-AT" | "fa-IR" | "zh";

export interface Fixture {
  learner: { username: string; password: string };
  learner_b: { username: string; password: string };
  primary: Scenario;
  restart: Scenario;
  locales: Record<Locale, Scenario>;
}

/** Values that must never appear on the wire before an explicit submission. */
export const FORBIDDEN = [
  "expected_answer",
  "correct_answer",
  "correct_label",
  "correct_body",
  "correct_option",
  "answer_key",
  "is_correct",
  "explanation",
  "graded",
];

export function wc(): boolean {
  return Boolean(process.env.E2E_LIVE_API && process.env.E2E_LIVE_WEB);
}

export function seedFixture(): Fixture {
  return runFixture(SUITE, "tests.e2e_fixtures.chat_practice_fixture", ["seed"]) as Fixture;
}

export function snapshotLearner(username: string): Record<string, any> {
  return runFixture(SUITE, "tests.e2e_fixtures.chat_practice_fixture", [
    "snapshot",
    "--username",
    username,
  ]);
}

export function pathState(snapshot: Record<string, any>, pathId: string): Record<string, any> {
  const state = snapshot.paths?.[pathId];
  expect(state, `learning path ${pathId} exists for this account`).toBeTruthy();
  return state;
}

export function forbiddenKeys(value: unknown, found: string[] = []): string[] {
  if (Array.isArray(value)) {
    for (const entry of value) forbiddenKeys(entry, found);
  } else if (value && typeof value === "object") {
    for (const [key, nested] of Object.entries(value as Record<string, unknown>)) {
      if (FORBIDDEN.includes(key)) found.push(key);
      forbiddenKeys(nested, found);
    }
  }
  return found;
}

export function evidenceFile(name: string): string {
  fs.mkdirSync(EVIDENCE_DIR, { recursive: true });
  return path.join(EVIDENCE_DIR, name);
}

export async function screenshot(page: Page, name: string): Promise<string> {
  const target = evidenceFile(name);
  await page.screenshot({ path: target, fullPage: true });
  return target;
}

/** Sign in through the rendered form; the journey starts from an empty cookie jar. */
export async function login(page: Page, username: string, password: string): Promise<void> {
  await page.goto(`${WEB}/login`, { waitUntil: "domcontentloaded" });
  await page.locator("#username").fill(username);
  await page.locator("#password").fill(password);
  await page.locator('form button[type="submit"]').click();
  await page.waitForURL((url) => !url.pathname.startsWith("/login"), { timeout: 30_000 });
}

export interface OpenedChat {
  sessionId: string;
  attachStatus: number;
  attachBody: Record<string, any>;
}

/**
 * Open one course-aware Chat and return the real server session id.
 *
 * The rewrite `/chat?course=&concept=` → `/chat/{sessionId}` is driven by the
 * server's attach response, so the id asserted here is the one the server
 * returned — never a hardcoded or fabricated route.
 */
export async function openCourseChat(page: Page, scenario: Scenario): Promise<OpenedChat> {
  const attach = page.waitForResponse(
    (response) =>
      response.url().includes("/api/tutor/practice/chat-card/attach") &&
      response.request().method() === "POST",
    { timeout: 60_000 },
  );
  await page.goto(
    `${WEB}/chat?course=${encodeURIComponent(scenario.course_id)}` +
      `&concept=${encodeURIComponent(scenario.concept_id)}`,
    { waitUntil: "domcontentloaded" },
  );
  await page.waitForURL((url) => url.pathname.startsWith("/chat/"), { timeout: 60_000 });
  const response = await attach;
  const body = (await response.json().catch(() => ({}))) as Record<string, any>;
  const sessionId = String(body.session_id || "");
  expect(response.status(), `attach for ${scenario.course_id}: ${JSON.stringify(body)}`).toBe(200);
  expect(sessionId, "the attach response names the session").toBeTruthy();
  expect(new URL(page.url()).pathname, "the route is the server's session").toBe(
    `/chat/${sessionId}`,
  );
  return { sessionId, attachStatus: response.status(), attachBody: body };
}

/** The canonical card payload, read with the browser's own cookies. */
export async function cardPayload(page: Page, scenario: Scenario): Promise<Record<string, any>> {
  const response = await page.request.post(`${WEB}/api/tutor/practice/chat-card`, {
    data: { course_id: scenario.course_id, concept_id: scenario.concept_id },
  });
  expect(response.status(), "the canonical card resolves for its owner").toBe(200);
  return (await response.json()) as Record<string, any>;
}

export interface Completion {
  cardId: string;
  fresh: boolean;
  startStatus: number | null;
  submitStatus: number | null;
}

/**
 * Complete the learner journey through real controls: explicit Start, real
 * radio selection, explicit Submit. When the objective was already graded in
 * this home the card restores graded state instead, which is asserted rather
 * than treated as a failure.
 */
export async function completePractice(page: Page, scenario: Scenario): Promise<Completion> {
  const cards = page.locator('[data-testid="chat-practice-card"]');
  await expect(cards).toHaveCount(1, { timeout: 30_000 });
  const cardId = (await cards.first().getAttribute("data-card-id")) || "";
  expect(cardId, "the card carries the persisted card id").toBeTruthy();

  const start = page.getByTestId("chat-practice-start");
  const result = page.getByTestId("chat-practice-result");
  // The card mounts before its payload resolves, so `count()` sampled now can
  // legitimately be 0 for a fresh card. Wait for the card to settle into one of
  // its two terminal shapes — Start (ungraded) or the result (already graded) —
  // instead of guessing from a snapshot count.
  await expect(start.or(result)).toBeVisible({ timeout: 30_000 });
  let fresh = false;
  let startStatus: number | null = null;
  let submitStatus: number | null = null;

  if ((await start.count()) > 0) {
    fresh = true;
    await expect(start).toBeVisible();
    const [started] = await Promise.all([
      page.waitForResponse(
        (r) =>
          r.url().includes("/api/tutor/practice/start") && r.request().method() === "POST",
      ),
      start.click(),
    ]);
    startStatus = started.status();
    expect(startStatus, "explicit Start creates the canonical session").toBe(200);
    await expect(page.getByTestId("chat-practice-prompt")).toBeVisible({ timeout: 20_000 });

    const submit = page.getByTestId("chat-practice-submit");
    // Nothing is submitted implicitly: the control is disabled until a choice.
    await expect(submit).toBeDisabled();
    await page
      .getByTestId("chat-practice-option")
      .filter({ hasText: scenario.correct_body })
      .locator('input[type="radio"]')
      .check();
    await expect(submit).toBeEnabled();
    const [answered] = await Promise.all([
      page.waitForResponse(
        (r) =>
          /\/api\/mastery-paths\/practice\/sessions\/.+\/answer$/.test(
            new URL(r.url()).pathname,
          ) && r.request().method() === "POST",
      ),
      submit.click(),
    ]);
    submitStatus = answered.status();
    expect(submitStatus, "explicit Submit grades through the canonical route").toBe(200);
  }

  await expect(result).toBeVisible({ timeout: 20_000 });
  await expect(page.getByTestId("chat-practice-submit")).toHaveCount(0);
  return { cardId, fresh, startStatus, submitStatus };
}

/** The translations the application actually ships for one locale. */
export function localeStrings(locale: Locale): Record<string, string> {
  const file = path.join(__dirname, "..", "locales", locale, "app.json");
  const strings = JSON.parse(fs.readFileSync(file, "utf8")) as Record<string, string>;
  return strings;
}
