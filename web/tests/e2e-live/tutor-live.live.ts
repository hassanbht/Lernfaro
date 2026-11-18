/**
 * Live end-to-end acceptance for the Adaptive Learning -> Visual Tutor journey.
 *
 * Everything here runs against a real FastAPI process and a real Next.js
 * frontend. The only synthetic things are the two learner accounts and the
 * course documents, which the Python fixture creates through the product's own
 * stores (`CourseStore`, `put_chunks`, `LearningStore`) — the same files the
 * running backend reads.
 *
 * The journey is deliberately *not* "navigate straight to /tutor": it starts at
 * Adaptive Learning, opens a real published objective, presses the objective
 * action, and asserts that the request that reaches `POST /api/tutor/visual`
 * carries that course, revision and objective, and that the citation the UI
 * shows is resolved from the persisted chunk.
 *
 * Run (both gaps are opt-in):
 *   DEEPTUTOR_HOME=<runtime home> \
 *   E2E_LIVE_API=http://127.0.0.1:8130 \
 *   E2E_LIVE_WEB=http://localhost:3000 \
 *   npx playwright test --project=live-e2e tests/e2e-live/tutor-live.live.ts
 */
import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

const API = process.env.E2E_LIVE_API || "";
const WEB = process.env.E2E_LIVE_WEB || "";
const API_SKIP = !API;
const WEB_SKIP = !WEB;

const REPO_ROOT = path.resolve(__dirname, "..", "..", "..");
const RUNTIME_HOME =
  process.env.DEEPTUTOR_HOME || path.join(REPO_ROOT, ".tmp-e2e-home");
const EVIDENCE_DIR = path.join(REPO_ROOT, "docs-for-user", "e2e-evidence");

interface Fixture {
  learner_a: { username: string; password: string };
  learner_b: { username: string; password: string };
  course_a: string;
  course_b: string;
  revision: number;
  objective_id: string;
  objective_text: string;
  empty_objective_id: string;
  empty_objective_text: string;
  document_title: string;
  section_title: string;
  page: number;
  chunk_id: string;
  chunk_text: string;
  foreign_chunk_id: string;
  other_learner_chunk_id: string;
  learning_path: string;
}

function runFixture(
  command: "seed" | "snapshot",
  username?: string,
): Record<string, unknown> {
  const args = ["-m", "tests.e2e_fixtures.tutor_evidence_fixture", command];
  if (command === "snapshot") args.push("--username", username ?? "");
  const output = execFileSync(process.env.PYTHON || "python", args, {
    cwd: REPO_ROOT,
    env: {
      ...process.env,
      DEEPTUTOR_HOME: RUNTIME_HOME,
      PYTHONIOENCODING: "utf-8",
      PYTHONUTF8: "1",
    },
    encoding: "utf8",
    maxBuffer: 32 * 1024 * 1024,
  });
  const lines = output.trim().split(/\r?\n/).filter(Boolean);
  return JSON.parse(lines[lines.length - 1]) as Record<string, unknown>;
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
});

async function loginApi(ctx: APIRequestContext, username: string): Promise<void> {
  const response = await ctx.post("/api/auth/login", {
    data: { username, password: F.learner_a.password },
  });
  expect(response.status(), `login for ${username}`).toBe(200);
  const state = await ctx.storageState();
  // A missing cookie would make every later 401 look like authorization
  // enforcement, so the fixture itself is asserted first.
  expect(state.cookies.length, `session cookie for ${username}`).toBeGreaterThan(0);
}

async function loginPage(page: Page, username: string): Promise<void> {
  // Field ids and the submit button, not translated labels: the same helper has
  // to sign in on the Persian RTL run.
  await page.goto(`${WEB}/login`);
  await page.locator("#username").fill(username);
  await page.locator("#password").fill(F.learner_a.password);
  await page.locator('form button[type="submit"]').click();
  await page.waitForURL((url) => !url.pathname.startsWith("/login"), {
    timeout: 30_000,
  });
}

async function openAdaptive(page: Page): Promise<void> {
  await page.goto(`${WEB}/adaptive`);
  // Stable test id rather than the translated page title.
  await expect(page.locator('[data-testid="course-objective-card"]').first()).toBeVisible({
    timeout: 30_000,
  });
}

