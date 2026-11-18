/**
 * Live end-to-end acceptance for Phase 4.23 grounding quality: comparison
 * matrix conflict / negation / missing behaviour against a real backend and
 * frontend.
 *
 * Run:
 *   DEEPTUTOR_HOME=<runtime home> \
 *   E2E_LIVE_API=http://127.0.0.1:8130 \
 *   E2E_LIVE_WEB=http://localhost:3000 \
 *   npx playwright test --project=live-e2e tests/e2e-live/tutor-grounding.live.ts --reporter=list
 */
import path from "node:path";

import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

const API = process.env.E2E_LIVE_API || "";
const WEB = process.env.E2E_LIVE_WEB || "";
const API_SKIP = !API;
const WEB_SKIP = !WEB;

const REPO_ROOT = path.resolve(__dirname, "..", "..", "..");
const RUNTIME_HOME =
  process.env.DEEPTUTOR_HOME || path.join(REPO_ROOT, ".tmp-e2e-home");

interface Fixture {
  learner_a: { username: string; password: string };
  learner_b: { username: string; password: string };
  course_ground: string;
  revision: number;
  objective_comp_id: string;
  document_a: string;
  document_b: string;
  digest_a: string;
  digest_b: string;
  chunk_resp_location_mito: string;
  chunk_resp_location_cyto: string;
  chunk_resp_light: string;
  chunk_photo_formula: string;
}

function runFixture(command: string): Record<string, unknown> {
  const { execFileSync } = require("node:child_process");
  const output = execFileSync(process.env.PYTHON || "python", [
    "-m",
    "tests.e2e_fixtures.tutor_grounding_fixture",
    command,
  ], {
    cwd: REPO_ROOT,
    env: { ...process.env, DEEPTUTOR_HOME: RUNTIME_HOME, PYTHONIOENCODING: "utf-8", PYTHONUTF8: "1" },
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
  return (await response.json()) as { visual: unknown };
}

// ==== API-level contract ====================================================

test.describe("tutor grounding matrix API", () => {
  test.beforeAll(() => {
    test.skip(API_SKIP, "E2E_LIVE_API unset: live suite is opt-in");
  });

  test("negation preserved, conflict explicit, missing stays missing", async ({
    playwright,
  }) => {
    test.skip(API_SKIP);
    const ctx = await playwright.request.newContext({ baseURL: API });
    await loginApi(ctx, F.learner_a.username);
    const response = await ctx.post("/api/tutor/visual", {
      data: {
        course_id: F.course_ground,
        revision_id: String(F.revision),
        objective_id: F.objective_comp_id,
        visual_type: "comparison_matrix",
        title: "Cell energy grounding",
      },
    });
    expect(response.status()).toBe(200);
    const visual = (await response.json()).visual as {
      visual_type: string;
      entities: Array<{ id: string; label: string }>;
      dimensions: Array<{ id: string; label: string }>;
      cells: Array<{
        entity_id: string;
        dimension_id: string;
        value: string;
        status: string;
        citation?: { chunk_id: string; document_title: string; page: number | null };
        values?: Array<{
          value: string;
          citation?: { chunk_id: string; document_title: string; page: number | null };
        }>;
      }>;
    };
    expect(visual.visual_type).toBe("comparison_matrix");

    const entityIds = visual.entities.map((e) => e.id);
    expect(entityIds).toContain("c_photo");
    expect(entityIds).toContain("c_resp");
    expect(entityIds).toContain("c_comb");

    //: "Historical origin" has no evidence -> dimension dropped.
    const dimensionIds = visual.dimensions.map((d) => d.id);
    expect(dimensionIds).toContain("b_light");
    expect(dimensionIds).toContain("b_energy");
    expect(dimensionIds).toContain("b_location");
    expect(dimensionIds).toContain("b_formula");

    const cells = visual.cells as Array<{
      entity_id: string;
      dimension_id: string;
      value: string;
      status: string;
      citation?: { chunk_id: string; document_title: string; page: number | null };
      values?: Array<{
        value: string;
        citation?: { chunk_id: string; document_title: string; page: number | null };
      }>;
    }>;
    const byKey = new Map(
      cells.map((c) => [`${c.entity_id}|${c.dimension_id}`, c]),
    );

    //: Scenario D - negation preserved, never flipped to positive.
    const respLight = byKey.get("c_resp|b_light");
    expect(respLight).toBeTruthy();
    expect(respLight!.status).toBe("supported");
    expect(respLight!.value).toBe("Cellular respiration does not need light.");

    //: Scenario E + G - conflict with both document identities preserved.
    const respLocation = byKey.get("c_resp|b_location");
    expect(respLocation!.status).toBe("conflict");
    const conflictValues = respLocation!.values!.map((v) => v.value);
    expect(conflictValues).toContain("Cellular respiration location is the mitochondria.");
    expect(conflictValues).toContain("Cellular respiration location is the cytoplasm.");
    const docs = respLocation!.values!.map((v) => v.citation!.document_title);
    expect(docs).toContain(F.document_a);
    expect(docs).toContain(F.document_b);
    //: Same page (3), same section id, different digest -> distinct citations.
    const pages = respLocation!.values!.map((v) => v.citation!.page);
    expect(pages).toEqual([3, 3]);

    //: Scenario B - Combustion mentioned, no usable property -> all missing.
    for (const dim of ["b_light", "b_energy", "b_location", "b_formula"]) {
      expect(byKey.has(`c_comb|${dim}`)).toBe(false);
    }

    //: Cross-owner isolation.
    const other = await playwright.request.newContext({ baseURL: API });
    await loginApi(other, F.learner_b.username);
    const forbidden = await other.post("/api/tutor/visual", {
      data: {
        course_id: F.course_ground,
        revision_id: String(F.revision),
        objective_id: F.objective_comp_id,
        visual_type: "comparison_matrix",
        title: "Cell energy grounding",
      },
    });
    expect(forbidden.status()).toBe(404);
    await other.dispose();
    await ctx.dispose();
  });
});

// ==== Real browser journey ==================================================

test.describe("tutor grounding matrix browser", () => {
  test.beforeAll(() => {
    test.skip(WEB_SKIP, "E2E_LIVE_WEB unset: browser journey is opt-in");
  });

  test("desktop 1440: conflict cell renders distinctly with both citations", async ({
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
    await generateObjectiveVisual(page);
    await expect(page.getByTestId("comparison-matrix")).toBeVisible();

    //: Negation cell.
    await expect(page.getByText(/does not need light/)).toBeVisible();
    //: Missing cells render not-stated (Combustion has no usable property).
    await expect(
      page.getByText("Not stated in the source").first(),
    ).toBeVisible();
    //: Conflict cell renders distinctly.
    await expect(page.getByText("Conflicting evidence")).toBeVisible();

    //: Select the conflict cell -> both values + both document-scoped citations.
    await page
      .getByRole("button", { name: /Cellular Respiration, Location:/ })
      .first()
      .click();
    await expect(page.getByTestId("comparison-cell-detail")).toBeVisible();
    await expect(page.getByText(/mitochondria/)).toBeVisible();
    await expect(page.getByText(/cytoplasm/)).toBeVisible();
    await expect(page.getByText(F.document_a)).toBeVisible();
    await expect(page.getByText(F.document_b)).toBeVisible();

    await page.screenshot({
      path: path.join(
        REPO_ROOT,
        "docs-for-user",
        "e2e-evidence",
        "task10-comparison-matrix-conflict-1440.png",
      ),
      fullPage: true,
    });
  });
});
