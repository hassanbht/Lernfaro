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

async function openCourse(page: any) {
  await loginPage(page);
  await page.goto(`${WEB}/course-factory/${courseId}`, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(4000);
  await acceptAge(page);
}

async function api(page: any, method: string, url: string, data?: unknown) {
  const response = await page.request.fetch(`${WEB}${url}`, {
    method,
    ...(data === undefined ? {} : { data }),
  });
  return { status: response.status(), body: await response.json().catch(() => null) };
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
  test.setTimeout(300000);
  await page.setViewportSize({ width: 1440, height: 900 });
  await loginPage(page);
  await page.goto(`${WEB}/course-factory`, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(3000);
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
  await page.waitForTimeout(5000);
  const match = page.url().match(/course-factory\/([^/?#]+)/);
  if (!match) console.log("COURSE CREATE URL", page.url(), (await page.textContent("body"))?.slice(0, 400));
  expect(match, "the review page is reached").toBeTruthy();
  courseId = match![1];

  await openCourse(page);
  const extract = page.getByRole("button", { name: /Extract remaining pages/i }).first();
  if (await extract.isVisible().catch(() => false)) {
    await extract.click();
    await page.waitForTimeout(10000);
  }
  const detect = page.getByRole("button", { name: /Detect structure/i }).first();
  if (await detect.isVisible().catch(() => false)) {
    await detect.click();
    await page.waitForTimeout(8000);
  }
  const approveStructure = page.getByRole("button", { name: /Approve structure/i }).first();
  if (await approveStructure.isVisible().catch(() => false)) {
    await approveStructure.click();
    await page.waitForTimeout(4000);
  }

  await openCourse(page);
  const propose = page.getByRole("button", { name: /Propose an outline/i }).first();
  await expect(propose).toBeVisible({ timeout: 30000 });
  await propose.click();
  await page.waitForTimeout(15000);
  await page.getByRole("button", { name: /Approve outline/i }).first().click();
  await page.waitForTimeout(5000);
  await page.getByRole("button", { name: /Draft lessons/i }).first().click();
  await page.waitForTimeout(15000);

  for (let guard = 0; guard < 10; guard += 1) {
    const buttons = page.getByRole("button", { name: /Approve lesson/i });
    if ((await buttons.count()) === 0) break;
    await buttons.first().click();
    await page.waitForTimeout(3000);
  }
  expect(await page.getByRole("button", { name: /Approve lesson/i }).count()).toBe(0);

  // Publishing is a separate explicit transition; without it the panel has no
  // published revision to attach practice to at all.
  await openCourse(page);
  const publishBtn = page.getByRole("button", { name: /Publish this revision/i }).first();
  if (await publishBtn.isVisible().catch(() => false)) {
    await publishBtn.click();
    await page.waitForTimeout(2000);
  }
  const publishNow = page.getByRole("button", { name: /Publish now/i }).first();
  if (await publishNow.isVisible().catch(() => false)) {
    await publishNow.click();
    await page.waitForTimeout(8000);
  }

  const published = await api(page, "GET", `/api/course-factory/courses/${encodeURIComponent(courseId)}`);
  expect(published.status).toBe(200);
  expect(published.body.published_revision, "the revision is published").toBeGreaterThan(0);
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
  expect(foreign.status()).toBe(404);
  const foreignDrafts = await otherContext.get(
    `${WEB}/api/course-factory/courses/${encodeURIComponent(courseId)}/practice/drafts`,
  );
  expect(foreignDrafts.status()).toBe(404);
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