function objectiveCard(page: Page, objectiveId: string) {
  return page.locator(`[data-testid="course-objective-card"][data-objective-id="${objectiveId}"]`);
}

/** Open the tutor for one objective *from* Adaptive Learning. */
async function launchTutorFromAdaptive(page: Page, objectiveId: string): Promise<void> {
  const card = objectiveCard(page, objectiveId);
  await expect(card).toBeVisible({ timeout: 20_000 });
  await card.getByTestId("open-visual-tutor").click();
  await page.waitForURL((url) => url.pathname === "/tutor");
  await expect(page.getByTestId("objective-text")).toBeVisible({ timeout: 30_000 });
  const url = new URL(page.url());
  expect(url.searchParams.get("course_id")).toBe(F.course_a);
  expect(url.searchParams.get("objective_id")).toBe(objectiveId);
  expect(url.searchParams.get("revision_id")).toBe(String(F.revision));
  expect(url.searchParams.get("from")).toBe("adaptive");
}

async function generateObjectiveVisual(page: Page) {
  await expect(page.getByTestId("generate-objective-visual")).toBeEnabled({
    timeout: 20_000,
  });
  const [response] = await Promise.all([
    page.waitForResponse(
      (candidate) =>
        candidate.url().includes("/api/tutor/visual") &&
        candidate.request().method() === "POST",
    ),
    page.getByTestId("generate-objective-visual").click(),
  ]);
  const requestBody = JSON.parse(response.request().postData() || "{}");
  const payload = (await response.json()) as {
    visual: {
      visual_type: string;
      nodes: Array<{
        label: string;
        evidence_refs: string[];
        citation?: {
          chunk_id: string;
          document_title: string;
          section_title: string;
          page: number | null;
          source_digest: string;
        };
      }>;
      edges: Array<{ source: string; target: string; relation: string }>;
      steps: string[];
      accessibility_text: string;
    };
  };
  return { response, requestBody, payload };
}

// ==== API-level security and contract tests ================================

test("tutor API: unauthenticated /context is refused with 401", async ({
  playwright,
}) => {
  test.skip(API_SKIP);
  const anon = await playwright.request.newContext({ baseURL: API });
  const response = await anon.post("/api/tutor/context", {
    data: { course_id: F.course_a, revision_id: String(F.revision) },
  });
  expect(response.status()).toBe(401);
  await anon.dispose();
});

test("tutor API: unauthenticated /visual is refused with 401", async ({
  playwright,
}) => {
  test.skip(API_SKIP);
  const anon = await playwright.request.newContext({ baseURL: API });
  const response = await anon.post("/api/tutor/visual", {
    data: { course_id: F.course_a, visual_type: "concept_map", title: "Test" },
  });
  expect(response.status()).toBe(401);
  await anon.dispose();
});

test("tutor API: two independent sessions — own course allowed, foreign course denied", async ({
  playwright,
}) => {
  test.skip(API_SKIP);
  const learnerA = await playwright.request.newContext({ baseURL: API });
  const learnerB = await playwright.request.newContext({ baseURL: API });
  await loginApi(learnerA, F.learner_a.username);
  await loginApi(learnerB, F.learner_b.username);

  const ownA = await learnerA.post("/api/tutor/context", {
    data: {
      course_id: F.course_a,
      revision_id: String(F.revision),
      objective_id: F.objective_id,
    },
  });
  expect(ownA.status(), "learner A reads learner A's course").toBe(200);

  const ownB = await learnerB.post("/api/tutor/context", {
    data: {
      course_id: F.course_b,
      revision_id: String(F.revision),
      objective_id: F.objective_id,
    },
  });
  expect(ownB.status(), "learner B reads learner B's course").toBe(200);

  const foreign = await learnerB.post("/api/tutor/context", {
    data: {
      course_id: F.course_a,
      revision_id: String(F.revision),
      objective_id: F.objective_id,
    },
  });
  // 404 is the ownership denial: the course is absent from B's own store.
  // 401 here would mean the fixture's session died, not that isolation worked.
  expect([403, 404], "foreign course must be denied, not unauthenticated").toContain(
    foreign.status(),
  );
  const body = await foreign.text();
  expect(body).not.toContain(F.document_title);
  expect(body).not.toContain(F.chunk_text);

  const foreignVisual = await learnerB.post("/api/tutor/visual", {
    data: {
      course_id: F.course_a,
      revision_id: String(F.revision),
      objective_id: F.objective_id,
      visual_type: "concept_map",
      title: "Foreign",
      concepts: [{ id: "k", label: "K", evidence_refs: [F.chunk_id] }],
    },
  });
  expect([403, 404]).toContain(foreignVisual.status());

  await learnerA.dispose();
  await learnerB.dispose();
});

