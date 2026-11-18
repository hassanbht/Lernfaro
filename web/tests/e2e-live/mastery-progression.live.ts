/**
 * Live mastery-gate progression acceptance (Phase 4.41, Task 6 Scenario B).
 *
 * Phase 4.40 proved the *below-threshold* decision: one correct answer, mastery
 * below the gate, so ``next_objective()`` kept the same objective for more
 * practice. This suite proves the other half: enough legitimate graded answers
 * clear the real gate, and the path then advances to the next objective.
 *
 * Nothing here is forced. Mastery starts empty, every attempt is submitted
 * through the rendered Guided Practice panel, and the gate comparison uses the
 * threshold the API reports. A fresh isolated home is seeded by
 * ``tests/e2e_fixtures/mastery_progression_fixture.py`` so this suite never
 * depends on another suite having run.
 */
import fs from "node:fs";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { REPO_ROOT, loginThroughForm, resolveHome, runFixture } from "./runtime";

const API = process.env.E2E_LIVE_API || "";
const WEB = process.env.E2E_LIVE_WEB || "";
const API_SKIP = !API;
const WEB_SKIP = !WEB;
const SUITE = "mastery-progression";
const EVIDENCE = path.resolve(
  process.env.E2E_EVIDENCE_DIR ||
    path.join(REPO_ROOT, "docs-for-user", "e2e-evidence", "phase-4-41"),
);
fs.mkdirSync(EVIDENCE, { recursive: true });

interface ObjectiveFixture {
  knowledge_point_id: string;
  name: string;
  concept_id: string;
  items: Array<{ item_id: string; prompt: string; correct_body: string }>;
}

interface Fixture {
  learner_a: { username: string; password: string };
  learner_b: { username: string; password: string };
  course_id: string;
  revision: number;
  path_id: string;
  objectives: { photosynthesis: ObjectiveFixture; chlorophyll: ObjectiveFixture };
}

//: The number of graded attempts the real policy needs: with the current
//: recency-weighted accuracy and its two-attempt confidence cap, two correct
//: answers top out at 0.8, which is below the 0.9 memory gate. Three clear it.
//: The fixture authors exactly this many questions; the assertion still reads
//: the threshold from the API instead of trusting this constant.
const ROUNDS = 3;

let F: Fixture;

test.describe.configure({ mode: "serial" });

test.beforeAll(async ({ playwright }) => {
  test.skip(API_SKIP, "E2E_LIVE_API unset: live suite is opt-in");
  const probe = await playwright.request.newContext({ baseURL: API });
  const status = await probe.get("/api/auth/status");
  await probe.dispose();
  expect(status.status(), `backend at ${API} is not reachable`).toBe(200);
  F = runFixture(SUITE, "tests.e2e_fixtures.mastery_progression_fixture", [
    "seed",
  ]) as unknown as Fixture;
  test.info().annotations.push({
    type: "fixture",
    description: `progression fixture seeded in ${resolveHome(SUITE)}`,
  });
});

async function loginPage(page: Page, username = F.learner_a.username): Promise<void> {
  await loginThroughForm(page, WEB, username, F.learner_a.password);
}

/** Open the visual the way a learner does, from the adaptive surface. */
async function openVisual(page: Page): Promise<void> {
  await page.goto(`${WEB}/adaptive`, { waitUntil: "domcontentloaded" });
  const card = page.locator(
    '[data-testid="course-objective-card"][data-objective-id="o_multi_map"]',
  );
  await expect(card).toBeVisible({ timeout: 30_000 });
  await card.getByTestId("open-visual-tutor").click();
  await page.waitForURL((url) => url.pathname === "/tutor");
  await expect(page.getByTestId("generate-objective-visual")).toBeEnabled({ timeout: 30_000 });
  await page.getByTestId("generate-objective-visual").click();
  await expect(page.locator('[data-testid="objective-visual"]')).toBeVisible({ timeout: 30_000 });
}

async function readProgress(page: Page): Promise<any> {
  const response = await page.request.get(
    `${WEB}/api/mastery-paths/progress/${encodeURIComponent(F.path_id)}`,
  );
  expect(response.status()).toBe(200);
  return response.json();
}

async function readMap(page: Page): Promise<any> {
  const response = await page.request.get(
    `${WEB}/api/mastery-paths/progress/${encodeURIComponent(F.path_id)}/map`,
  );
  expect(response.status()).toBe(200);
  return response.json();
}

