/**
 * Live end-to-end acceptance for Phase 4.22: evidence-grounded Comparison Matrix
 * generation from the authenticated backend.
 *
 * Everything runs against a real FastAPI process and a real Next.js frontend.
 * The course data is seeded through the product's own stores
 * (``tests/e2e_fixtures/tutor_comparison_fixture.py``) and the matrix is
 * produced by the real backend builders — never by a frontend fixture.
 *
 * Run:
 *   DEEPTUTOR_HOME=<runtime home> \\
 *   E2E_LIVE_API=http://127.0.0.1:8130 \\
 *   E2E_LIVE_WEB=http://localhost:3000 \\
 *   npx playwright test --project=live-e2e tests/e2e-live/tutor-comparison.live.ts --reporter=list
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
  course_comp: string;
  revision: number;
  objective_comp_id: string;
  objective_comp_text: string;
  document_bio: string;
  document_chem: string;
  digest_bio: string;
  digest_chem: string;
  chunk_photo_light: string;
  chunk_photo_energy: string;
  chunk_photo_location: string;
  chunk_resp_light: string;
  chunk_resp_energy: string;
  chunk_resp_location: string;
  chunk_chem_sugar: string;
  learning_path: string;
}

function runFixture(
  command: "seed" | "snapshot" | "clear_interactions",
  username?: string,
): Record<string, unknown> {
  const args = [
    "-m",
    "tests.e2e_fixtures.tutor_comparison_fixture",
    command,
  ];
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

const FORBIDDEN_KEYS = [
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

function scanForbidden(value: unknown, found: string[] = []): string[] {
  if (Array.isArray(value)) {
    for (const entry of value) scanForbidden(entry, found);
  } else if (value && typeof value === "object") {
    for (const [key, nested] of Object.entries(value as Record<string, unknown>)) {
      if (FORBIDDEN_KEYS.includes(key)) found.push(key);
      scanForbidden(nested, found);
    }
  }
  return found;
}

async function chooseBodyForComparison(page: Page, body: string): Promise<void> {
  await page
    .locator('input[type="radio"]')
    .filter({ has: undefined })
    .first()
    .waitFor({ state: "visible", timeout: 20_000 });
  const option = page.locator("label", { hasText: body });
  await expect(option, `an option with body ${body}`).toBeVisible();
  await option.locator('input[type="radio"]').check();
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
  return page.locator(
    `[data-testid="course-objective-card"][data-objective-id="${objectiveId}"]`,
  );
}

async function launchTutorFromAdaptive(page: Page, objectiveId: string): Promise<void> {
  const card = objectiveCard(page, objectiveId);
  await expect(card).toBeVisible({ timeout: 20_000 });
  await card.getByTestId("open-visual-tutor").click();
  await page.waitForURL((url) => url.pathname === "/tutor");
  await expect(page.getByTestId("objective-text")).toBeVisible({ timeout: 30_000 });
  const url = new URL(page.url());
  expect(url.searchParams.get("course_id")).toBe(F.course_comp);
  expect(url.searchParams.get("objective_id")).toBe(objectiveId);
  expect(url.searchParams.get("revision_id")).toBe(String(F.revision));
  expect(url.searchParams.get("from")).toBe("adaptive");
}

async function switchToComparisonMatrix(page: Page) {
  await page.getByRole("menuitemradio", { name: "Comparison matrix" }).click();
  await expect(
    page.getByRole("menuitemradio", { name: "Comparison matrix" }),
  ).toHaveAttribute("aria-checked", "true");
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
  const payload = (await response.json()) as {
    visual: {
      visual_type: string;
      entities: Array<{ id: string; label: string }>;
      dimensions: Array<{ id: string; label: string }>;
      cells: Array<{
        entity_id: string;
        dimension_id: string;
        value: string;
        citation?: {
          chunk_id: string;
          document_title: string;
          page: number | null;
          section_title: string;
        };
      }>;
    };
  };
  return { response, payload };
}

// ==== API-level contract ====================================================

test.describe("tutor comparison matrix API", () => {
  test.beforeAll(() => {
    test.skip(API_SKIP, "E2E_LIVE_API unset: live suite is opt-in");
  });

  test("two entities, five dimensions, grounded cells and multi-source citation", async ({
    playwright,
  }) => {
    test.skip(API_SKIP);
    const ctx = await playwright.request.newContext({ baseURL: API });
    await loginApi(ctx, F.learner_a.username);
    const response = await ctx.post("/api/tutor/visual", {
      data: {
        course_id: F.course_comp,
        revision_id: String(F.revision),
        objective_id: F.objective_comp_id,
        visual_type: "comparison_matrix",
        title: "Cell energy comparison",
      },
    });
    expect(response.status()).toBe(200);
    const visual = (await response.json()).visual;
    expect(visual.visual_type).toBe("comparison_matrix");

    const entityIds = visual.entities.map((e: { id: string }) => e.id);
    expect(entityIds).toContain("c_photo");
    expect(entityIds).toContain("c_respiration");
    expect(visual.entities).toHaveLength(2);

    const dimensionIds = visual.dimensions.map((d: { id: string }) => d.id);
    expect(dimensionIds).toContain("d_light");
    expect(dimensionIds).toContain("d_energy");
    expect(dimensionIds).toContain("d_location");
    expect(dimensionIds).toContain("d_chemistry");
    //: "Historical origin" has no supporting evidence -> dimension dropped
    //: by Phase 4.23 dimension eligibility.
    expect(dimensionIds).not.toContain("d_history");

    const cells = visual.cells as Array<{
      entity_id: string;
      dimension_id: string;
      value: string;
      citation?: { chunk_id: string; document_title: string };
    }>;
    expect(cells.length).toBeGreaterThanOrEqual(5);
    for (const cell of cells) {
      expect(cell.value).toBeTruthy();
      expect(cell.citation).toBeTruthy();
      expect(cell.citation!.chunk_id).toBeTruthy();
      expect(JSON.stringify(cell.citation)).not.toContain("/etc/passwd");
    }

    // Multi-source cell: Photosynthesis x Chemical formula cites chemistry.
    const chemCell = cells.find(
      (c) => c.entity_id === "c_photo" && c.dimension_id === "d_chemistry",
    );
    expect(chemCell).toBeTruthy();
    expect(chemCell!.citation!.chunk_id).toBe(F.chunk_chem_sugar);
    expect(chemCell!.citation!.document_title).toBe(F.document_chem);

    // Cross-owner isolation: learner B cannot see this course.
    const other = await playwright.request.newContext({ baseURL: API });
    await loginApi(other, F.learner_b.username);
    const forbidden = await other.post("/api/tutor/visual", {
      data: {
        course_id: F.course_comp,
        revision_id: String(F.revision),
        objective_id: F.objective_comp_id,
        visual_type: "comparison_matrix",
        title: "Cell energy comparison",
      },
    });
    expect(forbidden.status()).toBe(404);
    await other.dispose();
    await ctx.dispose();
  });

  test("missing cells stay explicitly missing", async ({ playwright }) => {
    test.skip(API_SKIP);
    const ctx = await playwright.request.newContext({ baseURL: API });
    await loginApi(ctx, F.learner_a.username);
    const response = await ctx.post("/api/tutor/visual", {
      data: {
        course_id: F.course_comp,
        revision_id: String(F.revision),
        objective_id: F.objective_comp_id,
        visual_type: "comparison_matrix",
        title: "Cell energy comparison",
      },
    });
    expect(response.status()).toBe(200);
    const cells = (await response.json()).visual.cells as Array<{
      entity_id: string;
      dimension_id: string;
    }>;
    const present = new Set(cells.map((c) => `${c.entity_id}|${c.dimension_id}`));
    // No source covers history, and the chemistry source says nothing about
    // respiration's formula: both cells stay absent.
    expect(present.has("c_respiration|d_history")).toBe(false);
    expect(present.has("c_photo|d_history")).toBe(false);
    expect(present.has("c_respiration|d_chemistry")).toBe(false);
    await ctx.dispose();
  });
});

// ==== Real browser journeys =================================================

test.describe("tutor comparison matrix browser", () => {
  test.beforeAll(() => {
    test.skip(WEB_SKIP, "E2E_LIVE_WEB unset: browser journey is opt-in");
  });

  test("desktop 1440: matrix — entities, dimensions, cells, cell selection, citations", async ({
    page,
  }) => {
    test.skip(WEB_SKIP);
    await page.setViewportSize({ width: 1440, height: 900 });
    await loginPage(page, F.learner_a.username);
    await openAdaptive(page);
    await expect(objectiveCard(page, F.objective_comp_id)).toBeVisible({
      timeout: 20_000,
    });
    await launchTutorFromAdaptive(page, F.objective_comp_id);

    await switchToComparisonMatrix(page);
    const { payload } = await generateObjectiveVisual(page);
    expect(payload.visual.visual_type).toBe("comparison_matrix");
    expect(payload.visual.entities.length).toBeGreaterThanOrEqual(2);
    expect(payload.visual.dimensions.length).toBeGreaterThanOrEqual(3);

    await expect(page.getByTestId("comparison-matrix")).toBeVisible();
    const cells = page.getByTestId("comparison-cell");
    // The matrix renders every entity x dimension position; unsupported cells
    // stay empty ("not stated") rather than being omitted.
    expect(await cells.count()).toBe(
      payload.visual.entities.length * payload.visual.dimensions.length,
    );
    // Seven of the ten positions carry grounded evidence.
    expect(payload.visual.cells.length).toBe(7);

    // Both entity column headers render.
    await expect(page.getByText("Photosynthesis", { exact: true })).toBeVisible();
    await expect(page.getByText("Cellular Respiration", { exact: true })).toBeVisible();
    // Dimension row headers render.
    await expect(page.getByText("Light requirement", { exact: true })).toBeVisible();
    await expect(page.getByText("Chemical formula", { exact: true })).toBeVisible();

    // Select the Photosynthesis x Light requirement cell.
    const photoLight = page.getByRole("button", {
      name: /Photosynthesis, Light requirement:/,
    }).first();
    await expect(photoLight).toBeVisible();
    await photoLight.click();
    await expect(page.getByTestId("comparison-cell-detail")).toBeVisible();
    await expect(page.getByText(/Biology Basics/)).toBeVisible();

    // Select a different cell: citation isolation.
    const respEnergy = page.getByRole("button", {
      name: /Cellular Respiration, Energy product:/,
    }).first();
    await expect(respEnergy).toBeVisible();
    await respEnergy.click();
    await expect(page.getByTestId("comparison-cell-detail")).toBeVisible();
    await expect(page.getByRole("heading", { name: "Cellular Respiration" })).toBeVisible();

    // A missing cell is not fabricated: it renders as not-stated.
    expect(await page.getByText("Not stated in the source").count()).toBeGreaterThan(0);

    // Clear selection restores the complete matrix.
    await page.getByRole("button", { name: /Clear selection/i }).click();
    await expect(page.getByTestId("comparison-cell-detail")).toBeHidden();

    await page.screenshot({
      path: path.join(EVIDENCE_DIR, "task10-comparison-matrix-desktop-1440.png"),
      fullPage: true,
    });
  });

  test("mobile 390: matrix renders without clipping", async ({ page }) => {
    test.skip(WEB_SKIP);
    await page.setViewportSize({ width: 390, height: 844 });
    await loginPage(page, F.learner_a.username);
    await openAdaptive(page);
    await launchTutorFromAdaptive(page, F.objective_comp_id);

    await switchToComparisonMatrix(page);
    await generateObjectiveVisual(page);
    await expect(page.getByTestId("comparison-matrix")).toBeVisible();
    const cells = page.getByTestId("comparison-cell");
    expect(await cells.count()).toBeGreaterThan(0);
    await page.getByRole("button", { name: /Photosynthesis, Light requirement:/ }).first().click();
    await expect(page.getByTestId("comparison-cell-detail")).toBeVisible();

    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow, "no horizontal overflow at 390px").toBeLessThanOrEqual(1);
    await page.screenshot({
      path: path.join(EVIDENCE_DIR, "task10-comparison-matrix-mobile-390.png"),
      fullPage: true,
    });
  });

  test("Persian RTL: comparison matrix", async ({ page }) => {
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

    await launchTutorFromAdaptive(page, F.objective_comp_id);
    await switchToComparisonMatrix(page);
    const { payload } = await generateObjectiveVisual(page);
    expect(payload.visual.visual_type).toBe("comparison_matrix");
    expect(payload.visual.entities.length).toBeGreaterThanOrEqual(2);
    await expect(page.getByTestId("comparison-matrix")).toBeVisible();
    await page.screenshot({
      path: path.join(EVIDENCE_DIR, "task10-comparison-matrix-rtl-fa-1440.png"),
      fullPage: true,
    });
  });

  test("Austrian German: comparison matrix", async ({ page }) => {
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

    await launchTutorFromAdaptive(page, F.objective_comp_id);
    await switchToComparisonMatrix(page);
    const { payload } = await generateObjectiveVisual(page);
    expect(payload.visual.visual_type).toBe("comparison_matrix");
    expect(payload.visual.entities.length).toBeGreaterThanOrEqual(2);
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow, "no horizontal overflow in Austrian German").toBeLessThanOrEqual(1);
    await page.screenshot({
      path: path.join(EVIDENCE_DIR, "task10-comparison-matrix-de-AT-1440.png"),
      fullPage: true,
    });
  });

  test("keyboard: comparison matrix enter/escape", async ({ page }) => {
    test.skip(WEB_SKIP);
    await page.setViewportSize({ width: 1440, height: 900 });
    await loginPage(page, F.learner_a.username);
    await openAdaptive(page);
    await launchTutorFromAdaptive(page, F.objective_comp_id);
    await switchToComparisonMatrix(page);
    await generateObjectiveVisual(page);

    const firstCell = page.getByRole("button", {
      name: /Photosynthesis, Light requirement:/,
    }).first();
    await expect(firstCell).toBeVisible();
    await firstCell.focus();
    await page.keyboard.press("Enter");
    await expect(page.getByTestId("comparison-cell-detail")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("comparison-cell-detail")).toBeHidden();
  });

  test("reading a comparison matrix leaves learner state untouched", async ({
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
    await launchTutorFromAdaptive(page, F.objective_comp_id);
    await switchToComparisonMatrix(page);
    await generateObjectiveVisual(page);
    await page.getByRole("button", { name: /Photosynthesis, Light requirement:/ }).first().click();
    await expect(page.getByTestId("comparison-cell-detail")).toBeVisible();
    await page.getByRole("link", { name: /Back to study plan/i }).click();
    await page.waitForURL((url) => url.pathname === "/adaptive");
    await page.reload();

    const after = runFixture("snapshot", F.learner_a.username);
    expect(after.paths).toEqual(before.paths);
    expect(after.courses).toEqual(before.courses);
    expect(after.chunk_count).toEqual(before.chunk_count);
    const pathState = (before.paths as Record<string, { mastery_levels: unknown }>)[
      F.learning_path
    ];
    expect(pathState.mastery_levels).toEqual({ kp1: 0.42 });
  });

  test("comparison matrix cell starts guided practice for the resolved knowledge point", async ({
    page,
  }) => {
    test.skip(WEB_SKIP || API_SKIP);
    runFixture("clear_interactions");
    await page.setViewportSize({ width: 1440, height: 900 });

    await loginPage(page, F.learner_a.username);
    await openAdaptive(page);
    await launchTutorFromAdaptive(page, F.objective_comp_id);
    await switchToComparisonMatrix(page);
    const { payload } = await generateObjectiveVisual(page);

    // Identify a real, supported Photosynthesis x Light requirement cell.
    const cells = payload.visual.cells as Array<{
      entity_id: string;
      dimension_id: string;
      value: string;
      status: string;
      citation?: { chunk_id: string; document_title: string };
    }>;
    const photoLight = cells.find(
      (c) => c.entity_id === "c_photo" && c.dimension_id === "d_light",
    );
    expect(photoLight, "Photosynthesis x Light requirement cell exists").toBeTruthy();
    expect(photoLight!.status).toBe("supported");
    expect(photoLight!.citation).toBeTruthy();

    // Select the cell.
    const cellButton = page.getByRole("button", {
      name: /Photosynthesis, Light requirement:/,
    }).first();
    await expect(cellButton).toBeVisible();
    await cellButton.click();
    await expect(page.getByTestId("comparison-cell-detail")).toBeVisible();

    // Click the real Practice action associated with that cell.
    const practiceBtn = page
      .getByTestId("comparison-cell-detail")
      .getByRole("button", { name: /Practice|üb|تمرین/ });
    await expect(practiceBtn).toBeVisible();

    // Capture the real start response.
    const [startResponse] = await Promise.all([
      page.waitForResponse(
        (candidate) =>
          candidate.url().includes("/api/tutor/practice/start") &&
          candidate.request().method() === "POST",
      ),
      practiceBtn.click(),
    ]);
    expect(startResponse.status(), "practice start status").toBe(200);
    const startBody = await startResponse.json();

    // The resolved Objective is the expected Objective.
    expect(startBody.session.objective.id).toBe("kp1");
    expect(startBody.session.objective.name).toBe("Photosynthesis");
    // The returned question belongs to the expected Knowledge Point.
    expect(startBody.session.question.objective.id).toBe("kp1");
    expect(startBody.session.question.objective.name).toBe("Photosynthesis");
    // It is a fresh selection, not an unrelated resumed session.
    expect(startBody.session.kind).toBe("selected");
    // No answer key or grading metadata is exposed before submission.
    expect(scanForbidden(startBody)).toEqual([]);

    // The panel loads with the question (fresh start, not a resumed session).
    await expect(page.locator("#guided-practice-heading")).toBeVisible({
      timeout: 20_000,
    });

    // Submit the correct answer through the actual UI.
    const correctBody = "Photosynthesis converts light energy into chemical energy.";
    await chooseBodyForComparison(page, correctBody);
    await page.getByRole("button", { name: /Submit answer/ }).click();
    const feedback = page.locator('[role="status"]');
    await expect(feedback).toBeVisible({ timeout: 20_000 });
    await expect(feedback).toContainText(/Correct/i);
    await expect(page.getByRole("button", { name: /Submit answer/ })).toHaveCount(0);

    await page.screenshot({
      path: path.join(EVIDENCE_DIR, "phase4255-matrix-practice-success-1440.png"),
      fullPage: true,
    });
  });

  test("cross-user: learner B cannot access learner A's matrix or start its practice", async ({
    page,
    playwright,
  }) => {
    test.skip(WEB_SKIP || API_SKIP);
    runFixture("clear_interactions");

    // Learner B tries to read learner A's course context (should be refused).
    const b = await playwright.request.newContext({ baseURL: API });
    await loginApi(b, F.learner_b.username);

    const foreignContext = await b.post("/api/tutor/context", {
      data: {
        course_id: F.course_comp,
        revision_id: String(F.revision),
        objective_id: F.objective_comp_id,
      },
    });
    expect([403, 404], "foreign course context is denied").toContain(
      foreignContext.status(),
    );

    const foreignVisual = await b.post("/api/tutor/visual", {
      data: {
        course_id: F.course_comp,
        revision_id: String(F.revision),
        objective_id: F.objective_comp_id,
        visual_type: "comparison_matrix",
        title: "Learner B attempted matrix",
      },
    });
    expect([403, 404], "foreign visual is denied").toContain(
      foreignVisual.status(),
    );

    // Learner B tries to start practice from learner A's matrix cell.
    const foreignStart = await b.post("/api/tutor/practice/start", {
      data: {
        course_id: F.course_comp,
        revision_id: String(F.revision),
        objective_id: F.objective_comp_id,
        visual_element_id: "c_photo",
        visual_element_type: "entity",
      },
    });
    expect([403, 404], "foreign practice start is denied").toContain(
      foreignStart.status(),
    );

    // Learner B's browser cannot reach learner A's tutor page.
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto(`${WEB}/login`);
    await page.locator("#username").fill(F.learner_b.username);
    await page.locator("#password").fill(F.learner_b.password);
    await page.locator('form button[type="submit"]').click();
    await page.waitForURL((url) => !url.pathname.startsWith("/login"), {
      timeout: 30_000,
    });
    await page.goto(
      `${WEB}/tutor?course_id=${encodeURIComponent(F.course_comp)}&objective_id=${encodeURIComponent(
        F.objective_comp_id,
      )}&revision_id=${String(F.revision)}`,
    );
    // Learner B should not see learner A's objective visual.
    await expect(
      page.getByTestId("objective-text"),
    ).not.toBeVisible({ timeout: 10_000 });

    await b.dispose();
  });
});