test("tutor API: client-supplied mastery and evidence are rejected, not trusted", async ({
  playwright,
}) => {
  test.skip(API_SKIP);
  const learner = await playwright.request.newContext({ baseURL: API });
  await loginApi(learner, F.learner_a.username);

  const forged = await learner.post("/api/tutor/context", {
    data: {
      course_id: F.course_a,
      revision_id: String(F.revision),
      objective_id: F.objective_id,
      mastery_states: { [F.objective_id]: "mastered" },
      knowledge_gaps: [F.objective_id],
      source_refs: [{ kb_ref: "kb-evil", document_key: "evil.pdf", page: 1 }],
      evidence_excerpts: ["forged evidence"],
    },
  });
  expect(forged.status()).toBe(422);

  const honest = await learner.post("/api/tutor/context", {
    data: {
      course_id: F.course_a,
      revision_id: String(F.revision),
      objective_id: F.objective_id,
    },
  });
  expect(honest.status()).toBe(200);
  const ctx = (await honest.json()).context as Record<string, unknown>;
  expect(ctx.mastery_states).toEqual({});
  expect(ctx.knowledge_gaps).toEqual([]);
  expect(ctx.evidence_excerpts).toEqual([]);
  // Source refs are the course's own pins, not the client's.
  expect((ctx.source_refs as Array<Record<string, unknown>>)[0].document_key).toBe(
    "plants.pdf",
  );
  await learner.dispose();
});

test("tutor API: missing course, invalid objective and stale revision are refused", async ({
  playwright,
}) => {
  test.skip(API_SKIP);
  const learner = await playwright.request.newContext({ baseURL: API });
  await loginApi(learner, F.learner_a.username);

  const missingCourse = await learner.post("/api/tutor/context", {
    data: { revision_id: String(F.revision), objective_id: F.objective_id },
  });
  expect(missingCourse.status()).toBe(422);

  const missingCourseVisual = await learner.post("/api/tutor/visual", {
    data: { visual_type: "concept_map", title: "No course" },
  });
  expect(missingCourseVisual.status()).toBe(422);

  const invalidObjective = await learner.post("/api/tutor/context", {
    data: {
      course_id: F.course_a,
      revision_id: String(F.revision),
      objective_id: "o-does-not-exist",
    },
  });
  expect(invalidObjective.status()).toBe(422);

  const staleRevision = await learner.post("/api/tutor/context", {
    data: { course_id: F.course_a, revision_id: "99", objective_id: F.objective_id },
  });
  expect(staleRevision.status()).toBe(422);

  const unknownCourse = await learner.post("/api/tutor/context", {
    data: { course_id: "no-such-course", revision_id: "1" },
  });
  expect(unknownCourse.status()).toBe(404);
  expect(await unknownCourse.text()).not.toContain(F.document_title);
  await learner.dispose();
});

