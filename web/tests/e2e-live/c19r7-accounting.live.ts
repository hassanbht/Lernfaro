/**
 * C19-R7 authenticated persisted accounting acceptance (A1-A16).
 *
 * The figures asserted here are not seeded rows. A fixture makes five real
 * dispatches leave the product — three for one synthetic author, two for
 * another, all at once — against a synthetic OpenAI-compatible upstream bound
 * to loopback, and the settlement of those dispatches is what every assertion
 * below reads back: through the product's own HTTP surface, and directly from
 * each owner's SQLite ledger.
 *
 * The property under test is the one C19-R4 repaired: the accounting owner is
 * the authenticated principal, never a fallback, never a client-supplied field,
 * and never a shared installation-wide file.
 */
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

import { REPO_ROOT, loginThroughForm, runFixture } from "./runtime";

const API = process.env.E2E_LIVE_API || "";
const WEB = process.env.E2E_LIVE_WEB || "";
const SUITE = "c19r7-accounting";
const EVIDENCE = path.resolve(
  process.env.E2E_EVIDENCE_DIR ||
    path.join(REPO_ROOT, "..", "AI", "release-validation", "c19r7", "evidence"),
);
fs.mkdirSync(EVIDENCE, { recursive: true });

interface Account {
  username: string;
  id: string;
  password: string;
}

interface Row {
  reservation_id: string;
  user_id: string;
  capability: string;
  reservation_state: string;
  reported_total_tokens: number | null;
  settled_tokens: number | null;
  gateway_type: string;
}

interface Fixture {
  accounts: { admin: Account; author_a: Account; author_b: Account };
  model: string;
  upstream_calls: number;
  dispatches: { dispatches: Array<{ owner: string; ok: boolean }>; planned: number };
  ledger_a: string;
  ledger_b: string;
  rows_a: Row[];
  rows_b: Row[];
  confirmed_a: number;
  confirmed_b: number;
}

interface State {
  ledger_a: string;
  ledger_b: string;
  rows_a: Row[];
  rows_b: Row[];
  confirmed_a: number;
  confirmed_b: number;
  owners_a: string[];
  owners_b: string[];
  admin_ledger: string;
  admin_rows: number;
}

let F: Fixture;
let STATE: State;

/** Every accounting body this suite received, for the secret scan. */
const bodies: string[] = [];

test.describe.configure({ mode: "serial" });

/** Log in over HTTP and satisfy the adults-only declaration. */
async function apiLogin(request: APIRequestContext, account: Account): Promise<void> {
  const login = await request.post("/api/auth/login", {
    data: { username: account.username, password: account.password },
  });
  expect(login.ok(), `api login ${account.username}: ${await login.text()}`).toBeTruthy();
  const acknowledged = await request.post("/api/audience/acknowledge", {
    data: { accept: true, policy_version: "2026-10-adults-only" },
  });
  expect(acknowledged.ok(), `audience declaration for ${account.username}`).toBeTruthy();
}

/** One authenticated GET whose body is recorded for the later secret scan. */
async function get(request: APIRequestContext, url: string): Promise<any> {
  const response = await request.get(url);
  const text = await response.text();
  bodies.push(text);
  expect(response.status(), `${url}: ${text}`).toBe(200);
  return JSON.parse(text);
}

function confirmed(report: any): number {
  return Number(report?.totals?.confirmed?.total_tokens ?? 0);
}

function state(): State {
  return runFixture(SUITE, "tests.e2e_fixtures.c19r7_accounting_fixture", [
    "state",
  ]) as unknown as State;
}

test.beforeAll(async ({ playwright }) => {
  test.skip(!API || !WEB, "E2E_LIVE_API/E2E_LIVE_WEB unset: live suite is opt-in");
  const probe = await playwright.request.newContext({ baseURL: API });
  const status = await probe.get("/api/auth/status");
  await probe.dispose();
  expect(status.status(), `backend at ${API} is not reachable`).toBe(200);
  F = runFixture(SUITE, "tests.e2e_fixtures.c19r7_accounting_fixture", [
    "seed",
  ]) as unknown as Fixture;
  STATE = state();
  expect(F.upstream_calls, "the fixture dispatched real requests").toBe(5);
});

test("A1 two synthetic authors authenticate and both are recognised", async ({
  playwright,
}) => {
  for (const account of [F.accounts.author_a, F.accounts.author_b]) {
    const request = await playwright.request.newContext({ baseURL: API });
    await apiLogin(request, account);
    const status = await request.get("/api/auth/status");
    const body = await status.json();
    bodies.push(JSON.stringify(body));
    expect(body.authenticated, `${account.username} has a session`).toBe(true);
    expect(body.user_id, `${account.username} is the authenticated principal`).toBe(
      account.id,
    );
    // The fallback identity a lost principal would collapse to.
    expect(body.user_id).not.toBe("local-admin");
    await request.dispose();
  }
});

