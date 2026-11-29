/**
 * Live AI usage dashboard acceptance (Phase 1J.3-C5).
 *
 * The learner figures asserted here are not seeded rows: the fixture makes the
 * learner dispatch through the pinned get-tok gateway, and the settlement of
 * that dispatch is what the dashboard must show. Everything is opt-in through
 * ``E2E_LIVE_API``/``E2E_LIVE_WEB`` like the other live suites.
 */
import fs from "node:fs";
import path from "node:path";

import {
  expect,
  test,
  type APIRequestContext,
  type Page,
} from "@playwright/test";

import { REPO_ROOT, loginThroughForm, runFixture } from "./runtime";

const API = process.env.E2E_LIVE_API || "";
const WEB = process.env.E2E_LIVE_WEB || "";
const SUITE = "ai-usage";
const EVIDENCE = path.resolve(
  process.env.E2E_EVIDENCE_DIR ||
    path.join(REPO_ROOT, "evidence", "c5r1", "screenshots"),
);
fs.mkdirSync(EVIDENCE, { recursive: true });

interface Fixture {
  accounts: {
    admin: { username: string; password: string; id: string };
    learner_a: { username: string; password: string; id: string };
    learner_b: { username: string; password: string; id: string };
  };
  confirmed_tokens: number;
  held_tokens: number;
  reserved_tokens: number;
  embedding_confirmed_tokens: number;
  embedding_cases: {
    single: string;
    batched: string;
    timed_out: string;
    active: string;
    confirmed_tokens: number;
  };
  cases: {
    timed_out: string;
    cancelled: string;
    ambiguous: string;
    active: string;
    releasable: string;
    legacy: string;
  };
  reservations: Array<{ reservation_id: string; state: string; status: string }>;
  learner_ledger: string;
  learner_b_ledger: string;
}

let F: Fixture;

test.describe.configure({ mode: "serial" });

async function shot(page: Page, name: string): Promise<void> {
  await page.screenshot({ path: path.join(EVIDENCE, `${name}.png`), fullPage: true });
}

/**
 * Log in over HTTP and satisfy the adults-only declaration.
 *
 * The declaration is the product's own consent step: leaving it unsatisfied
 * makes every non-session endpoint answer 403, which would read as a permission
 * bug instead of a missing consent record.
 */
async function apiLogin(
  request: APIRequestContext,
  account: { username: string; password: string },
): Promise<void> {
  const login = await request.post("/api/auth/login", {
    data: { username: account.username, password: account.password },
  });
  expect(login.ok(), `api login ${account.username}`).toBeTruthy();
  const acknowledged = await request.post("/api/audience/acknowledge", {
    data: { accept: true, policy_version: "2026-10-adults-only" },
  });
  expect(
    acknowledged.ok(),
    `audience declaration for ${account.username}: ${await acknowledged.text()}`,
  ).toBeTruthy();
}

function num(text: string | null): number {
  return Number((text || "0").replace(/[^0-9-]/g, ""));
}

test.beforeAll(async ({ playwright }) => {
  test.skip(!API || !WEB, "E2E_LIVE_API/E2E_LIVE_WEB unset: live suite is opt-in");
  const probe = await playwright.request.newContext({ baseURL: API });
  const status = await probe.get("/api/auth/status");
  await probe.dispose();
  expect(status.status(), `backend at ${API} is not reachable`).toBe(200);
  F = runFixture(SUITE, "tests.e2e_fixtures.ai_usage_fixture", ["seed"]) as unknown as Fixture;
  expect(F.confirmed_tokens, "the fixture produced real confirmed usage").toBeGreaterThan(0);
});

test("B1/B2 learner reaches their own usage and sees nonzero consumption", async ({ page }) => {
  await loginThroughForm(page, WEB, F.accounts.learner_a.username, F.accounts.learner_a.password);

  // Navigate through the product's own settings navigation, not a direct URL.
  await page.goto(`${WEB}/settings/general`, { waitUntil: "domcontentloaded" });
  await page.getByRole("link", { name: /AI usage/i }).first().click();
  await expect(page).toHaveURL(/\/settings\/ai-usage/);
  await expect(page.getByTestId("ai-usage-page")).toBeVisible();

  const confirmed = page.getByTestId("confirmed-total");
  await expect(confirmed).toContainText(/\d/);
  // Exactly what the real dispatches settled: the dashboard reads the ledger,
  // it does not receive a number from the test.
  await expect
    .poll(async () => num(await confirmed.textContent()))
    .toBe(F.confirmed_tokens);
  await shot(page, "B1-learner-ai-usage");
});