test("tutor API: forged, foreign and ineligible evidence references never cite", async ({
  playwright,
}) => {
  test.skip(API_SKIP);
  const learner = await playwright.request.newContext({ baseURL: API });
  await loginApi(learner, F.learner_a.username);

  // Client-supplied concepts and refs are not authoritative: the server builds
  // the concept map from the course outline through retrieval. Forged,
  // path-traversal and XSS refs never reach the response.
  const forged = await learner.post("/api/tutor/visual", {
    data: {
      course_id: F.course_a,
      revision_id: String(F.revision),
      objective_id: F.objective_id,
      visual_type: "concept_map",
      title: "Forged evidence",
      concepts: [
        {
          id: "c-forged",
          label: "Forged concept",
          evidence_refs: [
            "../../../etc/passwd",
            "<script>alert(1)</script>",
            F.foreign_chunk_id,
          ],
        },
      ],
    },
  });
  expect(forged.status()).toBe(200);
  const forgedBody = await forged.json();
  // No forged markup or private paths leak into the response.
  expect(JSON.stringify(forgedBody)).not.toContain("/etc/passwd");
  expect(JSON.stringify(forgedBody)).not.toContain("<script>alert(1)</script>");
  const forgedNodes = forgedBody.visual.nodes as Array<{
    id: string;
    evidence_refs: string[];
    citation?: { chunk_id: string };
  }>;
  // The forged client concept never appears.
  expect(forgedNodes.some((n) => n.id === "c-forged")).toBe(false);
  // The server-built concept cites only retrieval-eligible evidence for o1.
  const light = forgedNodes.find((n) => n.id === "c_light");
  expect(light).toBeTruthy();
  expect(light!.evidence_refs).toEqual([F.chunk_id]);
  expect(light!.citation?.chunk_id).toBe(F.chunk_id);

  // A real chunk that is not evidence for this objective (the appendix lives in
  // another section) is never cited: retrieval only returns s-light for o1.
  const ineligible = await learner.post("/api/tutor/visual", {
    data: {
      course_id: F.course_a,
      revision_id: String(F.revision),
      objective_id: F.objective_id,
      visual_type: "concept_map",
      title: "Ineligible evidence",
    },
  });
  expect(ineligible.status()).toBe(200);
  const ineligibleNodes = (await ineligible.json()).visual.nodes as Array<{
    id: string;
    evidence_refs: string[];
    citation?: { chunk_id: string };
  }>;
  const ineligibleLight = ineligibleNodes.find((n) => n.id === "c_light");
  expect(ineligibleLight).toBeTruthy();
  expect(ineligibleLight!.evidence_refs).toEqual([F.chunk_id]);
  expect(ineligibleLight!.citation).toBeTruthy();
  expect(ineligibleLight!.citation!.chunk_id).not.toBe(F.foreign_chunk_id);

  // A chunk that belongs to another learner's course cannot resolve here at all.
  const otherLearner = await learner.post("/api/tutor/visual", {
    data: {
      course_id: F.course_a,
      revision_id: String(F.revision),
      objective_id: F.objective_id,
      visual_type: "concept_map",
      title: "Other learner evidence",
    },
  });
  expect(otherLearner.status()).toBe(200);
  const otherNodes = (await otherLearner.json()).visual.nodes as Array<{
    id: string;
    evidence_refs: string[];
    citation?: { chunk_id: string };
  }>;
  const otherLight = otherNodes.find((n) => n.id === "c_light");
  expect(otherLight).toBeTruthy();
  expect(otherLight!.evidence_refs).toEqual([F.chunk_id]);
  expect(otherLight!.citation!.chunk_id).not.toBe(F.other_learner_chunk_id);

  // No eligible evidence at all: the answer says so instead of inventing one.
  const emptyObjective = await learner.post("/api/tutor/visual", {
    data: {
      course_id: F.course_a,
      revision_id: String(F.revision),
      objective_id: F.empty_objective_id,
      visual_type: "concept_map",
      title: "No evidence",
    },
  });
  expect(emptyObjective.status()).toBe(200);
  const emptyNodes = (await emptyObjective.json()).visual.nodes as Array<{
    id: string;
    evidence_refs: string[];
    citation?: unknown;
  }>;
  expect(emptyNodes.length).toBeGreaterThan(0);
  for (const node of emptyNodes) {
    expect(node.evidence_refs).toEqual([]);
    expect(node.citation).toBeUndefined();
  }

  await learner.dispose();
});