test("A2/A3 each author's usage is scoped to their own authenticated owner", async ({
  playwright,
}) => {
  const a = await playwright.request.newContext({ baseURL: API });
  await apiLogin(a, F.accounts.author_a);
  const reportA = await get(a, "/api/ai/usage/me?period=last30");
  await a.dispose();

  const b = await playwright.request.newContext({ baseURL: API });
  await apiLogin(b, F.accounts.author_b);
  const reportB = await get(b, "/api/ai/usage/me?period=last30");
  await b.dispose();

  expect(reportA.scope?.owner_id, "author A reads author A").toBe(F.accounts.author_a.id);
  expect(reportB.scope?.owner_id, "author B reads author B").toBe(F.accounts.author_b.id);

  // Exactly what each author's own dispatches settled.
  expect(confirmed(reportA), "A sees the three dispatches A made").toBe(F.confirmed_a);
  expect(confirmed(reportB), "B sees the two dispatches B made").toBe(F.confirmed_b);
  expect(F.confirmed_a).toBe(3 * 18);
  expect(F.confirmed_b).toBe(2 * 18);
});

test("A4 one author's figures never include the other's usage", async ({ playwright }) => {
  const a = await playwright.request.newContext({ baseURL: API });
  await apiLogin(a, F.accounts.author_a);
  const report = await get(a, "/api/ai/usage/me?period=last30");
  const history = await get(a, "/api/ai/usage/me/requests?period=last30&limit=50");
  await a.dispose();

  expect(confirmed(report)).not.toBe(F.confirmed_a + F.confirmed_b);
  const serialized = JSON.stringify(report);
  expect(serialized, "author B's account id never appears in A's report").not.toContain(
    F.accounts.author_b.id,
  );
  // The history is bounded to A's own dispatches, and each row is A's.
  const rows: any[] = history.requests ?? history.rows ?? [];
  expect(rows.length, "A's history holds A's three dispatches").toBe(3);
  expect(JSON.stringify(history)).not.toContain(F.accounts.author_b.id);
});

test("A5 an unauthenticated caller is refused", async ({ playwright }) => {
  const anonymous = await playwright.request.newContext({ baseURL: API });
  const response = await anonymous.get("/api/ai/usage/me?period=last30");
  const body = await response.text();
  bodies.push(body);
  expect([401, 403], `anonymous usage read: ${body}`).toContain(response.status());
  const summary = await anonymous.get("/api/admin/ai/usage/summary?period=last30");
  expect([401, 403]).toContain(summary.status());
  await anonymous.dispose();
});

test("A6 a learner cannot read the installation-wide summary", async ({ playwright }) => {
  const a = await playwright.request.newContext({ baseURL: API });
  await apiLogin(a, F.accounts.author_a);
  const summary = await a.get("/api/admin/ai/usage/summary?period=last30");
  expect([401, 403], await summary.text()).toContain(summary.status());
  const users = await a.get("/api/admin/ai/usage/users?period=last30");
  expect([401, 403], await users.text()).toContain(users.status());
  await a.dispose();
});

test("A7 no client-supplied field can choose the owner", async ({ playwright }) => {
  const a = await playwright.request.newContext({ baseURL: API });
  await apiLogin(a, F.accounts.author_a);
  const b = F.accounts.author_b.id;

  // Every shape a caller could try: query parameter, header, and a duplicated
  // parameter. All of them must be ignored, not rejected-and-honoured.
  const attempts = [
    await get(a, `/api/ai/usage/me?period=last30&owner_id=${encodeURIComponent(b)}`),
    await get(a, `/api/ai/usage/me?period=last30&user_id=${encodeURIComponent(b)}`),
    await get(
      a,
      `/api/ai/usage/me?period=last30&owner_id=${encodeURIComponent(b)}&owner_id=${encodeURIComponent(b)}`,
    ),
  ];
  const withHeader = await a.get("/api/ai/usage/me?period=last30", {
    headers: { "X-Owner-Id": b, "X-User-Id": b, "X-Account-Id": b },
  });
  const headerText = await withHeader.text();
  bodies.push(headerText);
  expect(withHeader.status(), headerText).toBe(200);
  attempts.push(JSON.parse(headerText));

  for (const report of attempts) {
    expect(report.scope?.owner_id, "the session decides the owner").toBe(
      F.accounts.author_a.id,
    );
    expect(confirmed(report), "the figures stay author A's").toBe(F.confirmed_a);
    expect(JSON.stringify(report)).not.toContain(b);
  }
  await a.dispose();
});

