/**
 * Phase 4.42 — Course Factory practice authoring, end to end.
 *
 * The creator uploads a real PDF, builds and publishes a course through the
 * product's own UI, generates practice for a real published concept, edits and
 * approves the draft in the Course Practice panel, and then uses the published
 * item through the canonical practice path. Everything asserted here is read
 * back from the server: no test writes a PracticeItem directly and no test
 * seeds an item into SQLite.
 *
 * Deliberate boundaries, stated so the report can be honest about them:
 * - course structure/outline/lesson/publish steps drive the existing UI, which
 *   Phase 4.41 already proved; the new surfaces under test are the practice
 *   panel, readiness, provenance and learner availability;
 * - the learner half uses the same practice HTTP endpoints the Guided Practice
 *   UI calls, and asserts the answer key never appears before submission.
 */
import { expect, test } from "@playwright/test";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

import { REPO_ROOT, loginThroughForm, resolveHome, runFixture } from "./runtime";

const API = process.env.E2E_LIVE_API || "http://127.0.0.1:8331";
const WEB = process.env.E2E_LIVE_WEB || "http://127.0.0.1:3331";
const SUITE = "course-factory-practice-authoring";
const EVIDENCE = process.env.E2E_EVIDENCE_DIR
  ? path.resolve(process.env.E2E_EVIDENCE_DIR)
  : path.resolve(REPO_ROOT, "docs-for-user", "e2e-evidence", "phase-4-42");

let USER = process.env.E2E_USER || "";
let OTHER = process.env.E2E_OTHER_USER || "";
let PASSWORD = process.env.E2E_PASSWORD || "";

let kbName = "";
let pdfFileName = "";
let courseId = "";
let moduleId = "";
let conceptId = "";
let knowledgePointId = "";
let pathId = "";
let draftId = "";
let secondDraftId = "";
let itemId = "";

test.describe.configure({ mode: "serial" });