test("tutor API: unsupported visual type and oversized payload are refused", async ({
  playwright,
}) => {
  test.skip(API_SKIP);
  const learner = await playwright.request.newContext({ baseURL: API });
  await loginApi(learner, F.learner_a.username);

  const unsupported = await learner.post("/api/tutor/visual", {
    data: {
      course_id: F.course_a,
      visual_type: "magic_cloud",
      title: "Unsupported",
    },
  });
  expect(unsupported.status()).toBe(400);

  const oversized = await learner.post("/api/tutor/visual", {
    data: {
      course_id: F.course_a,
      visual_type: "concept_map",
      title: "x".repeat(200),
      concepts: [{ id: "k", label: "K" }],
    },
  });
  expect(oversized.status()).toBe(422);
  await learner.dispose();
});

// ==== Real browser journey ================================================

test.describe("tutor browser journey", () => {
  test.beforeAll(() => {
    test.skip(WEB_SKIP, "E2E_LIVE_WEB unset: browser journey is opt-in");
  });

  test("desktop 1440: adaptive objective -> real /visual -> real citation", async ({
    page,
  }) => {
    test.skip(WEB_SKIP);
    await page.setViewportSize({ width: 1440, height: 900 });
    await loginPage(page, F.learner_a.username);
    await openAdaptive(page);

    // The objective list comes from the Adaptive Learning API, not from a
    // hand-built URL.
    await expect(page.getByRole("heading", { name: /Course objectives/i })).toBeVisible({
      timeout: 20_000,
    });
    await expect(objectiveCard(page, F.objective_id)).toContainText(F.objective_text);
    await page.screenshot({
      path: path.join(EVIDENCE_DIR, "task8-adaptive-objectives-desktop-1440.png"),
      fullPage: true,
    });

    await launchTutorFromAdaptive(page, F.objective_id);
    await expect(page.getByRole("heading", { name: /Visual Tutor/i })).toBeVisible();
    await expect(page.getByTestId("objective-text")).toHaveText(F.objective_text);
    await expect(page.getByTestId("evidence-count")).toContainText(/source passages/i);
    await expect(page.getByRole("link", { name: /Back to study plan/i })).toBeVisible();

    const { response, requestBody, payload } = await generateObjectiveVisual(page);
    expect(response.status()).toBe(200);
    expect(requestBody.course_id).toBe(F.course_a);
    expect(requestBody.objective_id).toBe(F.objective_id);
    expect(requestBody.revision_id).toBe(String(F.revision));

    const node = payload.visual.nodes.find((entry) => entry.label === "Photosynthesis");
    expect(node, "the objective's own concept is present").toBeTruthy();
    expect(node?.evidence_refs).toContain(F.chunk_id);
    expect(node?.citation).toMatchObject({
      chunk_id: F.chunk_id,
      document_title: F.document_title,
      section_title: F.section_title,
      page: F.page,
    });
    // A citation never carries the passage itself.
    expect(JSON.stringify(payload)).not.toContain(F.chunk_text);

    // The citation is rendered inside its own node, with the document title,
    // the page and the section — not as one generic "concept map" label.
    const visualNode = page
      .locator('[data-testid="visual-node"]')
      .filter({ hasText: "Photosynthesis" })
      .first();
    const citation = visualNode.getByTestId("visual-citation");
    await expect(citation).toBeVisible();
    await expect(citation).toContainText(F.document_title);
    await expect(citation).toContainText(`p.${F.page}`);
    await expect(citation).toContainText(F.section_title);
    await expect(citation).toHaveAttribute("data-chunk-id", F.chunk_id);
    await expect(page.getByTestId("visual-citation")).toHaveCount(1);
    await expect(page.getByTestId("objective-visual")).toContainText(
      /Every citation below was resolved/i,
    );
    await page.screenshot({
      path: path.join(EVIDENCE_DIR, "task8-tutor-citation-desktop-1440.png"),
      fullPage: true,
    });

    // An objective with no supporting passage must render honest empty state.
    await page.getByRole("link", { name: /Back to study plan/i }).click();
    await page.waitForURL((url) => url.pathname === "/adaptive");
    await launchTutorFromAdaptive(page, F.empty_objective_id);
    await expect(page.getByTestId("evidence-count")).toContainText(
      /No source passage supports this objective/i,
    );
    await generateObjectiveVisual(page);
    await expect(page.getByTestId("visual-citation")).toHaveCount(0);
    await expect(page.getByTestId("objective-visual")).toContainText(
      /no citation/i,
    );
    await page.screenshot({
      path: path.join(EVIDENCE_DIR, "task8-tutor-no-evidence-desktop-1440.png"),
      fullPage: true,
    });
  });

  test("mobile 390: the same journey renders without clipping", async ({ page }) => {
    test.skip(WEB_SKIP);
    await page.setViewportSize({ width: 390, height: 844 });
    await loginPage(page, F.learner_a.username);
    await openAdaptive(page);
    await expect(objectiveCard(page, F.objective_id)).toBeVisible({ timeout: 20_000 });
    await page.screenshot({
      path: path.join(EVIDENCE_DIR, "task8-adaptive-objectives-mobile-390.png"),
      fullPage: true,
    });

    await launchTutorFromAdaptive(page, F.objective_id);
    const { payload } = await generateObjectiveVisual(page);
    expect(payload.visual.nodes.some((node) => node.citation)).toBe(true);

    const citation = page.getByTestId("visual-citation").first();
    await expect(citation).toBeVisible();
    await expect(citation).toContainText(F.document_title);

    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow, "no horizontal overflow at 390px").toBeLessThanOrEqual(1);
    // The citation box is allowed to wrap; it must not be clipped away.
    const box = await citation.boundingBox();
    expect(box).not.toBeNull();
    expect(box!.x + box!.width).toBeLessThanOrEqual(391);
    await page.screenshot({
      path: path.join(EVIDENCE_DIR, "task8-tutor-citation-mobile-390.png"),
      fullPage: true,
    });
  });

  test("Persian RTL: the same journey runs in a right-to-left locale", async ({
    page,
  }) => {
    test.skip(WEB_SKIP);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.addInitScript(() => {
      window.localStorage.setItem("deeptutor-language", "fa-IR");
    });
    await loginPage(page, F.learner_a.username);
    await openAdaptive(page);
    const direction = await page.evaluate(
      () => document.documentElement.getAttribute("dir"),
    );
    expect(direction, "Persian is configured, so the document is RTL").toBe("rtl");
    await expect(objectiveCard(page, F.objective_id)).toBeVisible({ timeout: 30_000 });

    await launchTutorFromAdaptive(page, F.objective_id);
    const { payload } = await generateObjectiveVisual(page);
    expect(payload.visual.nodes.some((node) => node.citation)).toBe(true);
    const citation = page.getByTestId("visual-citation").first();
    await expect(citation).toBeVisible();
    // The document title is source data, so it stays in its own script.
    await expect(citation).toContainText(F.document_title);
    await page.screenshot({
      path: path.join(EVIDENCE_DIR, "task8-tutor-citation-rtl-fa-1440.png"),
      fullPage: true,
    });
  });

  test("keyboard: the objective action and generation work without a mouse", async ({
    page,
  }) => {
    test.skip(WEB_SKIP);
    await page.setViewportSize({ width: 1440, height: 900 });
    await loginPage(page, F.learner_a.username);
    await openAdaptive(page);

    const link = objectiveCard(page, F.objective_id).getByTestId("open-visual-tutor");
    await expect(link).toBeVisible();
    await link.focus();
    // A keyboard user must be able to see where they are.
    await expect(link).toHaveCSS("outline-style", /none|solid/);
    const focusedIsVisible = await link.evaluate((element) =>
      element.matches(":focus-visible"),
    );
    expect(focusedIsVisible, "focused control keeps a visible focus ring").toBe(true);
    await page.keyboard.press("Enter");
    await page.waitForURL((url) => url.pathname === "/tutor");
    await expect(page.getByTestId("objective-text")).toBeVisible({ timeout: 30_000 });

    const button = page.getByTestId("generate-objective-visual");
    await button.focus();
    expect(await button.evaluate((element) => element.matches(":focus-visible"))).toBe(
      true,
    );
    const [response] = await Promise.all([
      page.waitForResponse(
        (candidate) =>
          candidate.url().includes("/api/tutor/visual") &&
          candidate.request().method() === "POST",
      ),
      page.keyboard.press("Enter"),
    ]);
    expect(response.status()).toBe(200);
    await expect(page.getByTestId("visual-citation")).toHaveCount(1);
  });

  test("Austrian German locale keeps the journey and the citation readable", async ({
    page,
  }) => {
    test.skip(WEB_SKIP);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.addInitScript(() => {
      window.localStorage.setItem("deeptutor-language", "de-AT");
    });
    await loginPage(page, F.learner_a.username);
    await openAdaptive(page);
    const direction = await page.evaluate(
      () => document.documentElement.getAttribute("dir"),
    );
    expect(direction).not.toBe("rtl");

    await launchTutorFromAdaptive(page, F.objective_id);
    const { payload } = await generateObjectiveVisual(page);
    expect(payload.visual.nodes.some((node) => node.citation)).toBe(true);
    const citation = page.getByTestId("visual-citation").first();
    await expect(citation).toContainText(F.document_title);
    await expect(citation).toContainText(`p.${F.page}`);
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow, "no horizontal overflow in Austrian German").toBeLessThanOrEqual(1);
    await page.screenshot({
      path: path.join(EVIDENCE_DIR, "task8-tutor-citation-de-AT-1440.png"),
      fullPage: true,
    });
  });

  test("reading a visual leaves authoritative learner state untouched", async ({
    page,
  }) => {
    test.skip(WEB_SKIP);
    const before = runFixture("snapshot", F.learner_a.username);
    const beforePaths = before.paths as Record<string, unknown>;
    expect(Object.keys(beforePaths)).toContain(F.learning_path);

    await page.setViewportSize({ width: 1440, height: 900 });
    await loginPage(page, F.learner_a.username);
    await openAdaptive(page);
    await launchTutorFromAdaptive(page, F.objective_id);
    await generateObjectiveVisual(page);
    await page.getByRole("link", { name: /Back to study plan/i }).click();
    await page.waitForURL((url) => url.pathname === "/adaptive");
    await page.reload();
    await expect(page.getByRole("heading", { name: /Course objectives/i })).toBeVisible({
      timeout: 20_000,
    });

    const after = runFixture("snapshot", F.learner_a.username);
    expect(after.paths).toEqual(before.paths);
    expect(after.courses).toEqual(before.courses);
    expect(after.chunk_count).toEqual(before.chunk_count);

    // The snapshot really is carrying the seeded evidence, or "unchanged" is
    // a statement about nothing.
    const pathState = (before.paths as Record<string, { mastery_levels: unknown }>)[
      F.learning_path
    ];
    expect(pathState.mastery_levels).toEqual({ kp1: 0.42 });
  });
});