test("A8 the persisted ledger rows carry the authenticated owner, verified in SQLite", async () => {
  // Read the files the product wrote, not the API that reports on them.
  expect(fs.existsSync(F.ledger_a), `ledger exists: ${F.ledger_a}`).toBe(true);
  expect(fs.existsSync(F.ledger_b), `ledger exists: ${F.ledger_b}`).toBe(true);

  expect(STATE.rows_a.length, "three rows in author A's ledger").toBe(3);
  expect(STATE.rows_b.length, "two rows in author B's ledger").toBe(2);
  expect(STATE.owners_a, "every row in A's ledger belongs to A").toEqual([
    F.accounts.author_a.id,
  ]);
  expect(STATE.owners_b, "every row in B's ledger belongs to B").toEqual([
    F.accounts.author_b.id,
  ]);

  for (const row of [...STATE.rows_a, ...STATE.rows_b]) {
    expect(row.reservation_state, `${row.reservation_id} settled`).toBe("settled");
    expect(row.reported_total_tokens, `${row.reservation_id} reported usage`).toBe(18);
    expect(row.gateway_type, `${row.reservation_id} recorded its dispatch path`).toBe(
      "direct",
    );
  }
  // No reservation id is present in both ledgers: nothing was written twice.
  const idsA = new Set(STATE.rows_a.map((row) => row.reservation_id));
  for (const row of STATE.rows_b) expect(idsA.has(row.reservation_id)).toBe(false);
});

test("A9 no owner falls back to local-admin or an unowned label", async () => {
  const forbidden = new Set(["", "local-admin", "unowned", "system", "unknown"]);
  for (const row of [...STATE.rows_a, ...STATE.rows_b]) {
    expect(forbidden.has(String(row.user_id)), `row owner ${row.user_id}`).toBe(false);
  }
  // The administrator never dispatched, so the installation-scope ledger stays
  // empty: nothing was silently attributed to the admin workspace either.
  expect(STATE.admin_rows, "the admin ledger holds no dispatched row").toBe(0);
  // Each owner's ledger lives under that owner's own workspace root.
  expect(STATE.ledger_a).toContain(F.accounts.author_a.id);
  expect(STATE.ledger_b).toContain(F.accounts.author_b.id);
  expect(STATE.ledger_a).not.toBe(STATE.ledger_b);
});

test("A10 concurrent dispatches stay separated", async () => {
  // Five dispatches left at once; the split is 3/2 with nothing lost or doubled.
  expect(F.dispatches.planned).toBe(5);
  expect(F.dispatches.dispatches.filter((d) => d.ok).length, "all five answered").toBe(5);
  expect(F.upstream_calls, "five requests reached the upstream").toBe(5);
  expect(STATE.rows_a.length + STATE.rows_b.length, "five settled rows").toBe(5);
  expect(STATE.confirmed_a).toBe(F.confirmed_a);
  expect(STATE.confirmed_b).toBe(F.confirmed_b);
  expect(STATE.confirmed_a).not.toBe(STATE.confirmed_b);
});

test("A11 the administrator sees both authors, each under their own account", async ({
  playwright,
}) => {
  const admin = await playwright.request.newContext({ baseURL: API });
  await apiLogin(admin, F.accounts.admin);
  const summary = await get(admin, "/api/admin/ai/usage/summary?period=last30");
  const users = await get(admin, "/api/admin/ai/usage/users?period=last30");
  await admin.dispose();

  expect(confirmed(summary), "installation total is the sum of both authors").toBe(
    F.confirmed_a + F.confirmed_b,
  );
  const byUser = users.users ?? {};
  expect(Object.keys(byUser)).toEqual(
    expect.arrayContaining([F.accounts.author_a.id, F.accounts.author_b.id]),
  );
  const aTokens = Number(
    byUser[F.accounts.author_a.id]?.confirmed?.total_tokens ??
      byUser[F.accounts.author_a.id]?.total_tokens ??
      0,
  );
  const bTokens = Number(
    byUser[F.accounts.author_b.id]?.confirmed?.total_tokens ??
      byUser[F.accounts.author_b.id]?.total_tokens ??
      0,
  );
  expect(aTokens, "the administrator sees A's own figure").toBe(F.confirmed_a);
  expect(bTokens, "the administrator sees B's own figure").toBe(F.confirmed_b);
});