test("B3 confirmed and estimated stay separate", async ({ page }) => {
  await loginThroughForm(page, WEB, F.accounts.learner_a.username, F.accounts.learner_a.password);
  await page.goto(`${WEB}/settings/ai-usage`, { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("confirmed-total")).toBeVisible();
  // Both categories exist as their own figures; neither is folded into the other.
  await expect(page.getByTestId("estimated-usage")).toBeVisible();
  // Both cards fill from the same fetch; wait for it rather than sampling once.
  await expect
    .poll(async () => num(await page.getByTestId("confirmed-total").textContent()))
    .toBeGreaterThan(0);
  const confirmed = num(await page.getByTestId("confirmed-total").textContent());
  const estimated = num(await page.getByTestId("estimated-usage").textContent());
  expect(confirmed).toBeGreaterThan(0);
  // The two are separate cards, so the page never presents one merged number.
  await expect(page.getByTestId("confirmed-total")).not.toHaveText(
    String(confirmed + estimated),
  );
  await expect(page.getByTestId("coverage-notice")).toContainText(/instrumented|measured|spending/i);
  await shot(page, "B3-categories");
});

test("B4 reserved and held capacity are labelled, never shown as consumption", async ({ page }) => {
  await loginThroughForm(page, WEB, F.accounts.learner_a.username, F.accounts.learner_a.password);
  await page.goto(`${WEB}/settings/ai-usage`, { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("reserved-capacity")).toBeVisible();
  await expect(page.getByTestId("held-capacity")).toBeVisible();
  await expect(page.getByTestId("released-capacity")).toBeVisible();

  // Nonzero, live values: three conservative holds and two live reservations.
  // Polled for the same reason B3 polls: the three cards fill from one fetch, and
  // reading immediately samples the page before it has data.
  await expect
    .poll(async () => num(await page.getByTestId("held-capacity").textContent()))
    .toBeGreaterThan(0);
  await expect
    .poll(async () => num(await page.getByTestId("reserved-capacity").textContent()))
    .toBeGreaterThan(0);
  // Conservative capacity is never mixed into the measured figure.
  expect(num(await page.getByTestId("confirmed-total").textContent())).toBe(
    F.confirmed_tokens,
  );
  // The labels must say these are not consumption.
  await expect(page.locator("body")).toContainText(/not consumption|unknown|never sent/i);
  await shot(page, "B4-categories-nonzero");
});

test("B5 reporting-period filters work", async ({ page }) => {
  await loginThroughForm(page, WEB, F.accounts.learner_a.username, F.accounts.learner_a.password);
  await page.goto(`${WEB}/settings/ai-usage`, { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("confirmed-total")).toBeVisible();
  await page.getByTestId("period-today").click();
  await expect(page.getByTestId("period-today")).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByTestId("confirmed-total")).toBeVisible();
  await page.getByTestId("period-all").click();
  await page.getByTestId("period-all").click();
  await expect(page.getByTestId("period-all")).toHaveAttribute("aria-pressed", "true");
  // "All time" must not be a rejected period: no error banner, and the figure
  // stays a real one.
  await expect(page.getByTestId("ai-usage-error")).toHaveCount(0);
  await expect.poll(async () => num(await page.getByTestId("confirmed-total").textContent())).toBeGreaterThan(0);
  await shot(page, "B5-period-filter");
});

test("B6 request pagination works", async ({ page }) => {
  await loginThroughForm(page, WEB, F.accounts.learner_a.username, F.accounts.learner_a.password);
  await page.goto(`${WEB}/settings/ai-usage`, { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("request-history")).toBeVisible();
  const rows = page.getByTestId("history-row");
  // The history fills from its own fetch: count it once it has arrived.
  await expect.poll(async () => rows.count(), { timeout: 15_000 }).toBeGreaterThan(0);
  const count = await rows.count();
  // Page size is 10; with fewer rows the next control is correctly disabled.
  if (count >= 10) {
    await page.getByTestId("history-next").click();
    // The window moved off the first page, and the page now knows it can go back.
    await expect
      .poll(async () => num(await page.getByTestId("history-range").textContent()))
      .toBeGreaterThan(1);
    await expect(page.getByTestId("history-prev")).toBeEnabled();
  } else {
    await expect(page.getByTestId("history-next")).toBeDisabled();
    await expect(page.getByTestId("history-prev")).toBeDisabled();
  }
});

test("B7/B8 administrator sees installation usage that matches the backend", async ({
  page,
  playwright,
}) => {
  const request = await playwright.request.newContext({ baseURL: API });
  await apiLogin(request, F.accounts.admin);
  const summary = await request.get("/api/admin/ai/usage/summary?period=last30");
  expect(summary.ok()).toBeTruthy();
  const backend = (await summary.json()) as { totals: { confirmed: { total_tokens: number } } };
  await request.dispose();
  test.info().annotations.push({
    type: "backend-confirmed",
    description: String(backend.totals.confirmed.total_tokens),
  });

  await loginThroughForm(page, WEB, F.accounts.admin.username, F.accounts.admin.password);
  await page.goto(`${WEB}/admin/users`, { waitUntil: "domcontentloaded" });
  await page.getByTestId("admin-ai-usage-link").click();
  await expect(page).toHaveURL(/\/admin\/ai-usage/);
  await expect(page.getByTestId("admin-ai-usage-page")).toBeVisible();
  await expect(page.getByTestId("admin-confirmed")).toBeVisible();
  // The card fills from its own fetch, so wait for it rather than sampling once.
  await expect
    .poll(async () => num(await page.getByTestId("admin-confirmed").textContent()))
    .toBe(backend.totals.confirmed.total_tokens);
  await expect(page.getByTestId("admin-coverage-notice")).toContainText(/spending|instrumented/i);
  await shot(page, "B7-admin-installation-usage");
});

test("B9 reconciliation review works and B10 unsafe release is unavailable", async ({ page }) => {
  await loginThroughForm(page, WEB, F.accounts.admin.username, F.accounts.admin.password);
  await page.goto(`${WEB}/admin/ai-usage`, { waitUntil: "domcontentloaded" });
  await page.getByTestId("tab-reconciliation").click();
  await expect(page.getByTestId("reconciliation-queue")).toBeVisible();

  // R3/B10: a request that may have been dispatched offers no release.
  await page.locator("li", { hasText: F.cases.timed_out }).getByTestId("review-row").click();
  await expect(page.getByTestId("reconciliation-detail")).toBeVisible();
  await expect(page.getByTestId("action-release")).toBeDisabled();
  await expect(page.getByTestId("release-unavailable")).toBeVisible();

  // R4: a reason is required before any decision is applied.
  await page.getByTestId("action-review").click();
  await expect(page.getByTestId("admin-ai-usage-error")).toContainText(/reason is required/i);

  // R1: review keeps the capacity charged.
  await page.getByTestId("justification").fill("e2e review: dispatch ambiguous, hold retained");
  await page.getByTestId("action-review").click();
  await expect(page.getByTestId("audit-events")).toBeVisible();
  await shot(page, "B9-reconciliation-review");

  // R2: the one row that proves it was never sent can be released.
  // The queue re-fetches after a decision, so a single click can land on the
  // previous list; retry until the panel actually shows the active row.
  await expect(async () => {
    await page
      .locator("li", { hasText: F.cases.releasable })
      .getByTestId("review-row")
      .click({ timeout: 5_000 });
    await expect(page.getByTestId("reconciliation-detail")).toContainText("reserved", {
      timeout: 5_000,
    });
  }).toPass({ timeout: 30_000, intervals: [500, 1_000, 2_000] });
  await expect(page.getByTestId("action-release")).toBeEnabled();
  await page.getByTestId("justification").fill("e2e release: reservation never dispatched");
  await page.getByTestId("action-release").click();
  await expect(page.getByTestId("admin-ai-usage-error")).toHaveCount(0);
  await shot(page, "B10-reconciliation-release");
});

test("B11 a learner cannot read administrator usage", async ({ page, playwright }) => {
  await loginThroughForm(page, WEB, F.accounts.learner_a.username, F.accounts.learner_a.password);
  const anonymousAdmin = await page.evaluate(async () => {
    const response = await fetch("/api/admin/ai/usage/summary", { credentials: "include" });
    return response.status;
  });
  expect([401, 403]).toContain(anonymousAdmin);

  // Read the learner surface while still on a page the learner may see: after a
  // redirect to /login the fetch would sample the wrong document.
  await page.goto(`${WEB}/settings/general`, { waitUntil: "domcontentloaded" });
  const other = await page.evaluate(
    async ({ id }) => {
      const response = await fetch(`/api/ai/usage/me?period=last30`, {
        credentials: "include",
      });
      const body = await response.json();
      return {
        ok: response.ok,
        owner: body?.scope?.owner_id ?? null,
        leaked: JSON.stringify(body).includes(id),
      };
    },
    { id: F.accounts.learner_b.id },
  );
  expect(other.ok, "the learner can read their own usage").toBe(true);
  expect(other.owner).toBe(F.accounts.learner_a.id);
  expect(other.leaked).toBe(false);

  await page.goto(`${WEB}/admin/ai-usage`, { waitUntil: "domcontentloaded" });
  await expect(page).not.toHaveURL(/\/admin\/ai-usage/);
  const request = await playwright.request.newContext({ baseURL: API });
  await request.dispose();
});

test("R5/R6/R8 reconciliation is idempotent and closed to learners", async ({ playwright }) => {
  const admin = await playwright.request.newContext({ baseURL: API });
  await apiLogin(admin, F.accounts.admin);
  const body = {
    owner_id: F.accounts.learner_a.id,
    action: "mark_reviewed_hold_retained",
    reason_code: "ambiguous_usage",
    idempotency_key: "c5r1-replay-1",
    justification: "e2e idempotency check",
  };
  const first = await admin.post(
    `/api/admin/ai/usage/reconciliation/${F.cases.ambiguous}`,
    { data: body },
  );
  expect(first.status(), await first.text()).toBe(200);
  const replay = await admin.post(
    `/api/admin/ai/usage/reconciliation/${F.cases.ambiguous}`,
    { data: body },
  );
  expect(replay.status()).toBe(200);
  const replayBody = (await replay.json()) as { duplicate: boolean; applied: boolean };
  expect(replayBody.duplicate).toBe(true);
  expect(replayBody.applied).toBe(false);
  await admin.dispose();

  // R8: a learner is refused server-side, not merely hidden from.
  const learner = await playwright.request.newContext({ baseURL: API });
  await apiLogin(learner, F.accounts.learner_a);
  const denied = await learner.post(
    `/api/admin/ai/usage/reconciliation/${F.cases.releasable}`,
    { data: { ...body, idempotency_key: "c5r1-learner-1" } },
  );
  expect([401, 403]).toContain(denied.status());
  await learner.dispose();
});

test("C1 learner usage includes embedding consumption", async ({ page }) => {
  // E14 through the real UI: the fixture's embedding dispatches are part of the
  // figure the learner sees, because both read the same ledger.
  expect(F.embedding_confirmed_tokens).toBeGreaterThan(0);
  await loginThroughForm(
    page,
    WEB,
    F.accounts.learner_a.username,
    F.accounts.learner_a.password,
  );
  await page.goto(`${WEB}/settings/ai-usage`, { waitUntil: "domcontentloaded" });
  await expect
    .poll(async () => num(await page.getByTestId("confirmed-total").textContent()))
    .toBe(F.confirmed_tokens);
  // The coverage notice is still there and still says the figure is not spend.
  await expect(page.getByTestId("coverage-notice")).toContainText(/not total|spending/i);

  // C7: media is shown in its own units, and its charge is unknown rather than
  // zero, so nobody can read the token figure as "images cost nothing".
  await expect(page.getByTestId("media-usage")).toBeVisible();
  await expect(page.getByTestId("media-row-imagegen")).toContainText(/images/i);
  await expect(page.getByTestId("media-unknown-imagegen")).toBeVisible();

  // C8: speech is its own capability, in its own units, beside the tokens.
  const narration = page.getByTestId("media-row-narration");
  await expect(narration).toBeVisible();
  await expect(narration).toContainText(/characters/i);
  await expect(page.getByTestId("media-unknown-narration")).toBeVisible();
  await shot(page, "C1-learner-embedding-usage");
});

test("C4 the usage policy is presented as audit only", async ({ page }) => {
  await loginThroughForm(
    page,
    WEB,
    F.accounts.admin.username,
    F.accounts.admin.password,
  );
  await page.goto(`${WEB}/admin/ai-usage`, { waitUntil: "domcontentloaded" });

  const card = page.getByTestId("admin-policy-audit");
  await expect(card).toBeVisible();
  await expect(page.getByTestId("admin-policy-audit-banner")).toContainText(
    /audit only/i,
  );
  await expect(page.getByTestId("admin-policy-audit-banner")).toContainText(
    /not an enforced spending limit/i,
  );
  // The speech dimension is shown in characters, and a derived one says it
  // cannot be enforced.
  await expect(page.getByTestId("policy-row-tts_input_characters")).toContainText(
    /characters/i,
  );
  await expect(page.getByTestId("policy-row-tts_audio_tokens")).toContainText(
    /not enforceable/i,
  );
  await shot(page, "C4-admin-policy-audit");
});

test("C9 shadow verdicts are shown and enforce nothing", async ({ page }) => {
  await loginThroughForm(
    page,
    WEB,
    F.accounts.admin.username,
    F.accounts.admin.password,
  );
  await page.goto(`${WEB}/admin/ai-usage`, { waitUntil: "domcontentloaded" });

  const shadow = page.getByTestId("admin-policy-audit-shadow");
  await expect(shadow).toBeVisible();
  // The one sentence that must never go missing: a verdict is not a rejection.
  await expect(page.getByTestId("admin-policy-audit-shadow-status")).toContainText(
    /no request was refused/i,
  );
  await expect(
    page.getByTestId("admin-policy-audit-shadow-evaluations"),
  ).toContainText(/\d/);
  // The fixture's two-image dispatch crosses a limit of one, and a narration
  // request has no bounded audio duration before it is generated.
  await expect(page.getByTestId("admin-policy-audit-shadow-would-deny")).toContainText(
    /[1-9]/,
  );
  await expect(
    page.getByTestId("admin-policy-audit-shadow-indeterminate"),
  ).toContainText(/[1-9]/);
  // Native units stay native in a verdict, and no ceiling is promised.
  await expect(shadow).toContainText(/images|characters|seconds|tokens/i);
  // The page may say a threshold is *not* a ceiling; it must never promise one.
  await expect(page.locator("body")).not.toContainText(
    /remaining guaranteed|guaranteed tokens|your remaining limit/i,
  );
  await shot(page, "C9-admin-shadow-verdicts");
});

test("C9 a learner sees only their own evaluation, in Persian", async ({ page }) => {
  await loginThroughForm(
    page,
    WEB,
    F.accounts.learner_a.username,
    F.accounts.learner_a.password,
  );
  await page.goto(`${WEB}/settings/ai-usage`, { waitUntil: "domcontentloaded" });

  await expect(page.getByTestId("policy-audit-shadow")).toBeVisible();
  await expect(page.getByTestId("policy-audit-shadow-status")).toContainText(
    /no request was refused/i,
  );
  // A learner never receives installation-wide aggregation.
  await expect(page.locator("body")).not.toContainText(new RegExp(F.accounts.learner_b.id));

  await page.evaluate(() => {
    window.localStorage.setItem("deeptutor-language", "fa-IR");
  });
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("policy-audit-shadow")).toContainText(/ارزیابی سایه/);
  await expect(page.getByTestId("policy-audit-shadow-status")).toContainText(/رد نشد/);
  await shot(page, "C9-learner-shadow-persian");
});

test("C10 an installation-wide verdict says it is not atomic, and nothing can enforce it", async ({
  page,
}) => {
  await loginThroughForm(
    page,
    WEB,
    F.accounts.admin.username,
    F.accounts.admin.password,
  );
  await page.goto(`${WEB}/admin/ai-usage`, { waitUntil: "domcontentloaded" });

  const shadow = page.getByTestId("admin-policy-audit-shadow");
  await expect(shadow).toBeVisible();

  // The fixture's image cap is installation-scoped, so its numbers were read
  // from every owner's separate database. Saying "this is not an atomic
  // installation-wide admission" is the honest form of that report.
  await expect(
    page.getByTestId("admin-policy-audit-shadow-atomicity"),
  ).toContainText(/not an atomic installation-wide admission/i);
  await expect(
    page.locator('[data-testid^="admin-policy-audit-shadow-nonatomic-"]').first(),
  ).toBeVisible();

  // Each verdict says how far it reaches and which rows fed it.
  await expect(page.getByTestId("admin-policy-audit-shadow-scope-0")).toContainText(
    /this user|installation/i,
  );
  await expect(
    page.getByTestId("admin-policy-audit-shadow-contributors-0"),
  ).toContainText(/\d/);

  // Audit-only stays audit-only: no control on the page can switch a limit on.
  await expect(shadow.getByRole("button")).toHaveCount(0);
  await expect(page.getByRole("button", { name: /enforce/i })).toHaveCount(0);

  // The page must *deny* the guarantee it cannot make, and must not promise one.
  await expect(page.locator("body")).toContainText(
    /not a guaranteed spending ceiling/i,
  );
  await expect(page.locator("body")).toContainText(/hard quotas are not enabled/i);
  await expect(page.locator("body")).not.toContainText(
    /your remaining limit|guaranteed limit of|guaranteed maximum spend/i,
  );
  // The section must fit its own box: a verdict or a projected number clipped at
  // the edge is the one kind of overflow that changes what an operator reads.
  const overflow = await shadow.evaluate((el) => el.scrollWidth - el.clientWidth);
  expect(overflow).toBeLessThanOrEqual(1);
  const heightOverflow = await shadow.evaluate((el) => el.scrollHeight - el.clientHeight);
  expect(heightOverflow).toBeLessThanOrEqual(1);

  await shot(page, "C10-admin-non-atomic-verdict");
  // The full-page capture of this layout leaves the lower cards outside the
  // painted area, so the reviewed artefact is the card itself — including its
  // padding, which is what an operator actually sees around the section.
  await page.getByTestId("admin-policy-audit").screenshot({
    path: path.join(EVIDENCE, "C10-admin-shadow-card.png"),
  });
});

test("C3 administrator sees media units and they stay out of token totals", async ({
  page,
}) => {
  await loginThroughForm(
    page,
    WEB,
    F.accounts.admin.username,
    F.accounts.admin.password,
  );
  await page.goto(`${WEB}/admin/ai-usage`, { waitUntil: "domcontentloaded" });

  const card = page.getByTestId("admin-media-usage");
  await expect(card).toBeVisible();
  const images = page.getByTestId("media-row-imagegen");
  await expect(images).toContainText(/images/i);
  await expect(images).toContainText("2");
  // No provider usage document exists, so the charge must read unknown.
  await expect(page.getByTestId("media-unknown-imagegen")).toBeVisible();
  await expect(page.getByTestId("media-row-videogen")).toBeVisible();
  // Speech sits beside the image and video rows, in its own unit.
  await expect(page.getByTestId("media-row-narration")).toContainText(/characters/i);
  await shot(page, "C3-admin-media-units");

  // The token total is unchanged by media rows: no image counts folded in.
  await expect
    .poll(async () => num(await page.getByTestId("admin-confirmed").textContent()))
    .toBe(F.confirmed_tokens);
});

test("C2 administrator can separate embedding from chat usage", async ({ page }) => {
  // E13 and E15: the capability filter is a server-side filter, and the coverage
  // notice must name what is still unmeasured rather than everything.
  await loginThroughForm(
    page,
    WEB,
    F.accounts.admin.username,
    F.accounts.admin.password,
  );
  await page.goto(`${WEB}/admin/ai-usage`, { waitUntil: "domcontentloaded" });
  // The capability filter lives on the Requests tab; the page opens on summaries.
  await page.getByTestId("tab-requests").click();
  const filter = page.getByTestId("filter-capability");
  await expect(filter).toBeVisible();
  await filter.fill("embedding");
  const embeddingRows = page.getByTestId("admin-request-row");
  await expect(embeddingRows.first()).toContainText(/text-embedding/);
  for (const row of await embeddingRows.all()) {
    await expect(row).toContainText("embedding");
  }
  await shot(page, "C2-admin-embedding-filter");

  await filter.fill("chat");
  await expect(page.getByTestId("admin-request-row").first()).toContainText("chat");
  for (const row of await page.getByTestId("admin-request-row").all()) {
    await expect(row).not.toContainText("text-embedding");
  }

  // E15: what is still unmetered is named, and embeddings are no longer it.
  const noticeText = (await page.getByTestId("admin-coverage-notice").textContent()) || "";
  // Everything billable is instrumented as of C8, so nothing is listed as
  // unmeasured — but the notice must still refuse to call the figures total
  // provider spend, and must still say quotas are not enforced.
  expect(noticeText).not.toMatch(/not measured:[^.]*image_generation/i);
  expect(noticeText).not.toMatch(/not measured:[^.]*narration/i);
  expect(noticeText).toMatch(/not total|spending/i);
  expect(noticeText).toMatch(/hard quota/i);
  await shot(page, "C3-coverage-notice");
});

test("B12 empty history and missing pricing display correctly", async ({ page }) => {
  await loginThroughForm(page, WEB, F.accounts.learner_b.username, F.accounts.learner_b.password);
  await page.goto(`${WEB}/settings/ai-usage`, { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("history-empty")).toBeVisible();
  // An unavailable cost is never rendered as zero currency.
  await expect(page.locator("body")).not.toContainText(/€\s?0(\.00)?/);
  await shot(page, "B12-empty-learner");
});

test("B13 localization works in a supported locale", async ({ page }) => {
  await loginThroughForm(page, WEB, F.accounts.learner_a.username, F.accounts.learner_a.password);
  await page.goto(`${WEB}/settings/ai-usage`, { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("confirmed-total")).toBeVisible();
  const englishHeading = await page.getByRole("heading", { level: 1 }).first().textContent();

  await page.evaluate(() => {
    window.      // The product's own key, applied by <LanguageScript> before hydration.
      localStorage.setItem("deeptutor-language", "de");
  });
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect
    .poll(async () => page.getByRole("heading", { level: 1 }).first().textContent())
    .not.toBe(englishHeading);
  await expect(page.locator("body")).toContainText(/Bestätigt|KI-Nutzung|Anfragen/i);
  await shot(page, "B13-german");
});

test("B13b Chinese usage dashboard renders translated labels", async ({ page }) => {
  await loginThroughForm(page, WEB, F.accounts.learner_a.username, F.accounts.learner_a.password);
  await page.goto(`${WEB}/settings/ai-usage`, { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("confirmed-total")).toBeVisible();

  await page.evaluate(() => {
    window.localStorage.setItem("deeptutor-language", "zh");
  });
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect
    .poll(async () => page.getByRole("heading", { level: 1 }).first().textContent())
    .toContain("AI 用量");
  // The labels a learner reads, not just the heading: these are entries the C15
  // localization closure added, so a regression is visible in the UI.
  await expect(page.locator("body")).toContainText(/已确认 Token|预留容量|对账/);
  await expect(page.locator("body")).not.toContainText("Confirmed total tokens");
  await shot(page, "B13b-chinese");
});

test("B13c Persian renders the usage dashboard right-to-left", async ({ page }) => {
  await loginThroughForm(page, WEB, F.accounts.learner_a.username, F.accounts.learner_a.password);
  await page.goto(`${WEB}/settings/ai-usage`, { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("confirmed-total")).toBeVisible();

  await page.evaluate(() => {
    window.localStorage.setItem("deeptutor-language", "fa-IR");
  });
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect
    .poll(async () => page.evaluate(() => document.documentElement.getAttribute("dir")))
    .toBe("rtl");
  // The dashboard itself, not the loading line: a screenshot of "loading" with
  // Persian characters in it would pass a text check and prove nothing.
  await expect(page.getByTestId("confirmed-total")).toBeVisible({ timeout: 30_000 });
  await expect(page.locator("body")).toContainText(/[\u0600-\u06FF]/);
  await expect(page.locator("body")).not.toContainText("Confirmed total tokens");
  await shot(page, "B13c-persian-rtl");
});

test("B14 backend failures show a sanitized message", async ({ page }) => {
  await loginThroughForm(page, WEB, F.accounts.learner_a.username, F.accounts.learner_a.password);
  await page.route("**/api/ai/usage/me**", (route) =>
    route.fulfill({
      status: 500,
      contentType: "application/json",
      body: JSON.stringify({ detail: "Usage reporting is temporarily unavailable." }),
    }),
  );
  await page.goto(`${WEB}/settings/ai-usage`, { waitUntil: "domcontentloaded" });
  const alert = page.getByTestId("ai-usage-error");
  await expect(alert).toBeVisible();
  await expect(alert).toContainText(/temporarily unavailable/i);
  // No stack trace, module path or internal identifier reaches the page.
  await expect(alert).not.toContainText(/Traceback|deeptutor\.|sqlite3|File "/);
  await shot(page, "B14-sanitized-error");
});
