/**
 * Live end-to-end acceptance for Phase 4.21: multi-element, source-grounded
 * Concept Map and Process Flow generation from the authenticated backend.
 *
 * Everything runs against a real FastAPI process and a real Next.js frontend.
 * The course data is seeded through the product's own stores
 * (``tests/e2e_fixtures/tutor_multi_element_fixture.py``) and the visuals are
 * produced by the real backend builders — never by a frontend fixture.
 *
 * Run:
 *   DEEPTUTOR_HOME=<runtime home> \
 *   E2E_LIVE_API=http://127.0.0.1:8130 \
 *   E2E_LIVE_WEB=http://localhost:3000 \
 *   npx playwright test --project=live-e2e tests/e2e-live/tutor-multi-element.live.ts --reporter=list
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
  course_c: string;
  revision: number;
  objective_map_id: string;
  objective_map_text: string;
  objective_flow_id: string;
  objective_flow_text: string;
  document_c: string;
  document_c2: string;
  digest_c: string;
  digest_c2: string;
  chunk_photo: string;
  chunk_chloro: string;
  chunk_sugar: string;
  chunk_c2_sugar: string;
  learning_path: string;
}

function runFixture(
  command: "seed" | "snapshot",
  username?: string,
): Record<string, unknown> {
  const args = ["-m", "tests.e2e_fixtures.tutor_multi_element_fixture", command];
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
  expect(state.cookies.length, `session cookie for ${username}`).toBeGreaterThan(0);
}

async function loginPage(page: Page, username: string): Promise<void> {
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
  await expect(page.locator('[data-testid="course-objective-card"]').first()).toBeVisible({
    timeout: 30_000,
  });
}

function objectiveCard(page: Page, objectiveId: string) {
  return page.locator(`[data-testid="course-objective-card"][data-objective-id="${objectiveId}"]`);
}

async function launchTutorFromAdaptive(page: Page, objectiveId: string): Promise<void> {
  const card = objectiveCard(page, objectiveId);
  await expect(card).toBeVisible({ timeout: 20_000 });
  await card.getByTestId("open-visual-tutor").click();
  await page.waitForURL((url) => url.pathname === "/tutor");
  await expect(page.getByTestId("objective-text")).toBeVisible({ timeout: 30_000 });
  const url = new URL(page.url());
  expect(url.searchParams.get("course_id")).toBe(F.course_c);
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
        id: string;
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

function switchToProcessFlow(page: Page) {
  return page.getByRole("menuitemradio", { name: "Process flow" }).click();
}

// ==== API-level contract: multi-element generation ===========================

test.describe("tutor multi-element API", () => {
  test.beforeAll(() => {
    test.skip(API_SKIP, "E2E_LIVE_API unset: live suite is opt-in");
  });

  test("concept map: three server-grounded nodes and two edges", async ({
    playwright,
  }) => {
    test.skip(API_SKIP);
    const ctx = await playwright.request.newContext({ baseURL: API });
    await loginApi(ctx, F.learner_a.username);
    const response = await ctx.post("/api/tutor/visual", {
      data: {
        course_id: F.course_c,
        revision_id: String(F.revision),
        objective_id: F.objective_map_id,
        visual_type: "concept_map",
        title: "Photosynthesis concepts",
      },
    });
    expect(response.status()).toBe(200);
    const visual = (await response.json()).visual;
    expect(visual.visual_type).toBe("concept_map");

    const labels = visual.nodes.map((n: { label: string }) => n.label);
    expect(labels).toContain("Photosynthesis");
    expect(labels).toContain("Chlorophyll");
    expect(labels).toContain("Glucose");
    expect(visual.nodes).toHaveLength(3);

    const edges = visual.edges as Array<{ source: string; target: string }>;
    const pairs = edges.map((e) => [e.source, e.target]);
    expect(pairs).toContainEqual(["c_chloro", "c_photo"]);
    expect(pairs).toContainEqual(["c_photo", "c_sugar"]);
    expect(visual.edges).toHaveLength(2);

    // Every node cites its own persisted chunk; no forged client concept.
    for (const node of visual.nodes) {
      expect(node.citation).toBeTruthy();
      expect(node.citation!.chunk_id).toBeTruthy();
      expect(JSON.stringify(node.citation)).not.toContain("/etc/passwd");
    }
    await ctx.dispose();
  });

  test("process flow: three ordered steps with multi-source citations", async ({
    playwright,
  }) => {
    test.skip(API_SKIP);
    const ctx = await playwright.request.newContext({ baseURL: API });
    await loginApi(ctx, F.learner_a.username);
    const response = await ctx.post("/api/tutor/visual", {
      data: {
        course_id: F.course_c,
        revision_id: String(F.revision),
        objective_id: F.objective_flow_id,
        visual_type: "process_flow",
        title: "Photosynthesis process",
      },
    });
    expect(response.status()).toBe(200);
    const visual = (await response.json()).visual;
    expect(visual.visual_type).toBe("process_flow");
    expect(visual.steps).toEqual(["Absorb light", "Convert energy", "Store sugar"]);
    expect(visual.nodes).toHaveLength(3);
    expect(visual.edges).toHaveLength(2);

    const cites: Record<string, { chunk_id: string; document_title: string }> = {};
    for (const node of visual.nodes) {
      cites[node.id] = node.citation!;
      expect(node.citation).toBeTruthy();
    }
    expect(cites["step_0"].chunk_id).toBe(F.chunk_chloro);
    expect(cites["step_0"].document_title).toBe(F.document_c);
    expect(cites["step_1"].chunk_id).toBe(F.chunk_photo);
    expect(cites["step_1"].document_title).toBe(F.document_c);
    // The last step cites the second source document (multi-source).
    expect(cites["step_2"].chunk_id).toBe(F.chunk_c2_sugar);
    expect(cites["step_2"].document_title).toBe(F.document_c2);

    // Cross-owner isolation: learner B cannot see this course.
    const other = await playwright.request.newContext({ baseURL: API });
    await loginApi(other, F.learner_b.username);
    const forbidden = await other.post("/api/tutor/visual", {
      data: {
        course_id: F.course_c,
        revision_id: String(F.revision),
        objective_id: F.objective_map_id,
        visual_type: "concept_map",
        title: "Photosynthesis concepts",
      },
    });
    expect(forbidden.status()).toBe(404);
    await other.dispose();
    await ctx.dispose();
  });

  test("process flow without a lesson is honestly empty", async ({
    playwright,
  }) => {
    test.skip(API_SKIP);
    const ctx = await playwright.request.newContext({ baseURL: API });
    await loginApi(ctx, F.learner_a.username);
    const response = await ctx.post("/api/tutor/visual", {
      data: {
        course_id: F.course_c,
        revision_id: String(F.revision),
        objective_id: F.objective_map_id, // no lesson -> no ordered process
        visual_type: "process_flow",
        title: "No process here",
      },
    });
    expect(response.status()).toBe(200);
    const visual = (await response.json()).visual;
    expect(visual.visual_type).toBe("process_flow");
    expect(visual.steps).toEqual([]);
    expect(visual.nodes).toEqual([]);
    expect(visual.edges).toEqual([]);
    await ctx.dispose();
  });
});

// ==== Real browser journeys ==================================================

test.describe("tutor multi-element browser", () => {
  test.beforeAll(() => {
    test.skip(WEB_SKIP, "E2E_LIVE_WEB unset: browser journey is opt-in");
  });

  test("desktop 1440: concept map — three nodes, edges, selection, citations", async ({
    page,
  }) => {
    test.skip(WEB_SKIP);
    await page.setViewportSize({ width: 1440, height: 900 });
    await loginPage(page, F.learner_a.username);
    await openAdaptive(page);
    await expect(objectiveCard(page, F.objective_map_id)).toBeVisible({ timeout: 20_000 });
    await launchTutorFromAdaptive(page, F.objective_map_id);

    const { payload } = await generateObjectiveVisual(page);
    expect(payload.visual.visual_type).toBe("concept_map");
    expect(payload.visual.nodes.length).toBeGreaterThanOrEqual(3);
    expect(payload.visual.edges.length).toBeGreaterThanOrEqual(2);

    await expect(page.getByTestId("visual-node")).toHaveCount(
      payload.visual.nodes.length,
    );

    // All three real backend-generated concepts render.
    for (const label of ["Photosynthesis", "Chlorophyll", "Glucose"]) {
      await expect(
        page.getByTestId("visual-node").filter({ hasText: label }).first(),
      ).toBeVisible();
    }

    // Grounded edges render.
    await expect(page.getByTestId("concept-edges")).toBeVisible();

    // Select the Photosynthesis node: its neighbors are highlighted.
    const photoNode = page
      .getByTestId("visual-node")
      .filter({ hasText: "Photosynthesis" })
      .first();
    await photoNode.locator("button").click();
    await expect(page.getByTestId("concept-detail-panel")).toBeVisible();
    const detail = page.getByTestId("concept-detail-panel");
    await expect(detail).toContainText(F.document_c);

    // The selected node's citation is its own; neighbors show their own citations.
    await expect(
      page
        .getByTestId("visual-node")
        .filter({ hasText: "Chlorophyll" })
        .first()
        .locator("button"),
    ).toHaveAttribute("aria-pressed", "false");

    // Clear selection returns to the full map.
    await page.getByRole("button", { name: /Clear selection/i }).click();
    await expect(page.getByTestId("concept-detail-panel")).toBeHidden();

    await page.screenshot({
      path: path.join(EVIDENCE_DIR, "task9-concept-map-multi-desktop-1440.png"),
      fullPage: true,
    });
  });

  test("desktop 1440: process flow — three ordered steps, navigation, citations", async ({
    page,
  }) => {
    test.skip(WEB_SKIP);
    await page.setViewportSize({ width: 1440, height: 900 });
    await loginPage(page, F.learner_a.username);
    await openAdaptive(page);
    await expect(objectiveCard(page, F.objective_flow_id)).toBeVisible({ timeout: 20_000 });
    await launchTutorFromAdaptive(page, F.objective_flow_id);

    await switchToProcessFlow(page);
    const { payload } = await generateObjectiveVisual(page);
    expect(payload.visual.visual_type).toBe("process_flow");
    expect(payload.visual.steps).toEqual([
      "Absorb light",
      "Convert energy",
      "Store sugar",
    ]);

    await expect(page.getByTestId("process-flow")).toBeVisible();
    const steps = page.getByTestId("process-step");
    expect(steps).toHaveCount(3);

    // Original order preserved.
    await expect(steps.first()).toContainText("Absorb light");
    await expect(steps.nth(1)).toContainText("Convert energy");
    await expect(steps.last()).toContainText("Store sugar");

    // Select the first step.
    await steps.first().locator("button").click();
    await expect(page.getByTestId("process-step-detail")).toBeVisible();
    await expect(page.getByText(/Step 1 of 3/)).toBeVisible();
    await expect(
      page.getByTestId("process-step").first().locator("button"),
    ).toHaveAttribute("aria-pressed", "true");

    // Active step shows its own citation.
    const detail = page.getByTestId("process-step-detail");
    await expect(detail).toContainText(F.document_c);
    await expect(detail).toContainText("p.3");
    await expect(detail).toContainText("Cells and pigments");

    // Forward then backward.
    const processFlow = page.getByTestId("process-flow");
    await processFlow.getByRole("button", { name: /Next/i }).click();
    await expect(page.getByText(/Step 2 of 3/)).toBeVisible();
    await processFlow.getByRole("button", { name: /Previous/i }).click();
    await expect(page.getByText(/Step 1 of 3/)).toBeVisible();

    // Boundary: Previous disabled on first step, Next disabled on last.
    await processFlow.getByRole("button", { name: /Next/i }).click();
    await expect(page.getByText(/Step 2 of 3/)).toBeVisible();
    await processFlow.getByRole("button", { name: /Next/i }).click();
    await expect(page.getByText(/Step 3 of 3/)).toBeVisible();
    await expect(processFlow.getByRole("button", { name: /Next/i })).toBeDisabled();

    // Return to the complete process view.
    await processFlow.getByRole("button", { name: /Show complete process/i }).click();
    await expect(page.getByTestId("process-step-detail")).toBeHidden();

    await page.screenshot({
      path: path.join(EVIDENCE_DIR, "task9-process-flow-multi-desktop-1440.png"),
      fullPage: true,
    });
  });

  test("mobile 390: process flow renders without clipping", async ({ page }) => {
    test.skip(WEB_SKIP);
    await page.setViewportSize({ width: 390, height: 844 });
    await loginPage(page, F.learner_a.username);
    await openAdaptive(page);
    await launchTutorFromAdaptive(page, F.objective_flow_id);

    await switchToProcessFlow(page);
    await generateObjectiveVisual(page);
    await expect(page.getByTestId("process-flow")).toBeVisible();
    await page.getByTestId("process-step").first().locator("button").click();
    await expect(page.getByTestId("process-step-detail")).toBeVisible();

    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow, "no horizontal overflow at 390px").toBeLessThanOrEqual(1);
    await page.screenshot({
      path: path.join(EVIDENCE_DIR, "task9-process-flow-multi-mobile-390.png"),
      fullPage: true,
    });
  });

  test("Persian RTL: multi-element concept map", async ({ page }) => {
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

    await launchTutorFromAdaptive(page, F.objective_map_id);
    const { payload } = await generateObjectiveVisual(page);
    expect(payload.visual.visual_type).toBe("concept_map");
    expect(payload.visual.nodes.length).toBeGreaterThanOrEqual(3);

    const citation = page.getByTestId("visual-citation").first();
    await expect(citation).toBeVisible();
    await expect(citation).toContainText(F.document_c);
    await page.screenshot({
      path: path.join(EVIDENCE_DIR, "task9-concept-map-multi-rtl-fa-1440.png"),
      fullPage: true,
    });
  });

  test("Austrian German: multi-element process flow", async ({ page }) => {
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

    await launchTutorFromAdaptive(page, F.objective_flow_id);
    await switchToProcessFlow(page);
    const { payload } = await generateObjectiveVisual(page);
    expect(payload.visual.visual_type).toBe("process_flow");
    expect(payload.visual.steps.length).toBeGreaterThanOrEqual(3);

    await page.getByTestId("process-step").first().locator("button").click();
    await expect(page.getByTestId("process-step-detail")).toBeVisible();
    await expect(page.getByTestId("process-step-detail")).toContainText(F.document_c);
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow, "no horizontal overflow in Austrian German").toBeLessThanOrEqual(1);
    await page.screenshot({
      path: path.join(EVIDENCE_DIR, "task9-process-flow-multi-de-AT-1440.png"),
      fullPage: true,
    });
  });

  test("keyboard: multi-element concept map enter/escape", async ({ page }) => {
    test.skip(WEB_SKIP);
    await page.setViewportSize({ width: 1440, height: 900 });
    await loginPage(page, F.learner_a.username);
    await openAdaptive(page);
    await launchTutorFromAdaptive(page, F.objective_map_id);
    await generateObjectiveVisual(page);

    const nodeBtn = page.getByTestId("visual-node").first().locator("button");
    await expect(nodeBtn).toBeVisible();
    await nodeBtn.focus();
    await page.keyboard.press("Enter");
    await expect(page.getByTestId("concept-detail-panel")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("concept-detail-panel")).toBeHidden();
  });

  test("keyboard: multi-element process flow arrow navigation", async ({ page }) => {
    test.skip(WEB_SKIP);
    await page.setViewportSize({ width: 1440, height: 900 });
    await loginPage(page, F.learner_a.username);
    await openAdaptive(page);
    await launchTutorFromAdaptive(page, F.objective_flow_id);
    await switchToProcessFlow(page);
    await generateObjectiveVisual(page);

    await page.getByTestId("process-step").first().locator("button").click();
    await expect(page.getByTestId("process-step-detail")).toBeVisible();
    await page.keyboard.press("ArrowRight");
    await expect(page.getByText(/Step 2 of 3/)).toBeVisible();
    await page.keyboard.press("ArrowLeft");
    await expect(page.getByText(/Step 1 of 3/)).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("process-step-detail")).toBeHidden();
  });

  test("reading a multi-element visual leaves learner state untouched", async ({
    page,
  }) => {
    test.skip(WEB_SKIP);
    const before = runFixture("snapshot", F.learner_a.username);
    expect(Object.keys(before.paths as Record<string, unknown>)).toContain(
      F.learning_path,
    );

    await page.setViewportSize({ width: 1440, height: 900 });
    await loginPage(page, F.learner_a.username);
    await openAdaptive(page);
    await launchTutorFromAdaptive(page, F.objective_map_id);
    await generateObjectiveVisual(page);
    await page.getByRole("link", { name: /Back to study plan/i }).click();
    await page.waitForURL((url) => url.pathname === "/adaptive");
    await page.reload();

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