test("A12 accounting survives a backend restart", async ({ playwright }) => {
  const root = process.env.E2E_TEST_ROOT;
  if (!root) throw new Error("E2E_TEST_ROOT is required to restart the recorded backend");

  execFileSync(
    "powershell",
    [
      "-NoProfile",
      "-ExecutionPolicy",
      "Bypass",
      "-File",
      path.join(REPO_ROOT, "scripts", "c19r7_acceptance.ps1"),
      "-Action",
      "restart-backend",
      "-Root",
      root,
    ],
    // Inherited stdio on purpose: a captured pipe stays open for as long as the
    // restarted backend grandchild holds it.
    { cwd: REPO_ROOT, stdio: "inherit", timeout: 180000 },
  );

  const probe = await playwright.request.newContext({ baseURL: API });
  await expect
    .poll(async () => (await probe.get("/api/auth/status")).status(), {
      timeout: 120000,
      intervals: [1000, 2000, 5000],
    })
    .toBe(200);
  await probe.dispose();

  const a = await playwright.request.newContext({ baseURL: API });
  await apiLogin(a, F.accounts.author_a);
  const reportA = await get(a, "/api/ai/usage/me?period=last30");
  await a.dispose();
  const b = await playwright.request.newContext({ baseURL: API });
  await apiLogin(b, F.accounts.author_b);
  const reportB = await get(b, "/api/ai/usage/me?period=last30");
  await b.dispose();

  expect(reportA.scope?.owner_id).toBe(F.accounts.author_a.id);
  expect(confirmed(reportA), "A's settled usage survives the restart").toBe(F.confirmed_a);
  expect(confirmed(reportB), "B's settled usage survives the restart").toBe(F.confirmed_b);

  // The files themselves are unchanged: a restart re-reads, it does not rewrite.
  const after = state();
  expect(after.rows_a.length).toBe(3);
  expect(after.rows_b.length).toBe(2);
  expect(after.owners_a).toEqual([F.accounts.author_a.id]);
  expect(after.owners_b).toEqual([F.accounts.author_b.id]);
});

test("A13 re-reading settles nothing twice", async () => {
  // Two consecutive reads of the same window, and the fixture's own second
  // pass: neither adds a row nor moves a figure.
  const again = state();
  expect(again.rows_a.length).toBe(3);
  expect(again.rows_b.length).toBe(2);
  expect(again.confirmed_a).toBe(F.confirmed_a);
  expect(again.confirmed_b).toBe(F.confirmed_b);
  const ids = [...again.rows_a, ...again.rows_b].map((row) => row.reservation_id);
  expect(new Set(ids).size, "every reservation id is unique").toBe(ids.length);
});

test("A14 no credential reaches an accounting response", async () => {
  expect(bodies.length, "accounting bodies were observed").toBeGreaterThan(5);
  for (const body of bodies) {
    expect(body, "the synthetic provider key is never echoed").not.toContain(
      "c19r7-synthetic-key",
    );
    expect(body).not.toMatch(/Traceback|deeptutor\.|sqlite3|File "/);
    expect(body).not.toMatch(/sk-[A-Za-z0-9]{8,}/);
  }
});

test("A15 the learner dashboard shows the persisted owner figures", async ({ page }) => {
  await loginThroughForm(
    page,
    WEB,
    F.accounts.author_a.username,
    F.accounts.author_a.password,
  );
  await page.goto(`${WEB}/settings/ai-usage`, { waitUntil: "domcontentloaded" });
  const confirmedCard = page.getByTestId("confirmed-total");
  await expect(confirmedCard, "the usage page is rendered").toBeVisible({
    timeout: 60000,
  });
  await expect
    .poll(
      async () => Number((await confirmedCard.textContent())?.replace(/[^0-9]/g, "") || 0),
      { timeout: 30000, intervals: [500, 1000, 2000] },
    )
    .toBe(F.confirmed_a);
  // The other author's account id is never rendered.
  await expect(page.locator("body")).not.toContainText(F.accounts.author_b.id);
  await page.screenshot({
    path: path.join(EVIDENCE, "a15-author-usage-dashboard.png"),
    fullPage: true,
  });
});

test("A16 the owner is the session, not the workspace the request happens to run in", async ({
  playwright,
}) => {
  // Same installation, same upstream, same model: only the session differs.
  const a = await playwright.request.newContext({ baseURL: API });
  await apiLogin(a, F.accounts.author_a);
  const reportA = await get(a, "/api/ai/usage/me?period=last30");
  await a.dispose();

  const b = await playwright.request.newContext({ baseURL: API });
  await apiLogin(b, F.accounts.author_b);
  const reportB = await get(b, "/api/ai/usage/me?period=last30");
  await b.dispose();

  expect(reportA.scope?.owner_id).not.toBe(reportB.scope?.owner_id);
  expect(reportA.scope?.scope).toBe(reportB.scope?.scope);
  expect(confirmed(reportA) + confirmed(reportB)).toBe(
    F.confirmed_a + F.confirmed_b,
  );
  // Neither report is the installation aggregate.
  expect(reportA).not.toHaveProperty("by_user");
  expect(reportB).not.toHaveProperty("by_user");
});