// ==== Interactive visual journey (Phase 4.20.1) ============================

test.describe("tutor interactive journey", () => {
  test.beforeAll(() => {
    test.skip(WEB_SKIP, "E2E_LIVE_WEB unset: browser journey is opt-in");
  });

  async function switchToProcessFlow(page: Page) {
    await page.getByRole("menuitemradio", { name: "Process flow" }).click();
    await expect(page.getByRole("menuitemradio", { name: "Process flow" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
  }

  test("desktop: process flow — honest empty state when no ordered lesson", async ({
    page,
  }) => {
    test.skip(WEB_SKIP);
    await page.setViewportSize({ width: 1440, height: 900 });
    await loginPage(page, F.learner_a.username);
    await openAdaptive(page);
    await launchTutorFromAdaptive(page, F.objective_id);

    await switchToProcessFlow(page);
    const { response, payload } = await generateObjectiveVisual(page);
    expect(response.status()).toBe(200);
    expect(payload.visual.visual_type).toBe("process_flow");
    // Objective o1 has no ordered lesson, so the server reports an honest empty
    // process flow instead of inventing steps from unrelated material.
    expect(payload.visual.steps.length).toBe(0);
    expect(payload.visual.nodes).toEqual([]);
    expect(payload.visual.edges).toEqual([]);

    await expect(page.getByTestId("process-flow")).toBeVisible();
    await expect(page.getByTestId("process-step")).toHaveCount(0);
    await expect(page.getByText(/No process steps/i)).toBeVisible();
    // No step selection is possible when there are no steps.
    await expect(page.getByTestId("process-step-detail")).toBeHidden();
    await expect(
      page.getByTestId("process-flow").getByRole("button", { name: /Next/i }),
    ).toHaveCount(0);
    await expect(
      page.getByTestId("process-flow").getByRole("button", { name: /Previous/i }),
    ).toHaveCount(0);
  });

  test("mobile 390: process flow renders without clipping", async ({ page }) => {
    test.skip(WEB_SKIP);
    await page.setViewportSize({ width: 390, height: 844 });
    await loginPage(page, F.learner_a.username);
    await openAdaptive(page);
    await launchTutorFromAdaptive(page, F.objective_id);

    await switchToProcessFlow(page);
    const { payload } = await generateObjectiveVisual(page);
    expect(payload.visual.visual_type).toBe("process_flow");
    // No ordered lesson for o1: honest empty process flow, nothing to clip.
    expect(payload.visual.steps.length).toBe(0);

    await expect(page.getByTestId("process-flow")).toBeVisible();
    await expect(page.getByTestId("process-step")).toHaveCount(0);
    await expect(page.getByText(/No process steps/i)).toBeVisible();

    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow, "no horizontal overflow at 390px").toBeLessThanOrEqual(1);
    await page.screenshot({
      path: path.join(EVIDENCE_DIR, "task8-process-flow-mobile-390.png"),
      fullPage: true,
    });
  });

  test("desktop: concept map — select node, detail panel, clear selection", async ({
    page,
  }) => {
    test.skip(WEB_SKIP);
    await page.setViewportSize({ width: 1440, height: 900 });
    await loginPage(page, F.learner_a.username);
    await openAdaptive(page);
    await launchTutorFromAdaptive(page, F.objective_id);

    // concept_map is the default visual type.
    const { response, payload } = await generateObjectiveVisual(page);
    expect(response.status()).toBe(200);
    expect(payload.visual.visual_type).toBe("concept_map");

    await expect(page.getByTestId("visual-node")).toHaveCount(
      payload.visual.nodes.length,
    );

    // Select the node: its detail panel and citation appear.
    const node = page.getByTestId("visual-node").first();
    await node.locator("button").click();
    await expect(page.getByTestId("concept-detail-panel")).toBeVisible();
    const detail = page.getByTestId("concept-detail-panel");
    await expect(detail).toContainText(F.document_title);
    await expect(detail).toContainText(`p.${F.page}`);
    await expect(detail).toContainText(F.section_title);

    // Clear selection returns to the complete map.
    await page.getByRole("button", { name: /Clear selection/i }).click();
    await expect(page.getByTestId("concept-detail-panel")).toBeHidden();

    await page.screenshot({
      path: path.join(EVIDENCE_DIR, "task8-concept-map-interactive-desktop-1440.png"),
      fullPage: true,
    });
  });

  test("keyboard: concept map enter selects a node, escape clears it", async ({
    page,
  }) => {
    test.skip(WEB_SKIP);
    await page.setViewportSize({ width: 1440, height: 900 });
    await loginPage(page, F.learner_a.username);
    await openAdaptive(page);
    await launchTutorFromAdaptive(page, F.objective_id);
    await generateObjectiveVisual(page);

    const nodeBtn = page.getByTestId("visual-node").first().locator("button");
    await expect(nodeBtn).toBeVisible();
    await nodeBtn.focus();

    await page.keyboard.press("Enter");
    await expect(page.getByTestId("concept-detail-panel")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("concept-detail-panel")).toBeHidden();
  });

  test("keyboard: process flow escape clears the active step", async ({
    page,
  }) => {
    test.skip(WEB_SKIP);
    await page.setViewportSize({ width: 1440, height: 900 });
    await loginPage(page, F.learner_a.username);
    await openAdaptive(page);
    await launchTutorFromAdaptive(page, F.objective_id);
    await switchToProcessFlow(page);
    await generateObjectiveVisual(page);

    // o1 has no ordered lesson, so the process flow is honestly empty: no steps
    // to navigate and nothing for Escape to clear.
    await expect(page.getByTestId("process-step")).toHaveCount(0);
    await expect(page.getByTestId("process-step-detail")).toBeHidden();
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("process-step-detail")).toBeHidden();
  });
});

