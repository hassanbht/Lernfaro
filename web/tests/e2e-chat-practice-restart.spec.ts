/**
 * Phase 4.43.6 — browser-level backend restart recovery.
 *
 * Proves the Phase 4.43.5 subprocess result at the *browser* level: a card is
 * created and graded through the Chat controls, the runner-owned backend
 * process is genuinely stopped and restarted with the same interpreter,
 * environment and `DEEPTUTOR_HOME`, and the existing conversation route is
 * reloaded: same card identity, same grade, no duplicate event/assessment/
 * review.
 *
 * The replacement backend is recorded in `E2E_BACKEND_PID_FILE`, which the
 * shared runner stops at the end of the suite (it is the only process this test
 * started, so ownership is explicit). Nothing outside the isolated test home is
 * touched.
 */
import { execFileSync, spawn } from "node:child_process";
import fs from "node:fs";

import { expect, test } from "@playwright/test";

import { REPO_ROOT, pythonExecutable, resolveHome } from "./e2e-live/runtime";
import {
  SUITE,
  completePractice,
  login,
  openCourseChat,
  pathState,
  seedFixture,
  snapshotLearner,
  type Fixture,
} from "./chat-practice-harness";

test.setTimeout(240_000);

const API = (process.env.E2E_LIVE_API || "").replace(/\/+$/, "");
const PORT = API ? new URL(API).port || "80" : "";
const PID_FILE = process.env.E2E_BACKEND_PID_FILE || "";

let F: Fixture;

test.beforeAll(() => {
  test.skip(!API, "E2E_LIVE_API unset: the live suite is opt-in");
  F = seedFixture();
});

function stopProcess(pid: number): void {
  if (process.platform === "win32") {
    execFileSync("taskkill", ["/PID", String(pid), "/T", "/F"], { stdio: "ignore" });
  } else {
    process.kill(pid, "SIGTERM");
  }
}

async function reachable(url: string): Promise<boolean> {
  try {
    const response = await fetch(url, { signal: AbortSignal.timeout(2000) });
    return response.ok;
  } catch {
    return false;
  }
}

async function waitFor(condition: () => Promise<boolean>, timeoutMs: number): Promise<boolean> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (await condition()) return true;
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  return false;
}

test("C: a real backend restart keeps the same card, grade and conversation", async ({ page }) => {
  const backendPid = Number(process.env.E2E_BACKEND_PID || 0);
  test.skip(
    !backendPid,
    "E2E_BACKEND_PID unset: this journey needs the runner-owned backend process",
  );

  await page.setViewportSize({ width: 1440, height: 900 });
  await login(page, F.learner.username, F.learner.password);
  const opened = await openCourseChat(page, F.restart);
  const completion = await completePractice(page, F.restart);
  const pathId = F.restart.learning_path_id;

  const beforeState = pathState(snapshotLearner(F.learner.username), pathId);
  const cards = page.locator('[data-testid="chat-practice-card"]');
  const result = page.getByTestId("chat-practice-result");
  const cardId = completion.cardId;
  const resultBefore = await result.innerText();
  console.log("BEFORE RESTART:", JSON.stringify({ session: opened.sessionId, cardId, resultBefore }));

  // 4-6. Stop only the runner-owned backend and verify it is gone.
  stopProcess(backendPid);
  expect(
    await waitFor(async () => !(await reachable(`${API}/api/auth/status`)), 30_000),
    "the backend process exited",
  ).toBe(true);

  // 7. Restart with the same interpreter, environment and DEEPTUTOR_HOME.
  const child = spawn(
    pythonExecutable(),
    ["-m", "uvicorn", "deeptutor.api.main:app", "--host", "127.0.0.1", "--port", PORT],
    {
      cwd: REPO_ROOT,
      env: {
        ...process.env,
        DEEPTUTOR_HOME: resolveHome(SUITE),
        PYTHONIOENCODING: "utf-8",
        PYTHONUTF8: "1",
      },
      stdio: ["ignore", "pipe", "pipe"],
    },
  );
  let stderr = "";
  child.stderr?.on("data", (chunk) => {
    stderr = `${stderr}${String(chunk)}`.slice(-4000);
  });

  let verified = false;
  try {
    expect(
      await waitFor(() => reachable(`${API}/api/auth/status`), 90_000),
      `the restarted backend becomes ready: ${stderr}`,
    ).toBe(true);

    // 8-9. Reload the existing Chat route and verify the same identity.
    await page.reload({ waitUntil: "domcontentloaded" });
    await page.waitForURL((url) => url.pathname === `/chat/${opened.sessionId}`, {
      timeout: 60_000,
    });
    await expect(cards).toHaveCount(1, { timeout: 30_000 });
    expect(await cards.first().getAttribute("data-card-id")).toBe(cardId);
    await expect(result).toBeVisible();
    await expect(result).toContainText("Correct");
    await expect(page.getByTestId("chat-practice-submit")).toHaveCount(0);
    expect(await result.innerText()).toBe(resultBefore);

    // 10-11. Same grade, and no duplicate event/session/assessment/review.
    const reattach = await page.request.post(
      `${process.env.E2E_LIVE_WEB}/api/tutor/practice/chat-card/attach`,
      {
        data: {
          session_id: opened.sessionId,
          course_id: F.restart.course_id,
          concept_id: F.restart.concept_id,
        },
      },
    );
    expect(reattach.status()).toBe(200);
    const reattached = (await reattach.json()) as Record<string, any>;
    expect(reattached.created).toBe(false);
    expect(reattached.card_id).toBe(cardId);
    await expect(cards).toHaveCount(1);

    const afterState = pathState(snapshotLearner(F.learner.username), pathId);
    expect(afterState.quiz_attempts).toEqual(beforeState.quiz_attempts);
    expect(afterState.repetition_states).toEqual(beforeState.repetition_states);
    expect(afterState.mastery_levels).toEqual(beforeState.mastery_levels);

    verified = true;
    console.log("AFTER RESTART:", JSON.stringify({ cardId, session: opened.sessionId }));
    // The replacement stays up for the remaining specs in this suite; the
    // shared runner stops it through E2E_BACKEND_PID_FILE at suite teardown.
    if (PID_FILE && child.pid) fs.writeFileSync(PID_FILE, String(child.pid), "utf8");
  } finally {
    if (!verified && child.pid) {
      stopProcess(child.pid);
      await waitFor(async () => !(await reachable(`${API}/api/auth/status`)), 30_000);
    }
  }
});
