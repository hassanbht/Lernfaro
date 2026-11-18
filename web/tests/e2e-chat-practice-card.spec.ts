/**
 * Phase 4.43.6 — persisted Chat Practice card: browser proof.
 *
 * Runs against the repository's shared live runner, which owns an isolated
 * `DEEPTUTOR_HOME`, a real FastAPI backend and a prebuilt production Next.js
 * frontend (`scripts/e2e/run_live_acceptance.sh chat-practice`). Nothing is
 * mocked: the account, course, learning path and practice item are seeded into
 * that home and every learner action goes through the rendered controls.
 *
 *   E2E_LIVE_API=http://127.0.0.1:8331 E2E_LIVE_WEB=http://127.0.0.1:3331 \
 *   npx playwright test --config=playwright.chat-practice.config.ts \
 *     tests/e2e-chat-practice-card.spec.ts
 *
 * Journey:
 *   1. Sign in through the form.
 *   2. Open course-aware chat `/chat?course=&concept=` (entry hints only); the
 *      server establishes/attaches the card and the route becomes
 *      `/chat/{sessionId}` — the id comes from the attach response.
 *   3. The card is one `course_practice` MessageSegment inside the timeline,
 *      carrying the server's course/concept/revision/item/path references.
 *   4. Explicit Start -> canonical `/practice/start`.
 *   5. Real radio selection + explicit Submit -> canonical answer route.
 *   6. Reload restores the same card identity and graded state, with no
 *      duplicate card, event, assessment or SRS review.
 */
import { expect, test } from "@playwright/test";

import {
  WEB,
  completePractice,
  login,
  openCourseChat,
  pathState,
  seedFixture,
  snapshotLearner,
  type Fixture,
} from "./chat-practice-harness";

test.describe.configure({ mode: "serial" });
test.setTimeout(180_000);

let F: Fixture;
let gradedSessionId = "";
let gradedCardId = "";

test.beforeAll(async ({ playwright }) => {
  test.skip(!process.env.E2E_LIVE_API, "E2E_LIVE_API unset: the live suite is opt-in");
  const probe = await playwright.request.newContext({ baseURL: process.env.E2E_LIVE_API });
  const status = await probe.get("/api/auth/status");
  await probe.dispose();
  expect(status.status(), "the shared runner's backend answers").toBe(200);
  F = seedFixture();
  expect(F.learner.username, "the fixture provisions its own adult learner").toBeTruthy();
});