/** Choose the option whose body is one of this objective's authored correct bodies. */
async function chooseCorrectBody(page: Page): Promise<string> {
  const labels = await page.locator("label").allInnerTexts();
  const candidates = F.objectives.photosynthesis.items.map((item) => item.correct_body);
  const body = candidates.find((candidate) =>
    labels.some((label) => label.includes(candidate)),
  );
  expect(body, "the presented question is one of the seeded questions").toBeTruthy();
  await page.locator("label", { hasText: body as string }).locator('input[type="radio"]').check();
  return body as string;
}

test("P1: graded answers clear the mastery gate and the path advances", async ({ page }) => {
  test.skip(WEB_SKIP);
  test.setTimeout(420_000);
  await page.setViewportSize({ width: 1440, height: 900 });
  await loginPage(page);

  // Scenario A baseline: the fixture seeds no mastery and no attempts, so any
  // mastery observed later was produced by this journey's submissions.
  const initial = await readProgress(page);
  const photoId = F.objectives.photosynthesis.knowledge_point_id;
  expect(initial.mastery_levels?.[photoId] ?? 0).toBe(0);
  expect(initial.quiz_attempts?.length ?? 0).toBe(0);

  const readings: number[] = [];
  for (let round = 1; round <= ROUNDS; round += 1) {
    await openVisual(page);
    const node = page
      .locator(`[data-testid="visual-node"][data-node-id="${F.objectives.photosynthesis.concept_id}"] button`)
      .first();
    await expect(node, "the photosynthesis node renders").toBeVisible({ timeout: 30_000 });
    await node.click();
    const practice = page.locator('[data-testid="practice-concept"]');
    await expect(practice).toBeVisible({ timeout: 30_000 });
    await practice.click();
    await expect(page.locator('input[type="radio"]').first()).toBeVisible({ timeout: 30_000 });
    const chosen = await chooseCorrectBody(page);

    const [answer] = await Promise.all([
      page.waitForResponse(
        (candidate) => /\/practice\/sessions\/.+\/answer/.test(String(candidate.url())),
        { timeout: 40_000 },
      ),
      page.locator('[data-testid="practice-submit"]').click(),
    ]);
    expect(answer.status(), `round ${round} grading status`).toBe(200);
    const body = await answer.json();
    expect(body?.feedback?.outcome).toBe("correct");
    const feedback = page.locator('section[role="status"]').first();
    await expect(feedback).toBeVisible({ timeout: 20_000 });
    await expect(feedback.getByRole("heading", { name: /Correct/i })).toBeVisible();

    const state = await readProgress(page);
    const persisted = Number(state.mastery_levels?.[photoId] ?? 0);
    readings.push(persisted);
    // The value the learner was shown is the value that was persisted.
    expect(persisted).toBeCloseTo(Number(body.feedback.mastery.value), 6);
    expect(state.quiz_attempts?.length ?? 0).toBe(round);
    console.log(
      `ROUND ${round}: body=${JSON.stringify(chosen)} mastery=${persisted} ` +
        `attempts=${state.quiz_attempts?.length ?? 0}`,
    );
  }

  const map = await readMap(page);
  const rows = (map?.map?.modules ?? []).flatMap((module: any) => module.knowledge_points ?? []);
  const photo = rows.find((kp: any) => kp.id === photoId);
  expect(photo, "the graded objective appears on the map").toBeTruthy();
  // The map row reports the gate inside its evidence summary; the top level
  // "threshold" is only present on some projections.
  const threshold = Number(photo.evidence_summary?.threshold ?? photo.threshold);
  expect(Number.isFinite(threshold), `a numeric threshold, got ${threshold}`).toBe(true);
  expect(threshold).toBeGreaterThan(0);
  console.log(
    `GATE: mastery=${photo.mastery} threshold=${threshold} status=${photo.status}`,
  );
  expect(readings.at(-1)).toBeGreaterThanOrEqual(threshold);
  expect(photo.status).toBe("mastered");

  // The canonical path-scoped decision now leaves the mastered objective.
  const next = map?.next;
  expect(next, "the path still reports a next objective").toBeTruthy();
  console.log("NEXT AFTER MASTERY:", JSON.stringify(next));
  expect(String(next.knowledge_point_id)).toBe(
    F.objectives.chlorophyll.knowledge_point_id,
  );
  expect(String(next.knowledge_point_id)).not.toBe(photoId);
  const nextRow = rows.find((kp: any) => kp.id === next.knowledge_point_id);
  expect(nextRow, "the next objective belongs to this path").toBeTruthy();
  expect(nextRow.status).not.toBe("mastered");

  // History is preserved, and the scheduler only ever scheduled the objectives
  // that were actually submitted.
  const final = await readProgress(page);
  expect(final.quiz_attempts?.length ?? 0).toBe(ROUNDS);
  const scheduled = Object.keys(final.repetition_states ?? {});
  expect(scheduled.every((id) => [photoId, F.objectives.chlorophyll.knowledge_point_id].includes(id))).toBe(true);
  if (scheduled.length > 0) {
    for (const id of scheduled) {
      expect(Number(final.repetition_states[id].next_review_at ?? 0)).toBeGreaterThan(0);
    }
  }
  console.log(
    `SRS: scheduled=${JSON.stringify(scheduled)} queue=${(final.review_queue ?? []).length}`,
  );

  await page.screenshot({
    path: path.join(EVIDENCE, "desktop-1440-mastery-gate-cleared.png"),
    fullPage: true,
  });
});

