/**
 * Live acceptance for Visual Tutor -> Guided Practice (Phase 4.25.2).
 *
 * Runs against a real FastAPI backend and a real Next.js frontend, seeded by
 * ``tests/e2e_fixtures/tutor_practice_fixture.py`` into an isolated
 * ``DEEPTUTOR_HOME``. Nothing is mocked: the practice questions come from the
 * learner's own published practice items, and grading runs through the product's
 * single ``grade_interaction`` path.
 *
 *   DEEPTUTOR_HOME=<runtime home> \
 *   E2E_LIVE_API=http://127.0.0.1:8130 \
 *   E2E_LIVE_WEB=http://localhost:3000 \
 *   npx playwright test --project=live-e2e tests/e2e-live/tutor-practice.live.ts
 */
import path from "node:path";

import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

import {
  REPO_ROOT,
  loginThroughForm,
  resolveHome,
  runFixture as runFixtureCommand,
} from "./runtime";

const API = process.env.E2E_LIVE_API || "";
const WEB = process.env.E2E_LIVE_WEB || "";
const API_SKIP = !API;
const WEB_SKIP = !WEB;

const EVIDENCE_DIR = path.join(REPO_ROOT, "docs-for-user", "e2e-evidence");

//: Keys that must never appear before grading.
const FORBIDDEN = [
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

interface Fixture {
  learner_a: { username: string; password: string };
  learner_b: { username: string; password: string };
  course_c: string;
  revision: number;
  objective_map_id: string;
  objective_flow_id: string;
  path_id: string;
  concept_id: string;
  concept_name: string;
  other_concept_id: string;
  entity_name: string;
  step_name: string;
  correct_body: Record<string, string>;
}

function runFixture(
  command: "seed" | "snapshot" | "clear_interactions",
  username?: string,
): Record<string, any> {
  const args: string[] = [command];
  if (command === "snapshot") args.push("--username", username ?? "");
  return runFixtureCommand("tutor-practice", "tests.e2e_fixtures.tutor_practice_fixture", args);
}

function forbiddenKeys(value: unknown, found: string[] = []): string[] {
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

let F: Fixture;

test.describe.configure({ mode: "serial" });

test.beforeAll(async ({ playwright }) => {
  test.skip(API_SKIP, "E2E_LIVE_API unset: live suite is opt-in");
  const probe = await playwright.request.newContext({ baseURL: API });
  const status = await probe.get("/api/auth/status");
  await probe.dispose();
  expect(status.status(), `backend at ${API} is not reachable`).toBe(200);
  F = runFixture("seed") as unknown as Fixture;
  test.info().annotations.push({
    type: "fixture",
    description: `practice fixture seeded in ${resolveHome("tutor-practice")}`,
  });
});

async function loginApi(ctx: APIRequestContext, username: string): Promise<void> {
  const response = await ctx.post("/api/auth/login", {
    data: { username, password: F.learner_a.password },
  });
  expect(response.status(), `login for ${username}`).toBe(200);
  const state = await ctx.storageState();
  expect(state.cookies.length, `session cookie for ${username}`).toBeGreaterThan(0);
}

async function loginPage(page: Page, username: string): Promise<void> {
  await loginThroughForm(page, WEB, username, F.learner_a.password);
}

async function openTutor(page: Page, objectiveId: string): Promise<void> {
  await page.goto(`${WEB}/adaptive`);
  const card = page.locator(
    `[data-testid="course-objective-card"][data-objective-id="${objectiveId}"]`,
  );
  await expect(card).toBeVisible({ timeout: 30_000 });
  await card.getByTestId("open-visual-tutor").click();
  await page.waitForURL((url) => url.pathname === "/tutor");
  await expect(page.getByTestId("objective-text")).toBeVisible({ timeout: 30_000 });
}

async function generateVisual(page: Page) {
  await expect(page.getByTestId("generate-objective-visual")).toBeEnabled({ timeout: 20_000 });
  const [response] = await Promise.all([
    page.waitForResponse(
      (candidate) =>
        candidate.url().includes("/api/tutor/visual") &&
        candidate.request().method() === "POST",
    ),
    page.getByTestId("generate-objective-visual").click(),
  ]);
  return (await response.json()) as { visual: Record<string, any> };
}

interface Started {
  status: number | null;
  body: any;
  requestBody: any;
}

/** Click a practice trigger and capture the real start response. */
async function startPractice(page: Page, trigger: () => Promise<void>): Promise<Started> {
  const [response] = await Promise.all([
    page.waitForResponse(
      (candidate) =>
        candidate.url().includes("/api/tutor/practice/start") &&
        candidate.request().method() === "POST",
    ),
    trigger(),
  ]);
  return {
    status: response.status(),
    body: await response.json().catch(() => null),
    requestBody: JSON.parse(response.request().postData() || "{}"),
  };
}

function submitButton(page: Page) {
  return page.getByRole("button", { name: /Submit answer/ });
}

function bodyFor(name: string): string {
  const body = F.correct_body[name];
  expect(body, `fixture has a correct body for ${name}`).toBeTruthy();
  return body;
}

async function chooseBody(page: Page, body: string): Promise<void> {
  await page
    .locator('input[type="radio"]')
    .filter({ has: undefined })
    .first()
    .waitFor({ state: "visible", timeout: 20_000 });
  const option = page.locator("label", { hasText: body });
  await expect(option, `an option with body ${body}`).toBeVisible();
  await option.locator('input[type="radio"]').check();
}

// ==== Journey A: concept map ===============================================

test("A: concept map -> practice -> correct answer is server-confirmed", async ({ page }) => {
  test.skip(WEB_SKIP);
  await page.setViewportSize({ width: 1440, height: 900 });
  await loginPage(page, F.learner_a.username);
  await openTutor(page, F.objective_map_id);
  const { visual } = await generateVisual(page);
  expect(visual.visual_type).toBe("concept_map");

  // Pick the node by its position in the authoritative payload, so the clicked
  // element and the expected concept are the same node by construction.
  const nodes = visual.nodes as Array<{ id: string; label: string }>;
  const index = nodes.findIndex((entry) => entry.label === F.concept_name);
  expect(index, `the payload contains ${F.concept_name}`).toBeGreaterThanOrEqual(0);
  expect(nodes[index].id).toBe(F.concept_id);
  // The node carries the authoritative concept id, so select it by id rather
  // than by layout order, then prove the panel shows that concept.
  const node = page
    .locator(`[data-testid="visual-node"][data-node-id="${F.concept_id}"] button`)
    .first();
  await expect(node, `the node for ${F.concept_id}`).toBeVisible();
  await node.click();
  const detail = page.getByTestId("concept-detail-panel");
  await expect(detail).toBeVisible();
  await expect(detail).toContainText(F.concept_name);

  const started = await startPractice(page, async () => {
    await page.getByRole("button", { name: /Practice this concept/ }).click();
  });

  expect(started.status, JSON.stringify(started.body)).toBe(200);
  // The browser must ask for the element the learner selected, not another one.
  expect(started.requestBody.visual_element_id, JSON.stringify(started.requestBody)).toBe(
    F.concept_id,
  );
  expect(started.requestBody.visual_element_type).toBe("concept");
  const session = started.body.session;
  expect(session, "the element resolves to a practice session").toBeTruthy();
  expect(session.objective.name).toBe(F.concept_name);
  expect(session.path_id).toBe(F.path_id);

  // No answer key on the wire, and no graded feedback in the DOM.
  expect(forbiddenKeys(started.body), "no answer key in /practice/start").toEqual([]);
  await expect(page.locator("#guided-practice-heading")).toBeVisible();
  const domBefore = await page.locator("body").innerText();
  // Option bodies are choices, so the correct body is legitimately present.
  // What must not be present before grading is the explanation (the answer
  // key) or any scored feedback block.
  expect(domBefore).not.toContain("Light is captured by chlorophyll and fixed as sugar.");
  expect(domBefore).not.toContain("Correct answer");
  expect(domBefore).not.toContain("Why");
  expect(await page.locator('[role="status"]').count()).toBe(0);
  // Exactly the three authored choices are offered, nothing more.
  expect(await page.locator('input[type="radio"]').count()).toBe(3);

  const correctBody = bodyFor(F.concept_name);
  await chooseBody(page, correctBody);
  await submitButton(page).click();

  const feedback = page.locator('[role="status"]');
  await expect(feedback).toBeVisible({ timeout: 20_000 });
  await expect(feedback).toContainText(/Correct/i);
  await expect(page.getByText(correctBody).first()).toBeVisible();
  // The correct result is immutable: the submit control is gone.
  await expect(submitButton(page)).toHaveCount(0);

  const submitted = feedback;
  await expect(submitted).toContainText(/Continue|retry/i);
  await page.screenshot({
    path: path.join(EVIDENCE_DIR, "phase4252-concept-correct-1440.png"),
    fullPage: true,
  });

  test.info().annotations.push({
    type: "journey",
    description: `concept ${F.concept_id} -> ${session.path_id}/${session.objective.name} correct`,
  });
});

test("A2: concept map -> incorect answer shows the committed correct answer", async ({ page }) => {
  test.skip(WEB_SKIP);
  await page.setViewportSize({ width: 1440, height: 900 });
  await loginPage(page, F.learner_a.username);
  await openTutor(page, F.objective_map_id);
  await generateVisual(page);
  const node = page
    .locator(`[data-testid="visual-node"][data-node-id="${F.concept_id}"] button`)
    .first();
  await expect(node).toBeVisible();
  await node.click();
  const started = await startPractice(page, async () => {
    await page.getByRole("button", { name: /Practice this concept/ }).click();
  });
  expect(started.status).toBe(200);
  const correctBody = bodyFor(F.concept_name);
  const options = await page.locator('label input[type="radio"]').evaluateAll((nodes) =>
    nodes.map((node) => (node as HTMLInputElement).value),
  );
  const labels = await page.locator("label").allInnerTexts();
  const wrong = labels
    .map((text) => text.split(".").slice(1).join(".").trim())
    .find((text) => text && text !== correctBody);
  expect(wrong, "an incorrect option exists").toBeTruthy();
  await page.locator("label", { hasText: wrong as string }).locator('input[type="radio"]').check();
  await submitButton(page).click();
  const feedback = page.locator('[role="status"]');
  await expect(feedback).toBeVisible({ timeout: 20_000 });
  await expect(feedback).toContainText(/Not quite|Incorrect/i);
  await expect(feedback).toContainText("Correct answer");
  await expect(feedback).toContainText(correctBody);
  await page.screenshot({
    path: path.join(EVIDENCE_DIR, "phase4252-concept-incorrect-1440.png"),
    fullPage: true,
  });
  expect(options.length).toBeGreaterThanOrEqual(2);
});

// ==== Journey B: process flow ==============================================

test("B: process flow step -> practice resolves the authoritative step", async ({ page }) => {
  test.skip(WEB_SKIP);
  await page.setViewportSize({ width: 1440, height: 900 });
  await loginPage(page, F.learner_a.username);
  await openTutor(page, F.objective_flow_id);
  await page.getByRole("menuitemradio", { name: "Process flow" }).click();
  const { visual } = await generateVisual(page);
  expect(visual.visual_type).toBe("process_flow");
  expect(visual.steps[0]).toBe(F.step_name);

  await page.getByTestId("process-step").first().locator("button").click();
  const started = await startPractice(page, async () => {
    await page.getByRole("button", { name: /Practice this step/ }).click();
  });
  expect(started.status, JSON.stringify(started.body)).toBe(200);
  const session = started.body.session;
  expect(session).toBeTruthy();
  // The step's identity is the lesson label, and it maps to that Knowledge Point.
  expect(session.objective.name).toBe(F.step_name);
  expect(forbiddenKeys(started.body)).toEqual([]);

  await chooseBody(page, bodyFor(F.step_name));
  await submitButton(page).click();
  const feedback = page.locator('[role="status"]');
  await expect(feedback).toBeVisible({ timeout: 20_000 });
  await expect(feedback).toContainText(/Correct/i);
  await page.screenshot({
    path: path.join(EVIDENCE_DIR, "phase4252-step-correct-1440.png"),
    fullPage: true,
  });
  test.info().annotations.push({
    type: "journey",
    description: `step "${F.step_name}" -> ${session.objective.name} in ${F.path_id}`,
  });
});

// ==== Journey C + security: element resolution =============================

test("C: comparison entity resolves or fails closed, never guesses", async ({ playwright }) => {
  test.skip(API_SKIP);
  const ctx = await playwright.request.newContext({ baseURL: API });
  await loginApi(ctx, F.learner_a.username);
  const start = (elementId: string, elementType: string, objectiveId = F.objective_map_id) =>
    ctx.post("/api/tutor/practice/start", {
      data: {
        course_id: F.course_c,
        revision_id: String(F.revision),
        objective_id: objectiveId,
        visual_element_id: elementId,
        visual_element_type: elementType,
      },
    });

  const entity = await start(F.other_concept_id, "entity");
  expect([200, 409], `entity status ${entity.status()}`).toContain(entity.status());
  if (entity.status() === 200) {
    const session = (await entity.json()).session;
    expect(session.objective.name).toBe(F.entity_name);
    expect(forbiddenKeys(await entity.json())).toEqual([]);
  } else {
    await expect(entity.json()).resolves.toHaveProperty("detail");
  }

  // Client text is never an identity.
  const forgedEntity = await start("c_not_a_real_concept", "entity");
  expect(forgedEntity.status()).toBe(404);
  const forgedStep = await start("Not a step in this lesson", "step", F.objective_flow_id);
  expect(forgedStep.status()).toBe(404);
  const otherObjectiveConcept = await start(F.other_concept_id, "concept", F.objective_flow_id);
  expect([404, 409]).toContain(otherObjectiveConcept.status());
  const badType = await start(F.concept_id, "concept_map");
  expect(badType.status()).toBe(422);
  await ctx.dispose();
});

// ==== Journey D: read-only boundary ========================================

test("D: browsing and opening practice mutates no learning state", async ({ page }) => {
  test.skip(WEB_SKIP);
  // Abandon any pre-existing active interaction so this journey starts clean.
  // Previous journeys may leave an unfinished interaction that would trigger
  // pending_elsewhere and block the start.
  runFixture("clear_interactions");
  const before = runFixture("snapshot", F.learner_a.username);
  await page.setViewportSize({ width: 1440, height: 900 });
  await loginPage(page, F.learner_a.username);
  await openTutor(page, F.objective_map_id);
  await generateVisual(page);
  const first = page.getByTestId("visual-node").first().locator("button");
  await first.click();
  await expect(page.getByTestId("concept-detail-panel")).toBeVisible();
  // Select and deselect a second element, then open practice without grading.
  const second = page.getByTestId("visual-node").nth(1).locator("button");
  await second.click();
  await expect(page.getByTestId("concept-detail-panel")).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByTestId("visual-node").first().locator("button").click();
  await page.getByRole("button", { name: /Practice this/ }).click();
  await expect(page.locator("#guided-practice-heading")).toBeVisible({ timeout: 20_000 });
  await page.getByRole("button", { name: /Back to visual/ }).first().click();

  const after = runFixture("snapshot", F.learner_a.username);
  const stateOf = (snap: Record<string, any>) => snap.paths[F.path_id];
  const beforeState = stateOf(before);
  const afterState = stateOf(after);
  for (const field of [
    "quiz_attempts",
    "mastery_levels",
    "repetition_states",
    "learning_evidence",
  ]) {
    expect(afterState[field], `${field} unchanged by browsing`).toEqual(beforeState[field]);
  }
});

// ==== Journey E: cross-user security =======================================

test("E: learner B cannot read or grade learner A's practice", async ({ playwright }) => {
  test.skip(API_SKIP);
  const a = await playwright.request.newContext({ baseURL: API });
  const b = await playwright.request.newContext({ baseURL: API });
  await loginApi(a, F.learner_a.username);
  await loginApi(b, F.learner_b.username);

  const started = await a.post("/api/tutor/practice/start", {
    data: {
      course_id: F.course_c,
      revision_id: String(F.revision),
      objective_id: F.objective_map_id,
      visual_element_id: F.concept_id,
      visual_element_type: "concept",
    },
  });
  expect(started.status()).toBe(200);
  const session = (await started.json()).session;

  const foreignCourse = await b.post("/api/tutor/practice/start", {
    data: {
      course_id: F.course_c,
      revision_id: String(F.revision),
      objective_id: F.objective_map_id,
      visual_element_id: F.concept_id,
      visual_element_type: "concept",
    },
  });
  expect([403, 404], "foreign course is denied").toContain(foreignCourse.status());

  const foreignContext = await b.post("/api/tutor/context", {
    data: { course_id: F.course_c, revision_id: String(F.revision) },
  });
  expect([403, 404]).toContain(foreignContext.status());

  const foreignAnswer = await b.post(
    `/api/mastery-paths/practice/sessions/${encodeURIComponent(session.path_id)}/${encodeURIComponent(session.session_id)}/answer`,
    { data: { answer: "A" } },
  );
  expect([403, 404], "foreign session answer is denied").toContain(foreignAnswer.status());

  const bSnapshot = runFixture("snapshot", F.learner_b.username);
  expect(Object.keys(bSnapshot.paths)).not.toContain(F.path_id);

  // The owner's session is untouched by the rejected attempt.
  const own = await a.get(
    `/api/mastery-paths/practice/sessions/${encodeURIComponent(session.path_id)}/${encodeURIComponent(session.session_id)}`,
  );
  expect(own.status()).toBe(200);
  expect((await own.json()).feedback ?? null).toBeNull();
  await a.dispose();
  await b.dispose();
});

// ==== Journey F: duplicate, conflicting, recovery ==========================

test("F: duplicate and conflicting submissions keep one immutable result", async ({
  playwright,
}) => {
  test.skip(API_SKIP);
  // Abandon any pre-existing active interaction so this journey starts clean.
  runFixture("clear_interactions");
  const ctx = await playwright.request.newContext({ baseURL: API });
  await loginApi(ctx, F.learner_a.username);
  const start = await ctx.post("/api/tutor/practice/start", {
    data: {
      course_id: F.course_c,
      revision_id: String(F.revision),
      objective_id: F.objective_map_id,
      visual_element_id: F.other_concept_id,
      visual_element_type: "concept",
    },
  });
  expect(start.status()).toBe(200);
  const session = (await start.json()).session;
  const url = `/api/mastery-paths/practice/sessions/${encodeURIComponent(session.path_id)}/${encodeURIComponent(session.session_id)}/answer`;

  const first = await ctx.post(url, { data: { answer: "A" } });
  expect(first.status()).toBe(200);
  const firstBody = await first.json();
  const attempts = firstBody.feedback.mastery.attempts;

  const duplicate = await ctx.post(url, { data: { answer: "A" } });
  expect(duplicate.status()).toBe(200);
  const duplicateBody = await duplicate.json();
  expect(duplicateBody.feedback.mastery.attempts).toBe(attempts);
  expect(duplicateBody.feedback.learner_label).toBe(firstBody.feedback.learner_label);

  const conflicting = await ctx.post(url, { data: { answer: "B" } });
  expect([200, 409]).toContain(conflicting.status());
  if (conflicting.status() === 200) {
    const conflictingBody = await conflicting.json();
    expect(conflictingBody.feedback.learner_label).toBe(firstBody.feedback.learner_label);
    expect(conflictingBody.feedback.outcome).toBe(firstBody.feedback.outcome);
    expect(conflictingBody.feedback.mastery.attempts).toBe(attempts);
  }

  const snapshot = runFixture("snapshot", F.learner_a.username);
  const state = snapshot.paths[F.path_id];
  const graded = state.quiz_attempts.filter(
    (attempt: any) => attempt.question_id === firstBody.question.question_id,
  );
  expect(graded.length, "exactly one graded attempt for this question").toBe(1);

  // Survives reopening the store (the fixture opens its own connection).
  const reopened = runFixture("snapshot", F.learner_a.username);
  expect(reopened.paths[F.path_id].quiz_attempts).toEqual(state.quiz_attempts);
  await ctx.dispose();
});

// ==== Responsive and RTL ===================================================

test("responsive 390 and RTL fa-IR: practice journey stays usable", async ({ page }) => {
  test.skip(WEB_SKIP);
  runFixture("clear_interactions");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.addInitScript(() => {
    window.localStorage.setItem("deeptutor-language", "fa-IR");
  });
  await loginPage(page, F.learner_a.username);
  await openTutor(page, F.objective_map_id);
  const direction = await page.evaluate(() => document.documentElement.getAttribute("dir"));
  expect(direction).toBe("rtl");
  await generateVisual(page);
  await page.getByTestId("visual-node").first().locator("button").click();
  // The practice button label is localized; match English, German, or Persian.
  await page.getByRole("button", { name: /Practice|üb|تمرین/ }).click();
  await expect(page.locator("#guided-practice-heading")).toBeVisible({ timeout: 20_000 });

  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - window.innerWidth,
  );
  expect(overflow, "no horizontal overflow at 390px RTL").toBeLessThanOrEqual(1);
  await expect(page.getByRole("button", { name: /Submit|ثبت|abgeben/ })).toBeVisible();
  await page.screenshot({
    path: path.join(EVIDENCE_DIR, "phase4252-practice-rtl-fa-390.png"),
    fullPage: true,
  });
});

test("desktop de-AT: practice journey renders without overflow", async ({ page }) => {
  test.skip(WEB_SKIP);
  runFixture("clear_interactions");
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.addInitScript(() => {
    window.localStorage.setItem("deeptutor-language", "de-AT");
  });
  await loginPage(page, F.learner_a.username);
  await openTutor(page, F.objective_map_id);
  await generateVisual(page);
  await page.getByTestId("visual-node").first().locator("button").click();
  // The practice button label is localized; match English, German, or Persian.
  await page.getByRole("button", { name: /Practice|üb|تمرین/ }).click();
  await expect(page.locator("#guided-practice-heading")).toBeVisible({ timeout: 20_000 });
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - window.innerWidth,
  );
  expect(overflow).toBeLessThanOrEqual(1);
  await page.screenshot({
    path: path.join(EVIDENCE_DIR, "phase4252-practice-de-AT-1440.png"),
    fullPage: true,
  });
});