test("A: attach -> timeline -> start -> submit -> reload restores one card", async ({ page }) => {
  const pageErrors: string[] = [];
  const consoleErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(String(error)));
  page.on("console", (message) => {
    if (message.type() === "error") consoleErrors.push(message.text());
  });
  const attachRequests: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/chat-card/attach")) attachRequests.push(request.method());
  });

  await page.setViewportSize({ width: 1440, height: 900 });

  // 1. Login (fresh browser, no inherited storage state).
  await login(page, F.learner.username, F.learner.password);

  // 2. Course-aware chat -> server session. The session id is the server's.
  const opened = await openCourseChat(page, F.primary);
  expect(opened.attachStatus).toBe(200);
  gradedSessionId = opened.sessionId;
  console.log("SESSION:", opened.sessionId, "URL:", new URL(page.url()).pathname);

  // 3. Exactly one server-originated card inside the timeline, carrying the
  //    authoritative references (a page-level sibling mount would be a second).
  const cards = page.locator('[data-testid="chat-practice-card"]');
  await expect(cards).toHaveCount(1, { timeout: 30_000 });
  const card = cards.first();
  await expect(card).toBeVisible();
  expect(await card.getAttribute("data-card-id")).toBe(opened.attachBody.card_id);
  expect(await card.getAttribute("data-course-id")).toBe(F.primary.course_id);
  expect(await card.getAttribute("data-concept-id")).toBe(F.primary.concept_id);
  expect(await card.getAttribute("data-course-revision")).toBe(String(F.primary.course_revision));
  expect(await card.getAttribute("data-practice-item-id")).toBe(F.primary.item_id);
  expect(await card.getAttribute("data-learning-path-id")).toBe(F.primary.learning_path_id);
  expect(await card.getAttribute("data-objective-id")).toBe(F.primary.objective_id);

  // The attach is idempotent: asking again returns the same identity without
  // appending a second card event, so the timeline has exactly one.
  const reattach = await page.request.post(`${WEB}/api/tutor/practice/chat-card/attach`, {
    data: {
      session_id: opened.sessionId,
      course_id: F.primary.course_id,
      concept_id: F.primary.concept_id,
    },
  });
  expect(reattach.status()).toBe(200);
  const reattached = (await reattach.json()) as Record<string, any>;
  expect(reattached.created).toBe(false);
  expect(reattached.card_id).toBe(opened.attachBody.card_id);
  await expect(cards).toHaveCount(1);

  // 4-5. Explicit Start, real selection, explicit Submit.
  const completion = await completePractice(page, F.primary);
  expect(completion.cardId).toBe(opened.attachBody.card_id);
  gradedCardId = completion.cardId;
  console.log("COMPLETION:", JSON.stringify(completion));

  // Canonical grading result, read back with the browser's own cookies.
  const graded = await page.request.post(`${WEB}/api/tutor/practice/chat-card`, {
    data: { course_id: F.primary.course_id, concept_id: F.primary.concept_id },
  });
  expect(graded.status()).toBe(200);
  const gradedBody = (await graded.json()) as Record<string, any>;
  expect(gradedBody.session.status).toBe("graded");
  expect(gradedBody.session.feedback.outcome).toBe("correct");
  expect(gradedBody.session.path_id).toBe(F.primary.learning_path_id);
  expect(gradedBody.session.feedback.mastery.attempts).toBeGreaterThanOrEqual(1);
  expect(gradedBody.session.feedback.review.next_review_at).toBeGreaterThan(0);

  // The authoritative result is what the learner sees.
  const result = page.getByTestId("chat-practice-result");
  await expect(result).toBeVisible();
  await expect(result).toContainText("Correct");
  await expect(result).toContainText("Mastery");
  await expect(page.getByTestId("chat-practice-submit")).toHaveCount(0);

  // Persisted assessment history, mastery and SRS scheduling on the path.
  const state = pathState(snapshotLearner(F.learner.username), F.primary.learning_path_id);
  const questionId = String(gradedBody.session.question.question_id);
  const attempts = (state.quiz_attempts as any[]).filter(
    (attempt) => attempt.question_id === questionId,
  );
  expect(attempts, "exactly one graded attempt for this question").toHaveLength(1);
  expect(attempts[0].is_correct).toBe(true);
  expect(state.mastery_levels[F.primary.knowledge_point_id]).toBeGreaterThan(0);
  expect(state.repetition_states[F.primary.knowledge_point_id].review_count).toBeGreaterThanOrEqual(
    1,
  );

  // 6. Reload the same conversation: the card comes from the persisted
  //    timeline (the entry hints were consumed), with the same identity.
  attachRequests.length = 0;
  await page.reload({ waitUntil: "domcontentloaded" });
  await page.waitForURL((url) => url.pathname === `/chat/${opened.sessionId}`, {
    timeout: 60_000,
  });
  await expect(cards).toHaveCount(1, { timeout: 30_000 });
  expect(await cards.first().getAttribute("data-card-id")).toBe(opened.attachBody.card_id);
  await expect(page.getByTestId("chat-practice-result")).toBeVisible();
  await expect(page.getByTestId("chat-practice-submit")).toHaveCount(0);
  expect(attachRequests, "a reload restores the persisted segment, it does not re-attach").toEqual(
    [],
  );

  // No duplicate event, assessment or review effect across the reload.
  const afterReload = snapshotLearner(F.learner.username);
  const reloadedState = pathState(afterReload, F.primary.learning_path_id);
  expect(reloadedState.quiz_attempts).toEqual(state.quiz_attempts);
  expect(reloadedState.repetition_states).toEqual(state.repetition_states);

  expect(pageErrors, "no uncaught page errors").toEqual([]);
  console.log("CONSOLE ERRORS:", consoleErrors);
  console.log("GRADED:", gradedBody.session.feedback.outcome);
});

test("B: reopening the same conversation is read-only and keeps identity", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await login(page, F.learner.username, F.learner.password);

  const state = pathState(snapshotLearner(F.learner.username), F.primary.learning_path_id);

  // Reach the conversation through the supported route, not the entry hints.
  await page.goto(`${WEB}/chat`, { waitUntil: "domcontentloaded" });
  await page.goto(`${WEB}/chat/${gradedSessionId}`, { waitUntil: "domcontentloaded" });
  await page.waitForURL((url) => url.pathname === `/chat/${gradedSessionId}`, {
    timeout: 60_000,
  });

  await expect(page.locator('[data-testid="chat-practice-card"]')).toHaveCount(1, {
    timeout: 30_000,
  });
  expect(
    await page.locator('[data-testid="chat-practice-card"]').first().getAttribute("data-card-id"),
  ).toBe(gradedCardId);
  await expect(page.getByTestId("chat-practice-result")).toBeVisible();
  await expect(page.getByTestId("chat-practice-submit")).toHaveCount(0);

  const reopened = pathState(snapshotLearner(F.learner.username), F.primary.learning_path_id);
  expect(reopened.quiz_attempts).toEqual(state.quiz_attempts);
  expect(reopened.repetition_states).toEqual(state.repetition_states);
});