test("P2: reload keeps the advanced decision and the attempt history", async ({ page }) => {
  test.skip(WEB_SKIP);
  test.setTimeout(180_000);
  await page.setViewportSize({ width: 1440, height: 900 });
  await loginPage(page);

  const first = await readMap(page);
  const firstProgress = await readProgress(page);
  const nextId = String(first?.next?.knowledge_point_id ?? "");
  expect(nextId).toBe(F.objectives.chlorophyll.knowledge_point_id);

  await page.goto(`${WEB}/adaptive`, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(3000);
  await page.reload({ waitUntil: "domcontentloaded" });
  await page.waitForTimeout(3000);

  const second = await readMap(page);
  const secondProgress = await readProgress(page);
  expect(String(second?.next?.knowledge_point_id ?? "")).toBe(nextId);
  expect(JSON.stringify(second.map?.modules ?? [])).toBe(JSON.stringify(first.map?.modules ?? []));
  expect(secondProgress.quiz_attempts?.length ?? 0).toBe(firstProgress.quiz_attempts?.length ?? 0);
  expect(JSON.stringify(secondProgress.mastery_levels ?? {})).toBe(
    JSON.stringify(firstProgress.mastery_levels ?? {}),
  );
});

test("P3: another learner cannot read or grade the progression path", async ({ playwright }) => {
  test.skip(API_SKIP);
  const b = await playwright.request.newContext({ baseURL: API });
  const login = await b.post("/api/auth/login", {
    data: { username: F.learner_b.username, password: F.learner_a.password },
  });
  expect(login.status()).toBe(200);

  const map = await b.get(
    `/api/mastery-paths/progress/${encodeURIComponent(F.path_id)}/map`,
  );
  const text = await map.text();
  if (map.status() === 200) {
    const body = JSON.parse(text);
    expect(body?.map?.counts?.total ?? 0).toBe(0);
  } else {
    expect([403, 404]).toContain(map.status());
  }
  expect(text).not.toContain(F.objectives.photosynthesis.knowledge_point_id);

  const start = await b.post("/api/tutor/practice/start", {
    data: {
      course_id: F.course_id,
      revision_id: String(F.revision),
      objective_id: "o_multi_map",
      visual_element_id: F.objectives.photosynthesis.concept_id,
      visual_element_type: "concept",
    },
  });
  expect([403, 404]).toContain(start.status());

  // The map route materialises an empty shell in the caller's own scope — the
  // documented behaviour S13 observes too. The shell may carry the path id, but
  // never the owner's objectives, attempts or mastery.
  const progressB = await b.get(
    `/api/mastery-paths/progress/${encodeURIComponent(F.path_id)}`,
  );
  if (progressB.status() === 200) {
    const body = await progressB.json();
    expect(body.modules ?? []).toEqual([]);
    expect(body.mastery_levels ?? {}).toEqual({});
    expect(body.quiz_attempts ?? []).toEqual([]);
  } else {
    expect([403, 404]).toContain(progressB.status());
  }

  const snapshotB = runFixture(SUITE, "tests.e2e_fixtures.mastery_progression_fixture", [
    "snapshot",
    "--username",
    F.learner_b.username,
  ]);
  const shell = snapshotB.paths?.[F.path_id];
  if (shell) {
    expect(shell.modules ?? []).toEqual([]);
    expect(shell.quiz_attempts ?? []).toEqual([]);
    expect(shell.mastery_levels ?? {}).toEqual({});
  }
  await b.dispose();
});