function syntheticPdf(): Buffer {
  const pages: Array<[string, string[]]> = [
    [
      "Cellular respiration begins with glycolysis",
      [
        "Glycolysis splits one glucose molecule into two pyruvate molecules.",
        "Glycolysis takes place in the cytoplasm and needs no oxygen.",
        "Two ATP molecules are invested and four are produced during glycolysis.",
      ],
    ],
    [
      "The Krebs cycle releases carbon dioxide",
      [
        "The Krebs cycle runs inside the mitochondrial matrix of the cell.",
        "Carbon dioxide is released as the cycle oxidises acetyl groups.",
        "NADH and FADH2 carry electrons away from the Krebs cycle.",
      ],
    ],
  ];
  const esc = (s: string) => s.replace(/\\/g, "\\\\").replace(/\(/g, "\\(").replace(/\)/g, "\\)");
  const objects: string[] = [];
  const pageIds = pages.map((_, i) => 4 + 2 * i);
  objects.push("<< /Type /Catalog /Pages 2 0 R >>");
  objects.push(
    `<< /Type /Pages /Count ${pages.length} /Kids [${pageIds.map((id) => `${id} 0 R`).join(" ")}] >>`,
  );
  objects.push("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>");
  pages.forEach(([title, lines], i) => {
    objects.push(
      `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] ` +
        `/Resources << /Font << /F1 3 0 R >> >> /Contents ${pageIds[i] + 1} 0 R >>`,
    );
    const stream = ["BT", "/F1 16 Tf", "72 720 Td", `(${esc(title)}) Tj`, "/F1 12 Tf", "0 -28 Td"];
    for (const line of lines) stream.push(`(${esc(line)}) Tj`, "0 -20 Td");
    stream.push("ET");
    const body = stream.join("\n");
    objects.push(`<< /Length ${body.length} >>\nstream\n${body}\nendstream`);
  });
  let out = "%PDF-1.4\n";
  const offsets: number[] = [];
  objects.forEach((obj, idx) => {
    offsets.push(out.length);
    out += `${idx + 1} 0 obj\n${obj}\nendobj\n`;
  });
  const xref = out.length;
  out += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`;
  for (const off of offsets) out += `${String(off).padStart(10, "0")} 00000 n \n`;
  out += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
  return Buffer.from(out, "latin1");
}

test.beforeAll(async ({ playwright }) => {
  if (!USER || !OTHER || !PASSWORD) {
    const provisioned = runFixture(SUITE, "tests.e2e_fixtures.journey_fixture", ["provision"]);
    USER = String(provisioned.learner.username);
    OTHER = String(provisioned.learner_b.username);
    PASSWORD = String(provisioned.password);
  }
  const probe = await playwright.request.newContext({ baseURL: API });
  const status = await probe.get("/api/auth/status");
  await probe.dispose();
  expect(status.status()).toBe(200);
  test.info().annotations.push({
    type: "fixture",
    description: `creator ${USER}, other learner ${OTHER}, home ${resolveHome(SUITE)}`,
  });
});

async function loginPage(page: any, user = USER) {
  await page.goto(`${WEB}/login`, { waitUntil: "domcontentloaded" });
  const username = page.locator("#username");
  // Wait for *either* outcome instead of sampling the page once after a fixed
  // delay. The single 800ms check could observe a page that had not painted its
  // form yet, conclude "already authenticated", and skip the login entirely —
  // leaving the rest of the suite on a signed-out shell where no product button
  // can ever appear (the A1 timeout this phase investigates). An authenticated
  // visit really does redirect, so that path still returns without filling.
  const outcome = await Promise.race([
    username
      .waitFor({ state: "visible", timeout: 20000 })
      .then(() => "form" as const),
    page
      .waitForURL((u: URL) => !u.pathname.startsWith("/login"), { timeout: 20000 })
      .then(() => "redirect" as const),
  ]).catch(() => "timeout" as const);
  if (outcome === "redirect") return;
  if (outcome === "timeout") {
    throw new Error("login page neither showed #username nor redirected away");
  }
  // The form can paint and *then* be replaced by the authenticated redirect,
  // because the session check resolves after first paint. Submitting in that
  // window detaches the button under the click. If the page leaves /login at
  // any point, the session is already established and there is nothing to do.
  const leftLogin = () => !new URL(page.url()).pathname.startsWith("/login");
  try {
    await username.fill(user, { timeout: 10000 });
    await page.locator("#password").fill(PASSWORD, { timeout: 10000 });
    await page
      .locator('button[type="submit"]')
      .click({ timeout: 15000 })
      .catch(async (error: unknown) => {
        if (!leftLogin()) throw error;
      });
  } catch (error) {
    if (!leftLogin()) throw error;
  }
  await page.waitForURL((u: URL) => !u.pathname.startsWith("/login"), { timeout: 30000 });
}

async function acceptAge(page: any) {
  const ageBtn = page.getByRole("button", { name: /18 or older/i });
  if (await ageBtn.isVisible().catch(() => false)) await ageBtn.click();
}

/**
 * The review surface is on screen.
 *
 * "All courses" is rendered by the loaded branch only, and the `Loading…`
 * placeholder exists only while the authoritative read is in flight. Waiting
 * for both replaced a fixed 4s sleep that, on a freshly restarted backend, was
 * routinely shorter than the first course read (measured 4.1s). Every
 * `isVisible()` probe after that sleep then answered "no control" and the
 * lifecycle steps were skipped without a failure.
 */
async function waitForReviewSurface(page: any) {
  await expect(
    page.getByRole("link", { name: "All courses" }),
    "the course review surface is ready",
  ).toBeVisible({ timeout: 60000 });
  await expect(
    page.locator('main p[role="status"]').filter({ hasText: "Loading…" }),
    "the course read has completed",
  ).toHaveCount(0, { timeout: 60000 });
}

async function openCourse(page: any) {
  await loginPage(page);
  // Register the read before navigating: the surface fetches after hydration.
  const read = page.waitForResponse(
    (r: any) =>
      new URL(r.url()).pathname === `/api/course-factory/courses/${encodeURIComponent(courseId)}` &&
      r.request().method() === "GET",
    { timeout: 90000 },
  );
  await page.goto(`${WEB}/course-factory/${courseId}`, { waitUntil: "domcontentloaded" });
  expect((await read).status(), "the owner can read the course").toBe(200);
  await waitForReviewSurface(page);
  await acceptAge(page);
}

async function api(page: any, method: string, url: string, data?: unknown) {
  const response = await page.request.fetch(`${WEB}${url}`, {
    method,
    ...(data === undefined ? {} : { data }),
  });
  return { status: response.status(), body: await response.json().catch(() => null) };
}

/** The authoritative course document, read through the product proxy. */
async function courseState(page: any) {
  const response = await api(
    page,
    "GET",
    `/api/course-factory/courses/${encodeURIComponent(courseId)}`,
  );
  expect(response.status, "the course is readable").toBe(200);
  return response.body;
}

/**
 * Click a control the server says is allowed, wait for the request it issues,
 * then wait for the lifecycle transition that request must produce.
 *
 * A missing control now fails immediately with the step name instead of
 * silently skipping the step, and the transition is proven from the backend
 * rather than inferred from a sleep.
 */
async function lifecycleStep(
  page: any,
  options: {
    name: string | RegExp;
    exact?: boolean;
    path: RegExp;
    until: (body: any) => boolean;
    step: string;
    timeout?: number;
  },
) {
  const timeout = options.timeout ?? 240000;
  const button = page
    .getByRole("button", { name: options.name, exact: options.exact ?? false })
    .first();
  await expect(button, `${options.step}: the control must be offered`).toBeVisible({
    timeout: 60000,
  });
  await expect(button, `${options.step}: the control must be enabled`).toBeEnabled();
  const [response] = await Promise.all([
    page.waitForResponse(
      (r: any) => options.path.test(new URL(r.url()).pathname) && r.request().method() === "POST",
      { timeout },
    ),
    button.click(),
  ]);
  expect(response.status(), `${options.step}: the server must accept the request`).toBeLessThan(
    400,
  );
  await expect
    .poll(async () => options.until(await courseState(page)), {
      timeout,
      message: `${options.step}: the lifecycle must reach the next state`,
    })
    .toBe(true);
}

/**
 * Everything a failed publication attempt has to be explained by, sanitized:
 * no credential, no source text and no course prose is recorded.
 */
async function dumpPublicationEvidence(page: any, stage: string, extra: Record<string, unknown>) {
  const body = await courseState(page).catch(() => null);
  const controls = await page
    .locator("main button")
    .allTextContents()
    .catch(() => [] as string[]);
  const evidence = {
    stage,
    at: new Date().toISOString(),
    course_id: courseId,
    owner: USER,
    lifecycle_state: body?.state ?? null,
    revision_state: body?.revision?.state ?? null,
    structure_state: body?.structure_state ?? null,
    published_revision: body?.published_revision ?? null,
    allowed_actions: body?.allowed_actions ?? null,
    outline_approved_at: body?.revision?.approved_at ?? null,
    lessons: (body?.revision?.lessons ?? []).map((lesson: any) => ({
      id: lesson.id,
      module_id: lesson.module_id,
      state: lesson.state,
    })),
    jobs: (body?.jobs ?? []).map((job: any) => ({
      kind: job.kind,
      state: job.state,
      stage: job.stage,
      error_code: job.error_code,
    })),
    visible_controls: controls.map((text: string) => text.trim()).filter(Boolean),
    ...extra,
  };
  fs.mkdirSync(EVIDENCE, { recursive: true });
  const file = path.join(EVIDENCE, `publication-failure-${Date.now()}.json`);
  fs.writeFileSync(file, JSON.stringify(evidence, null, 2));
  return file;
}

test("A1: creator uploads an authorised source-only PDF", async ({ page }) => {
  test.setTimeout(240000);
  await page.setViewportSize({ width: 1440, height: 900 });
  await loginPage(page);
  await page.goto(`${WEB}/knowledge-bases`, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(1500);
  await acceptAge(page);
  await page.waitForTimeout(1500);
  const kc = page.getByRole("button", { name: /Knowledge Center/i });
  if (await kc.isVisible().catch(() => false)) await kc.click();
  await page.waitForTimeout(1500);

  await page.getByRole("button", { name: /New knowledge base/i }).first().click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible({ timeout: 15000 });

  kbName = `e2e442kb_${Date.now()}`;
  pdfFileName = `respiration_${Date.now()}.pdf`;
  await dialog.locator('input[placeholder*="project-papers"]').first().fill(kbName);
  const srcRadio = dialog.getByRole("radio", { name: /Sources only/i });
  await expect(srcRadio).toBeVisible({ timeout: 10000 });
  await srcRadio.click();
  await page.waitForTimeout(400);
  await dialog
    .locator('input[type="file"]')
    .first()
    .setInputFiles({ name: pdfFileName, mimeType: "application/pdf", buffer: syntheticPdf() });

  const createBtn = dialog.getByRole("button", { name: /^Create$/ });
  await expect(createBtn).toBeEnabled({ timeout: 10000 });
  const [created] = await Promise.all([
    page.waitForResponse(
      (r: any) => r.url().includes("/api/knowledge-bases") && r.request().method() === "POST",
      { timeout: 120_000 },
    ),
    createBtn.click(),
  ]);
  expect(created.status(), "the create request is accepted").toBeLessThan(300);

  await expect
    .poll(
      async () =>
        (await page.request.get(`${WEB}/api/knowledge-bases/${encodeURIComponent(kbName)}`)).status(),
      { timeout: 90_000, intervals: [1000, 2000, 5000] },
    )
    .toBe(200);
  await page.screenshot({ path: `${EVIDENCE}/a1-source-uploaded.png`, fullPage: true });
});

test("A2: course is created and published through the UI", async ({ page }) => {
  test.setTimeout(420000);
  await page.setViewportSize({ width: 1440, height: 900 });
  await loginPage(page);
  await page.goto(`${WEB}/course-factory`, { waitUntil: "domcontentloaded" });
  await acceptAge(page);
  await page.waitForTimeout(4000);

  const sourceRow = page.getByText(pdfFileName).first();
  await expect(sourceRow).toBeVisible({ timeout: 90000 });
  const checkbox = page.locator("label", { hasText: pdfFileName }).locator('input[type="checkbox"]').first();
  if (await checkbox.isVisible().catch(() => false)) await checkbox.click();
  await page.waitForTimeout(1500);
  // A disabled button is not a slow button: clicking it waits out the whole
  // test timeout. Say so immediately instead of hanging for minutes.
  const createCourse = page.getByRole("button", { name: /Create course/i }).first();
  await expect(createCourse, "the source is selectable").toBeEnabled({ timeout: 30000 });
  await createCourse.click();
  await page.waitForURL(/course-factory\/[^/?#]+/, { timeout: 60000 });
  const match = page.url().match(/course-factory\/([^/?#]+)/);
  expect(match, "the review page is reached").toBeTruthy();
  courseId = match![1];

  const consoleErrors: string[] = [];
  const publicationTraffic: string[] = [];
  page.on("console", (message: any) => {
    if (message.type() === "error") consoleErrors.push(message.text());
  });
  page.on("response", (response: any) => {
    const url = new URL(response.url());
    if (url.pathname.startsWith("/api/course-factory/") && response.request().method() !== "GET") {
      publicationTraffic.push(`${response.request().method()} ${url.pathname} -> ${response.status()}`);
    }
  });

  try {
    // Every step below proves its own transition. None of them is optional and
    // none of them is inferred from a sleep.
    await openCourse(page);
    await lifecycleStep(page, {
      name: /Extract remaining pages/i,
      path: /^\/api\/course-factory\/courses\/[^/]+\/extract$/,
      step: "extract pages",
      until: (body) => !body.allowed_actions.includes("extract_pages"),
    });

    await lifecycleStep(page, {
      name: /Detect structure/i,
      path: /^\/api\/course-factory\/courses\/[^/]+\/structure\/detect$/,
      step: "detect structure",
      until: (body) => body.allowed_actions.includes("approve_structure"),
    });

    await lifecycleStep(page, {
      name: /Approve structure/i,
      path: /^\/api\/course-factory\/courses\/[^/]+\/structure\/approve$/,
      step: "approve structure",
      until: (body) => body.structure_state === "approved",
    });

    await lifecycleStep(page, {
      name: /Propose an outline/i,
      path: /^\/api\/course-factory\/courses\/[^/]+\/outline\/generate$/,
      step: "propose outline",
      until: (body) => body.revision.state === "outline_needs_review",
    });

    await lifecycleStep(page, {
      name: /Approve outline/i,
      path: /^\/api\/course-factory\/courses\/[^/]+\/outline\/approve$/,
      step: "approve outline",
      until: (body) => body.revision.state === "outline_approved",
    });

    await lifecycleStep(page, {
      name: /Draft lessons/i,
      path: /^\/api\/course-factory\/courses\/[^/]+\/lessons\/generate$/,
      step: "draft lessons",
      until: (body) => body.revision.lessons.length > 0,
    });

    // Approve lessons one by one, each proven by its own request. The loop is
    // bounded by the backend's own pending count, not by a button count that
    // reads zero both before drafting finishes and after the last approval.
    for (let guard = 0; guard < 12; guard += 1) {
      const body = await courseState(page);
      if (body.revision.state === "approved") break;
      const pending = body.revision.lessons.filter((lesson: any) => lesson.state === "needs_review");
      expect(
        pending.length,
        "every lesson is either approved or explicitly waiting for review",
      ).toBeGreaterThan(0);
      await lifecycleStep(page, {
        name: /Approve lesson/i,
        path: /^\/api\/course-factory\/courses\/[^/]+\/lessons\/[^/]+\/approve$/,
        step: `approve lesson ${guard + 1}`,
        until: (next) =>
          next.revision.state === "approved" ||
          next.revision.lessons.filter((lesson: any) => lesson.state === "needs_review").length <
            pending.length,
      });
    }
    const approved = await courseState(page);
    expect(approved.revision.state, "the revision is approved before publication").toBe("approved");
    expect(approved.published_revision, "nothing is published before the publish step").toBe(0);

    await openCourse(page);
    // Publishing is a separate explicit transition and is two clicks: the first
    // opens the confirmation, the second dispatches the request. Both controls
    // are required — a missing one is a failure, not a skipped step.
    const publishControl = page
      .getByRole("button", { name: "Publish this revision", exact: true })
      .first();
    await expect(publishControl, "the publish control must be offered").toBeVisible({
      timeout: 60000,
    });
    await publishControl.click();

    const confirm = page.getByRole("button", { name: "Publish now", exact: true }).first();
    await expect(confirm, "the publish confirmation must appear").toBeVisible({ timeout: 15000 });
    const [published] = await Promise.all([
      page.waitForResponse(
        (r: any) =>
          /^\/api\/course-factory\/courses\/[^/]+\/publish$/.test(new URL(r.url()).pathname) &&
          r.request().method() === "POST",
        { timeout: 120000 },
      ),
      confirm.click(),
    ]);
    expect(published.status(), "the publish request is accepted").toBeLessThan(400);
    await expect
      .poll(async () => (await courseState(page)).published_revision, { timeout: 60000 })
      .toBeGreaterThan(0);
  } catch (error) {
    const file = await dumpPublicationEvidence(page, "a2-publication", {
      console_errors: consoleErrors,
      publication_traffic: publicationTraffic,
    });
    console.log("PUBLICATION EVIDENCE", file);
    throw error;
  }

  const published = await api(page, "GET", `/api/course-factory/courses/${encodeURIComponent(courseId)}`);
  expect(published.status).toBe(200);
  expect(published.body.published_revision, "the revision is published").toBeGreaterThan(0);
  expect(published.body.revision.state, "the published revision is the current one").toBe("published");
  const revision = published.body.published;
  expect(revision?.outline?.modules?.length, "the published revision has modules").toBeGreaterThan(0);
  moduleId = revision.outline.modules[0].id;
  conceptId = revision.outline.modules[0].concepts[0].id;
  test.info().annotations.push({ type: "concept", description: `${moduleId}/${conceptId}` });
  await page.screenshot({ path: `${EVIDENCE}/a2-course-published.png`, fullPage: true });
});

test("B1: practice is generated, edited and approved in the panel", async ({ page }) => {
  test.setTimeout(300000);
  await page.setViewportSize({ width: 1440, height: 900 });
  await openCourse(page);

  const panel = page.locator('[data-testid="course-practice-panel"]');
  await expect(panel).toBeVisible({ timeout: 30000 });
  const unit = panel.locator(`[data-testid="practice-unit"][data-concept-id="${conceptId}"]`);
  await expect(unit).toBeVisible({ timeout: 20000 });

  const before = await api(
    page,
    "GET",
    `/api/course-factory/courses/${encodeURIComponent(courseId)}/practice/readiness`,
  );
  expect(before.status).toBe(200);
  expect(before.body.with_published).toBe(0);
  knowledgePointId = (before.body.units ?? []).find((u: any) => u.concept_id === conceptId)?.knowledge_point_id ?? "";

  await unit.locator('[data-testid="practice-generate"]').click();
  const draft = unit.locator('[data-testid="practice-draft"]').first();
  await expect(draft).toBeVisible({ timeout: 120000 });
  draftId = (await draft.getAttribute("data-draft-id")) || "";
  expect(draftId).toBeTruthy();
  // Evidence is real: the draft shows the page it was grounded in.
  await expect(draft.locator('[data-testid="practice-evidence"]')).toBeVisible();

  await draft.locator('[data-testid="practice-edit"]').click();
  const promptBox = draft.locator('[data-testid="practice-edit-prompt"]');
  await expect(promptBox).toBeVisible();
  await promptBox.fill("Which process splits glucose into pyruvate in the cytoplasm?");
  await draft.locator('[data-testid="practice-save"]').click();
  await expect(panel.locator('[data-testid="practice-notice"]')).toBeVisible({ timeout: 30000 });
  await expect
    .poll(async () => (await unit.locator('[data-testid="practice-draft"]').first().textContent()) ?? "", {
      timeout: 30000,
    })
    .toContain("Which process splits glucose");

  await unit.locator('[data-testid="practice-draft"]').first().locator('[data-testid="practice-approve"]').click();
  await expect
    .poll(async () => {
      const report = await api(
        page,
        "GET",
        `/api/course-factory/courses/${encodeURIComponent(courseId)}/practice/readiness`,
      );
      return report.body?.with_published ?? 0;
    }, { timeout: 60000 })
    .toBe(1);
  await page.screenshot({ path: `${EVIDENCE}/b1-practice-approved.png`, fullPage: true });
});

test("B2: the persisted item keeps its provenance and has no duplicate", async ({ page }) => {
  test.setTimeout(120000);
  await openCourse(page);
  const readiness = await api(
    page,
    "GET",
    `/api/course-factory/courses/${encodeURIComponent(courseId)}/practice/readiness`,
  );
  expect(readiness.status).toBe(200);
  expect(readiness.body.with_published).toBe(1);
  // B1 generated two drafts and approved one, so a sibling draft may still be
  // awaiting review; that is its real state, not a defect. D1 is the test that
  // proves pending drafts are counted and never become coverage.
  const unit = (readiness.body.units ?? []).find((u: any) => u.concept_id === conceptId);
  expect(unit.state).toBe("published");
  expect(unit.published_count).toBe(1);
  pathId = readiness.body.path_id;
  // The KnowledgePoint only exists once the path does, which is when the first
  // draft is generated: reading it before that yields an empty id.
  knowledgePointId = unit.knowledge_point_id;
  expect(knowledgePointId, "the published item is bound to a KnowledgePoint").toBeTruthy();

  const drafts = await api(
    page,
    "GET",
    `/api/course-factory/courses/${encodeURIComponent(courseId)}/practice/drafts?include_closed=true`,
  );
  expect(drafts.status).toBe(200);
  const approved = (drafts.body.drafts ?? []).find((d: any) => d.draft_id === draftId);
  expect(approved.status).toBe("approved");
  itemId = approved.approved_item_id;
  expect(itemId).toBeTruthy();
  expect(approved.course_context.course_id).toBe(courseId);
  expect(approved.course_context.course_concept_id).toBe(conceptId);
  expect(approved.course_context.course_revision).toBe(readiness.body.course_revision);
});

test("B3: unsupported requests and foreign courses are refused", async ({ page, playwright }) => {
  test.setTimeout(120000);
  await openCourse(page);
  const extra = await api(
    page,
    "POST",
    `/api/course-factory/courses/${encodeURIComponent(courseId)}/practice/drafts`,
    {
      module_id: moduleId,
      concept_id: conceptId,
      language: "en",
      count: 1,
      request_id: `e2e-extra-${Date.now()}`,
      state: "published",
    },
  );
  expect(extra.status).toBe(422);

  const otherContext = await playwright.request.newContext({ baseURL: WEB });
  const login = await otherContext.post(`${WEB}/api/auth/login`, {
    data: { username: OTHER, password: PASSWORD },
  });
  expect(login.status()).toBe(200);
  const foreign = await otherContext.get(
    `${WEB}/api/course-factory/courses/${encodeURIComponent(courseId)}/practice/readiness`,
  );
  // A foreign course is never served. The authorization boundary may use a
  // non-disclosing 404 or an authenticated 403; both are the documented
  // Product contract and neither grants cross-account sharing.
  expect([403, 404]).toContain(foreign.status());
  const foreignDrafts = await otherContext.get(
    `${WEB}/api/course-factory/courses/${encodeURIComponent(courseId)}/practice/drafts`,
  );
  expect([403, 404]).toContain(foreignDrafts.status());
  await otherContext.dispose();
});

test("C1: the published item reaches Guided Practice without its answer key", async ({ page }) => {
  test.setTimeout(180000);
  await openCourse(page);
  const started = await api(page, "POST", "/api/mastery-paths/practice/start", {
    path_id: pathId,
    objective_id: knowledgePointId,
  });
  expect(started.status).toBe(200);
  const session = started.body.session;
  expect(session.session_id).toBeTruthy();
  const raw = JSON.stringify(started.body);
  expect(raw).not.toContain("expected_label");
  expect(raw).not.toContain("expected_answer");
  const options = session.question?.options ?? [];
  expect(options.length).toBeGreaterThan(1);
  expect(options.some((o: any) => o.correct === true)).toBe(false);

  const answer = await api(
    page,
    "POST",
    `/api/mastery-paths/practice/sessions/${encodeURIComponent(session.path_id)}/${encodeURIComponent(
      session.session_id,
    )}/answer`,
    { answer: options[0].label },
  );
  expect(answer.status).toBe(200);

  // Grading is canonical: the authoritative check is the persisted attempt and
  // the session's own state, not a field this test happens to expect.
  const sessionAfter = await api(
    page,
    "GET",
    `/api/mastery-paths/practice/sessions/${encodeURIComponent(session.path_id)}/${encodeURIComponent(
      session.session_id,
    )}`,
  );
  expect(sessionAfter.status).toBe(200);
  const progress = await api(
    page,
    "GET",
    `/api/mastery-paths/progress/${encodeURIComponent(pathId)}`,
  );
  expect(progress.status).toBe(200);
  expect((progress.body.quiz_attempts ?? []).length).toBeGreaterThan(0);
  expect(JSON.stringify(progress.body)).toContain(knowledgePointId);
  await page.screenshot({ path: `${EVIDENCE}/c1-graded.png`, fullPage: true });
});

test("C2: reload keeps the graded state and the item stays published", async ({ page }) => {
  test.setTimeout(120000);
  await openCourse(page);
  const progress = await api(
    page,
    "GET",
    `/api/mastery-paths/progress/${encodeURIComponent(pathId)}`,
  );
  expect(progress.status).toBe(200);
  const attempts = (progress.body.quiz_attempts ?? []).length;
  expect(attempts).toBeGreaterThan(0);
  const readiness = await api(
    page,
    "GET",
    `/api/course-factory/courses/${encodeURIComponent(courseId)}/practice/readiness`,
  );
  expect(readiness.body.with_published).toBe(1);
  await page.reload({ waitUntil: "domcontentloaded" });
  await page.waitForTimeout(3000);
  const again = await api(page, "GET", `/api/mastery-paths/progress/${encodeURIComponent(pathId)}`);
  expect((again.body.quiz_attempts ?? []).length).toBe(attempts);
});

test("D1: an unapproved draft never becomes learner-available", async ({ page }) => {
  test.setTimeout(180000);
  await openCourse(page);
  const unit = page.locator(`[data-testid="practice-unit"][data-concept-id="${conceptId}"]`);
  await unit.locator('[data-testid="practice-generate"]').click();
  const drafts = unit.locator('[data-testid="practice-draft"]');
  await expect
    .poll(async () => drafts.count(), { timeout: 120000 })
    .toBeGreaterThan(0);
  secondDraftId = (await drafts.first().getAttribute("data-draft-id")) || "";
  expect(secondDraftId).toBeTruthy();

  const readiness = await api(
    page,
    "GET",
    `/api/course-factory/courses/${encodeURIComponent(courseId)}/practice/readiness`,
  );
  // The new drafts await review; coverage is still exactly the approved item.
  expect(readiness.body.with_published).toBe(1);
  expect(readiness.body.awaiting_review).toBeGreaterThan(0);

  const started = await api(page, "POST", "/api/mastery-paths/practice/start", {
    path_id: pathId,
    objective_id: knowledgePointId,
  });
  expect(started.status).toBe(200);
  const served = JSON.stringify(started.body);
  const draftsList = await api(
    page,
    "GET",
    `/api/course-factory/courses/${encodeURIComponent(courseId)}/practice/drafts`,
  );
  for (const pending of draftsList.body.drafts ?? []) {
    if (pending.draft_id === secondDraftId) expect(served).not.toContain(pending.prompt);
  }
  await page.screenshot({ path: `${EVIDENCE}/d1-draft-not-available.png`, fullPage: true });
});

/** Poll the authoritative course document until it satisfies `predicate`. */
async function waitForCourse(
  page: any,
  coursePath: string,
  predicate: (body: any) => boolean,
  message: string,
  timeout = 180000,
) {
  await expect
    .poll(
      async () => {
        const response = await api(page, "GET", coursePath);
        return response.status === 200 && predicate(response.body);
      },
      { timeout, message },
    )
    .toBe(true);
}

/**
 * The publication contract, exercised over the product's own authenticated HTTP
 * surface with a second, independent synthetic course.
 *
 * A2 proves the owner can publish through the UI. This test proves the two
 * facts the UI cannot show: the server refuses publication before the revision
 * is approved, and publishing the same revision twice is idempotent rather than
 * a second publication event.
 */
test("E1: publication is refused before approval and idempotent afterwards", async ({
  page,
  playwright,
}) => {
  test.setTimeout(300000);
  await loginPage(page);

  const created = await (async () => {
    // The UI creates a course from a source option, and that option carries the
    // canonical scoped reference (``user:kb:<name>``). Posting the bare knowledge
    // base name is accepted at creation but is a *different* source identity for
    // chunk storage, so retrieval finds nothing. Use the product's own reference.
    const offered = await api(page, "GET", "/api/course-factory/sources");
    expect(offered.status).toBe(200);
    const option = (offered.body.sources as Array<Record<string, any>>).find(
      (item) => item.document_key === pdfFileName,
    );
    expect(option, "the uploaded source is offered by the product").toBeTruthy();
    return api(page, "POST", "/api/course-factory/courses", {
      kb_ref: String(option!.kb_ref),
      document_key: pdfFileName,
    });
  })();
  expect(created.status, `course creation: ${JSON.stringify(created.body)}`).toBe(201);
  const contractCourseId = created.body.id as string;
  const base = `/api/course-factory/courses/${encodeURIComponent(contractCourseId)}`;

  const premature = await api(page, "POST", `${base}/publish`, {});
  expect(premature.status, "publication is refused before approval").toBe(409);
  expect(premature.body?.detail?.code).toBe("revision_not_approved");
  const untouched = await api(page, "GET", base);
  expect(untouched.body.published_revision).toBe(0);

  expect((await api(page, "POST", `${base}/extract`, { max_batches: 4 })).status).toBe(200);
  // Extraction is bounded per request; generation refuses an incomplete source.
  // Wait for the same completeness signal the UI polls before moving on.
  await waitForCourse(
    page,
    base,
    (body) => !body.allowed_actions.includes("extract_pages"),
    "the source document is fully extracted",
  );
  expect((await api(page, "POST", `${base}/structure/detect`)).status).toBe(200);
  await waitForCourse(
    page,
    base,
    (body) => body.allowed_actions.includes("approve_structure"),
    "the detected structure waits for review",
  );
  expect((await api(page, "POST", `${base}/structure/approve`)).status).toBe(200);
  await waitForCourse(page, base, (body) => body.structure_state === "approved", "structure approved");
  const outlined = await api(page, "POST", `${base}/outline/generate`, {
    request_id: `e1-outline-${Date.now()}`,
  });
  expect(outlined.status, `outline generation: ${JSON.stringify(outlined.body)}`).toBe(200);
  expect(outlined.body.revision.state).toBe("outline_needs_review");
  expect((await api(page, "POST", `${base}/outline/approve`, {})).status).toBe(200);
  const drafted = await api(page, "POST", `${base}/lessons/generate`, {
    request_id: `e1-lessons-${Date.now()}`,
  });
  expect(drafted.status, `lesson generation: ${JSON.stringify(drafted.body)}`).toBe(200);
  const lessons = drafted.body.revision.lessons as Array<{ id: string }>;
  expect(lessons.length, "the drafted revision has lessons").toBeGreaterThan(0);
  for (const lesson of lessons) {
    expect((await api(page, "POST", `${base}/lessons/${lesson.id}/approve`)).status).toBe(200);
  }
  const ready = await api(page, "GET", base);
  expect(ready.body.revision.state).toBe("approved");
  expect(ready.body.allowed_actions).toContain("publish");

  const first = await api(page, "POST", `${base}/publish`, { request_id: `e1-publish-${Date.now()}` });
  expect(first.status, "the approved revision is published").toBe(200);
  expect(first.body.published_revision).toBe(1);
  expect(first.body.revision.state).toBe("published");
  const publishedAt = first.body.revision.published_at as number;
  const revisionsAfterFirst = (first.body.revisions as unknown[]).length;

  const again = await api(page, "POST", `${base}/publish`, { request_id: `e1-publish2-${Date.now()}` });
  expect(again.status, "publishing the same revision again is accepted").toBe(200);
  expect(again.body.published_revision, "no second publication is recorded").toBe(1);
  expect(again.body.revision.published_at, "the publication timestamp is unchanged").toBe(publishedAt);
  expect((again.body.revisions as unknown[]).length).toBe(revisionsAfterFirst);

  // A foreign authenticated account cannot publish someone else's course.
  const other = await playwright.request.newContext({ baseURL: WEB });
  expect(
    (await other.post(`${WEB}/api/auth/login`, { data: { username: OTHER, password: PASSWORD } }))
      .status(),
  ).toBe(200);
  const foreignPublish = await other.post(`${WEB}${base}/publish`, { data: {} });
  expect([403, 404], "a foreign account cannot publish").toContain(foreignPublish.status());
  const foreignRead = await other.get(`${WEB}${base}`);
  expect([403, 404], "a foreign account cannot read the course").toContain(foreignRead.status());
  await other.dispose();

  // No session at all is refused before any ownership decision is made.
  const anonymous = await playwright.request.newContext({ baseURL: WEB });
  const anonymousPublish = await anonymous.post(`${WEB}${base}/publish`, { data: {} });
  expect([401, 403], "an unauthenticated publish is refused").toContain(anonymousPublish.status());
  await anonymous.dispose();

  const learner = await api(page, "GET", `${base}/learner`);
  expect(learner.status).toBe(200);
  expect((learner.body.modules as unknown[]).length).toBeGreaterThan(0);
});

/**
 * A restart is the cheapest way to prove publication and learner progress are
 * persisted rather than held in memory. The restart is performed by the same
 * launcher that started the services, so only its recorded backend is stopped.
 */
test("F1: course, practice and progress survive a backend restart", async ({ page }) => {
  test.setTimeout(240000);
  const root = process.env.E2E_TEST_ROOT;
  if (!root) throw new Error("E2E_TEST_ROOT is required to restart the recorded backend");
  const launcher = path.join(REPO_ROOT, "scripts", "c19r7_acceptance.ps1");
  await loginPage(page);

  const beforeCourse = await api(page, "GET", `/api/course-factory/courses/${encodeURIComponent(courseId)}`);
  const beforeReadiness = await api(
    page,
    "GET",
    `/api/course-factory/courses/${encodeURIComponent(courseId)}/practice/readiness`,
  );
  const beforeProgress = await api(page, "GET", `/api/mastery-paths/progress/${encodeURIComponent(pathId)}`);
  expect(beforeCourse.body.published_revision).toBe(1);

  execFileSync(
    "powershell",
    [
      "-NoProfile",
      "-ExecutionPolicy",
      "Bypass",
      "-File",
      launcher,
      "-Action",
      "restart-backend",
      "-Root",
      root,
    ],
    // Inherited stdio on purpose: the launcher starts a long-lived backend, and
    // a captured pipe stays open for as long as that grandchild holds it, which
    // makes this call block until its timeout even though the restart finished.
    { cwd: REPO_ROOT, stdio: "inherit", timeout: 180000 },
  );

  await expect
    .poll(async () => (await page.request.get(`${WEB}/api/auth/status`)).status(), {
      timeout: 120000,
      intervals: [1000, 2000, 5000],
    })
    .toBe(200);

  await loginPage(page);
  const afterCourse = await api(page, "GET", `/api/course-factory/courses/${encodeURIComponent(courseId)}`);
  expect(afterCourse.body.published_revision, "the published revision survives the restart").toBe(1);
  expect(afterCourse.body.revision.state).toBe("published");
  const afterReadiness = await api(
    page,
    "GET",
    `/api/course-factory/courses/${encodeURIComponent(courseId)}/practice/readiness`,
  );
  expect(afterReadiness.body.with_published).toBe(beforeReadiness.body.with_published);
  expect(afterReadiness.body.path_id).toBe(beforeReadiness.body.path_id);
  const afterProgress = await api(page, "GET", `/api/mastery-paths/progress/${encodeURIComponent(pathId)}`);
  expect((afterProgress.body.quiz_attempts ?? []).length).toBe(
    (beforeProgress.body.quiz_attempts ?? []).length,
  );
  const learner = await api(page, "GET", `/api/course-factory/courses/${encodeURIComponent(courseId)}/learner`);
  expect(learner.status).toBe(200);
  expect((learner.body.modules as unknown[]).length).toBeGreaterThan(0);
});
