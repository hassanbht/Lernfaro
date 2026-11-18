/**
 * Phase 4.43.6 — cross-user BrowserContext security for the persisted Chat
 * Practice card.
 *
 * Two independently authenticated adult contexts. B must not be able to open
 * A's conversation, resolve A's card, attach to A's session, start A's
 * practice, submit against A's practice session or read A's session payload.
 * A's learning state must be unchanged by every rejected attempt, and A must
 * still be able to reload and use the original conversation.
 */
import { expect, test, type Page } from "@playwright/test";

import {
  cardPayload,
  completePractice,
  forbiddenKeys,
  login,
  openCourseChat,
  pathState,
  seedFixture,
  snapshotLearner,
  type Fixture,
} from "./chat-practice-harness";

test.describe.configure({ mode: "serial" });
test.setTimeout(180_000);

const WEB = process.env.E2E_LIVE_WEB || "http://127.0.0.1:3331";

let F: Fixture;

test.beforeAll(() => {
  test.skip(!process.env.E2E_LIVE_API, "E2E_LIVE_API unset: the live suite is opt-in");
  F = seedFixture();
});

async function browserFetch(
  page: Page,
  pathname: string,
  init: { method?: string; body?: string } = {},
): Promise<{ status: number; body: any }> {
  return page.evaluate(
    async ({ pathname, init }) => {
      const response = await fetch(pathname, {
        method: init.method || "GET",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: init.body,
      });
      return { status: response.status, body: await response.json().catch(() => null) };
    },
    { pathname, init },
  );
}

test("E: a second account cannot read, start or submit against A's practice", async ({
  browser,
}) => {
  const ctxA = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const ctxB = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const pageA = await ctxA.newPage();
  const pageB = await ctxB.newPage();

  // A: own conversation, own card, graded through real controls.
  await login(pageA, F.learner.username, F.learner.password);
  const openedA = await openCourseChat(pageA, F.primary);
  await completePractice(pageA, F.primary);
  const cardA = await cardPayload(pageA, F.primary);
  expect(cardA.session, "A's card carries A's canonical session").toBeTruthy();
  const sessionA = String(cardA.session.session_id);
  const pathA = String(cardA.session.path_id);
  const cardIdA = String(openedA.attachBody.card_id);
  expect(pathA).toBe(F.primary.learning_path_id);

  const beforeA = snapshotLearner(F.learner.username);
  const beforeStateA = pathState(beforeA, pathA);

  // B: a separate adult account in a separate cookie jar.
  await login(pageB, F.learner_b.username, F.learner_b.password);
  const bWho = await pageB.evaluate(async () => {
    const response = await fetch("/api/auth/status", { credentials: "include" });
    return (await response.json()).username;
  });
  expect(bWho).toBe(F.learner_b.username);

  // 1. B cannot open A's conversation.
  await pageB.goto(`${WEB}/chat/${openedA.sessionId}`, { waitUntil: "domcontentloaded" });
  await expect(
    pageB.locator('[data-testid="chat-practice-card"]'),
    "A's card never renders in B's conversation view",
  ).toHaveCount(0, { timeout: 20_000 });
  expect(await pageB.content(), "A's card id is not disclosed").not.toContain(cardIdA);

  // 2. B cannot resolve A's card.
  const resolveB = await browserFetch(pageB, "/api/tutor/practice/chat-card", {
    method: "POST",
    body: JSON.stringify({
      course_id: F.primary.course_id,
      concept_id: F.primary.concept_id,
    }),
  });
  expect([403, 404], `foreign card resolve: ${JSON.stringify(resolveB.body)}`).toContain(
    resolveB.status,
  );

  // 3. B cannot attach a card to A's session.
  const attachB = await browserFetch(pageB, "/api/tutor/practice/chat-card/attach", {
    method: "POST",
    body: JSON.stringify({
      session_id: openedA.sessionId,
      course_id: F.primary.course_id,
      concept_id: F.primary.concept_id,
    }),
  });
  expect([403, 404], `foreign attach: ${JSON.stringify(attachB.body)}`).toContain(attachB.status);

  // 4. B cannot start A's practice.
  const startB = await browserFetch(pageB, "/api/tutor/practice/start", {
    method: "POST",
    body: JSON.stringify({
      course_id: F.primary.course_id,
      revision_id: String(F.primary.course_revision),
      objective_id: F.primary.objective_id,
      visual_element_id: F.primary.concept_id,
      visual_element_type: "concept",
    }),
  });
  expect([403, 404], `foreign start: ${JSON.stringify(startB.body)}`).toContain(startB.status);

  // 5. B cannot submit against A's practice session.
  const answerPath =
    `/api/mastery-paths/practice/sessions/${encodeURIComponent(pathA)}` +
    `/${encodeURIComponent(sessionA)}/answer`;
  const answerB = await browserFetch(pageB, answerPath, {
    method: "POST",
    body: JSON.stringify({ answer: "A" }),
  });
  expect([403, 404], `foreign submit: ${JSON.stringify(answerB.body)}`).toContain(answerB.status);

  // 6. B cannot read A's session (and so cannot obtain citations or source
  //    content or the protected answer payload).
  const readB = await browserFetch(
    pageB,
    `/api/mastery-paths/practice/sessions/${encodeURIComponent(pathA)}/${encodeURIComponent(sessionA)}`,
  );
  expect([403, 404], `foreign session read: ${JSON.stringify(readB.body)}`).toContain(readB.status);
  for (const payload of [resolveB.body, attachB.body, startB.body, answerB.body, readB.body]) {
    expect(forbiddenKeys(payload), "no protected field leaks in a denial").toEqual([]);
  }

  // 7. The rejected attempts changed nothing in A's learning state.
  const afterStateA = pathState(snapshotLearner(F.learner.username), pathA);
  for (const field of ["quiz_attempts", "mastery_levels", "repetition_states", "practice_items"]) {
    expect(afterStateA[field], `${field} unchanged by foreign attempts`).toEqual(
      beforeStateA[field],
    );
  }

  // 8. A still reloads and uses the original conversation.
  await pageA.reload({ waitUntil: "domcontentloaded" });
  await pageA.waitForURL((url) => url.pathname === `/chat/${openedA.sessionId}`, {
    timeout: 60_000,
  });
  await expect(pageA.locator('[data-testid="chat-practice-card"]')).toHaveCount(1, {
    timeout: 30_000,
  });
  expect(
    await pageA
      .locator('[data-testid="chat-practice-card"]')
      .first()
      .getAttribute("data-card-id"),
  ).toBe(cardIdA);
  await expect(pageA.getByTestId("chat-practice-result")).toBeVisible();
  await expect(pageA.getByTestId("chat-practice-submit")).toHaveCount(0);

  await ctxA.close();
  await ctxB.close();
});
