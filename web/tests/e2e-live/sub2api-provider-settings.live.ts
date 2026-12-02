/**
 * C19-R7 — Sub2API administrator browser acceptance and the twelve models.
 *
 * The topology is the one this phase must prove: the real production Next.js
 * frontend, its native API proxy, the real Product backend, and a synthetic
 * Sub2API-compatible upstream that this test owns on loopback. No live gateway
 * is contacted, no real key exists anywhere, and the upstream refuses (and
 * counts) any inference request, so a passing run cannot have dispatched one.
 *
 * What this suite is allowed to claim: the administrator can create, test,
 * save, apply, reload, restart-verify and edit a Sub2API connection through the
 * browser, the twelve owner-reported identifiers are offered and persist, and
 * no credential crosses the API boundary. It says nothing about whether those
 * models are qualified for real inference.
 */
import { expect, test } from "@playwright/test";
import { execFileSync } from "node:child_process";
import http from "node:http";
import fs from "node:fs";
import path from "node:path";

import { REPO_ROOT, loginThroughForm, runFixture } from "./runtime";

const WEB = process.env.E2E_LIVE_WEB || "";
const SUITE = "sub2api-provider-settings";
const EVIDENCE = path.resolve(
  process.env.E2E_EVIDENCE_DIR || path.join(REPO_ROOT, "docs-for-user", "e2e-evidence", "c19r7"),
);

/** Exactly the identifiers the owner reported as working. */
const OWNER_MODELS = [
  "gpt-6",
  "gpt-6-astra",
  "gpt-6-sol",
  "gpt-6-luna",
  "gpt-6.1-sol",
  "gpt-6.1-terra",
  "gpt-6.2-sol",
  "gpt-6.2-astra",
  "gpt-5.6",
  "gpt-5.6-sol",
  "gpt-5.6-terra",
  "gpt-5.6-luna",
];

/** The subset the synthetic upstream actually enumerates. */
const ENUMERATED = ["gpt-6", "gpt-5.6", "gpt-6.1-sol"];

let ADMIN = "";
let LEARNER = "";
let PASSWORD = "";
let SECRET = "";
let BASE_URL = "";
let EDIT_URL = "";
let server: http.Server | null = null;
let modelReads = 0;
let completionAttempts = 0;
let connectionId = "";
/** Every settings payload the browser received, for the credential-leak scan. */
const settingsBodies: string[] = [];

test.describe.configure({ mode: "serial" });

function port(url: string): string {
  return new URL(url).port;
}

test.beforeAll(async ({ playwright }) => {
  test.skip(!WEB, "E2E_LIVE_WEB unset");
  const provisioned = runFixture(SUITE, "tests.e2e_fixtures.auth_fixture", ["provision"]);
  ADMIN = String(provisioned.admin.username);
  LEARNER = String(provisioned.learner.username);
  PASSWORD = String(provisioned.password);
  SECRET = `sk-synthetic-c19r7-${Date.now().toString(36)}`;

  // A deterministic Sub2API-compatible transport. It enumerates only three of
  // the twelve models, so the remaining nine must arrive as owner-reported
  // candidates: that is the merge this phase has to prove.
  server = http.createServer((request, response) => {
    const url = request.url || "";
    // Any path the product derives from a base URL ends in /models, including
    // the edited endpoint left behind by the connection test above.
    if (url.includes("/models")) {
      modelReads += 1;
      response.writeHead(200, { "content-type": "application/json" });
      response.end(
        JSON.stringify({
          object: "list",
          data: ENUMERATED.map((id) => ({ id, object: "model", owned_by: "synthetic" })),
        }),
      );
      return;
    }
    if (url.startsWith("/v1/chat/completions")) {
      completionAttempts += 1;
      response.writeHead(403, { "content-type": "application/json" });
      response.end(JSON.stringify({ error: { message: "synthetic upstream refuses inference" } }));
      return;
    }
    response.writeHead(404, { "content-type": "application/json" });
    response.end(JSON.stringify({ error: { message: "not found" } }));
  });
  await new Promise<void>((resolve) => server!.listen(0, "127.0.0.1", resolve));
  const address = server.address();
  if (address === null || typeof address === "string") throw new Error("synthetic upstream did not bind");
  BASE_URL = `http://127.0.0.1:${address.port}/v1`;
  EDIT_URL = `http://127.0.0.1:${address.port}/v1/edited`;
  fs.mkdirSync(EVIDENCE, { recursive: true });

  const probe = await playwright.request.newContext({ baseURL: WEB });
  expect((await probe.get("/api/auth/status")).status()).toBe(200);
  await probe.dispose();
});

test.afterAll(async () => {
  if (server) await new Promise<void>((resolve) => server!.close(() => resolve()));
});

async function openConnections(page: any) {
  await page.goto(`${WEB}/settings/connections`, { waitUntil: "domcontentloaded" });
  // The rail renders once the settings store has loaded the catalog.
  await expect(page.getByRole("button", { name: /^Add provider$/ })).toBeVisible({ timeout: 60000 });
}

async function catalog(page: any) {
  const response = await page.request.get(`${WEB}/api/settings/catalog`);
  expect(response.status(), "the catalog is readable").toBe(200);
  const text = await response.text();
  settingsBodies.push(text);
  return JSON.parse(text);
}

function sub2apiConnections(body: any): any[] {
  return (body?.catalog?.connections ?? []).filter(
    (connection: any) => connection.provider === "sub2api_standalone",
  );
}

test("B: administrator creates, tests, applies, reloads, edits and keeps a Sub2API connection", async ({
  page,
}) => {
  test.setTimeout(300000);
  const consoleErrors: string[] = [];
  page.on("console", (message: any) => {
    if (message.type() === "error") consoleErrors.push(message.text());
  });
  page.on("response", async (response: any) => {
    // The settings surface loads its catalog from /api/settings, and applies
    // return it from /api/settings/apply. Both must be free of the credential.
    const pathname = new URL(response.url()).pathname;
    if (pathname === "/api/settings" || pathname.startsWith("/api/settings/")) {
      settingsBodies.push(await response.text().catch(() => ""));
    }
  });

  // B1 — administrator login through the rendered form.
  await loginThroughForm(page, WEB, ADMIN, PASSWORD);

  // B2 — the connections surface.
  await openConnections(page);

  // B3/B4/B5 — add a sub2api_standalone connection with a synthetic endpoint and key.
  await page.getByRole("button", { name: /^Add provider$/ }).click();
  const search = page.getByLabel("Search providers");
  await expect(search).toBeVisible({ timeout: 15000 });
  await search.fill("sub2api");
  const option = page.getByRole("radio", { name: /sub2api/i }).first();
  await expect(option, "the Sub2API provider type is offered").toBeVisible({ timeout: 15000 });
  // The radio is visually hidden inside its card and the card's icon sits over
  // it, so the card is the control a person clicks.
  await page.locator('label:has(input[value="sub2api_standalone"])').first().click();
  await expect(option, "the Sub2API provider type is selected").toBeChecked({ timeout: 15000 });
  await page.getByRole("button", { name: /^Continue$/ }).click();

  const urlField = page.getByLabel("Provider URL").first();
  await expect(urlField).toBeVisible({ timeout: 15000 });
  await urlField.fill(BASE_URL);
  const keyField = page.getByLabel(/^API key$/).first();
  await expect(keyField).toBeVisible({ timeout: 15000 });
  await keyField.fill(SECRET);
  await expect(keyField, "the credential is masked while typing").toHaveAttribute("type", "password");

  // B6 — test the connection against the synthetic upstream.
  const tested = page.waitForResponse(
    (r: any) => new URL(r.url()).pathname === "/api/settings/test-provider" && r.request().method() === "POST",
    { timeout: 90000 },
  );
  await page.getByRole("button", { name: /^Test provider$/ }).click();
  const probeResponse = await tested;
  expect(probeResponse.status(), "the provider probe is accepted").toBe(200);
  const probeBody = await probeResponse.json();
  expect(probeBody.status, "the synthetic upstream is reachable").toBe("connected");
  expect(modelReads, "the probe read the synthetic model list").toBeGreaterThan(0);
  const offered = (probeBody.models ?? []).map((model: any) => model.id);
  expect(offered.length, "all twelve identifiers are offered by the product").toBe(OWNER_MODELS.length);
  expect(new Set(offered).size, "no duplicate candidates").toBe(OWNER_MODELS.length);
  expect([...offered].sort(), "the twelve identifiers are exact").toEqual([...OWNER_MODELS].sort());
  expect(
    (probeBody.candidate_models ?? []).map((model: any) => model.id).sort(),
    "only the nine un-enumerated identifiers are reported as candidates",
  ).toEqual([...OWNER_MODELS].filter((id) => !ENUMERATED.includes(id)).sort());
  await expect(
    page.getByText(/Model list retrieved/i),
    "the browser shows the retrieved model list",
  ).toBeVisible({ timeout: 30000 });

  // B7/B8 — apply the draft and wait for the server to accept it.
  const applied = page.waitForResponse(
    (r: any) =>
      new URL(r.url()).pathname === "/api/settings/apply" && r.request().method() === "POST",
    { timeout: 90000 },
  );
  await page.getByRole("button", { name: /^Apply changes$/ }).click();
  expect((await applied).status(), "the registry apply is accepted").toBe(200);

  // B9 — the persisted provider identity, read from the backend.
  const persisted = await catalog(page);
  const [connection] = sub2apiConnections(persisted);
  expect(connection, "the connection is persisted").toBeTruthy();
  connectionId = String(connection.id);
  expect(connection.base_url).toBe(BASE_URL);
  expect(connection.api_key, "the stored credential is never returned").toBe("***");
  expect(connection.name).toContain("Sub2API");

  // B10/B11/B12 — reload, the provider is still there and reports as saved.
  await openConnections(page);
  const railEntry = page.getByRole("button", { name: /Sub2API/i }).first();
  await expect(railEntry, "the saved provider is listed after reload").toBeVisible({ timeout: 30000 });
  await expect(
    page.getByText(/Not saved/),
    "a saved provider is not marked as an unsaved draft",
  ).toHaveCount(0);

  // B13 — the credential is masked in the editor after reload.
  await railEntry.click();
  const reloadedKey = page.getByLabel(/^API key$/).first();
  await expect(reloadedKey).toHaveValue("***", { timeout: 15000 });
  await expect(reloadedKey).toHaveAttribute("type", "password");
  await expect(page.getByText(SECRET), "the raw secret is never rendered").toHaveCount(0);

  // B14/B15 — a backend restart does not lose the configuration.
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
    { cwd: REPO_ROOT, stdio: "inherit", timeout: 180000 },
  );
  await expect
    .poll(async () => (await page.request.get(`${WEB}/api/auth/status`)).status(), {
      timeout: 120000,
      intervals: [1000, 2000, 5000],
    })
    .toBe(200);
  await loginThroughForm(page, WEB, ADMIN, PASSWORD);
  await openConnections(page);
  await expect(
    page.getByRole("button", { name: /Sub2API/i }).first(),
    "the provider survives a backend restart",
  ).toBeVisible({ timeout: 30000 });
  const afterRestart = await catalog(page);
  expect(sub2apiConnections(afterRestart)[0].base_url).toBe(BASE_URL);

  // B16/B17/B18 — edit the existing provider, apply, reload, verify.
  await page.getByRole("button", { name: /Sub2API/i }).first().click();
  const editField = page.getByLabel("Provider URL").first();
  await expect(editField).toHaveValue(BASE_URL, { timeout: 15000 });
  await editField.fill(EDIT_URL);
  const reApplied = page.waitForResponse(
    (r: any) =>
      new URL(r.url()).pathname === "/api/settings/apply" && r.request().method() === "POST",
    { timeout: 90000 },
  );
  await page.getByRole("button", { name: /^Apply changes$/ }).click();
  expect((await reApplied).status()).toBe(200);
  await openConnections(page);
  await page.getByRole("button", { name: /Sub2API/i }).first().click();
  await expect(
    page.getByLabel("Provider URL").first(),
    "the edited endpoint is persisted",
  ).toHaveValue(EDIT_URL, { timeout: 15000 });

  // B19 — a second, real change applied again must not create a second provider.
  const secondUrl = `${EDIT_URL}-second`;
  await page.getByLabel("Provider URL").first().fill(secondUrl);
  const againApplied = page.waitForResponse(
    (r: any) =>
      new URL(r.url()).pathname === "/api/settings/apply" && r.request().method() === "POST",
    { timeout: 90000 },
  );
  await page.getByRole("button", { name: /^Apply changes$/ }).click();
  expect((await againApplied).status()).toBe(200);
  const afterSecondApply = await catalog(page);
  expect(
    sub2apiConnections(afterSecondApply).length,
    "re-applying does not duplicate the provider",
  ).toBe(1);
  expect(sub2apiConnections(afterSecondApply)[0].base_url).toBe(secondUrl);

  // B21 — no credential ever crossed the API boundary.
  const bodies = settingsBodies.join("\n");
  expect(bodies.length, "settings responses were observed").toBeGreaterThan(0);
  expect(bodies).not.toContain(SECRET);
  const pageHtml = await page.content();
  expect(pageHtml).not.toContain(SECRET);

  // B22 — no blocking hydration error.
  const hydration = consoleErrors.filter((text: string) => /hydrat/i.test(text));
  expect(hydration, "no hydration error was logged").toEqual([]);
  await page.screenshot({ path: path.join(EVIDENCE, "b-provider-persisted.png"), fullPage: true });
});

test("B20: a learner cannot manage providers", async ({ page }) => {
  test.setTimeout(120000);
  await loginThroughForm(page, WEB, LEARNER, PASSWORD);
  await page.goto(`${WEB}/settings/connections`, { waitUntil: "domcontentloaded" });
  await expect(
    page.getByText(/Only administrators can manage providers/i),
    "the learner sees a refusal, not the editor",
  ).toBeVisible({ timeout: 60000 });
  await expect(page.getByRole("button", { name: /^Add provider$/ })).toHaveCount(0);
});

test("M: the twelve owner-reported models are selectable and persist", async ({ page }) => {
  test.setTimeout(420000);
  await loginThroughForm(page, WEB, ADMIN, PASSWORD);
  await page.goto(`${WEB}/settings/llm`, { waitUntil: "domcontentloaded" });

  const addModel = page.getByRole("button", { name: /^Add model$/ }).first();
  await expect(addModel, "the model page is ready").toBeVisible({ timeout: 60000 });

  // The model page models the Sub2API *connection* created above; it does not
  // create a second provider.
  const providerSelect = page.getByLabel("Configured provider").first();
  const addRow = async (model: string) => {
    await addModel.click();
    await expect(providerSelect).toBeVisible({ timeout: 20000 });
    const options = await providerSelect
      .locator("option")
      .evaluateAll((nodes: any[]) =>
        nodes.map((node) => ({ value: node.value, text: (node.textContent || "").trim() })),
      );
    const sub2api = options.find((option: any) => /sub2api/i.test(option.text));
    expect(sub2api, "the Sub2API connection is offered as a configured provider").toBeTruthy();
    await providerSelect.selectOption(String(sub2api!.value));
    // Manual entry: the add panel always accepts a typed identifier.
    await page.getByLabel("Model ID").first().fill(model);
    const cont = page.getByRole("button", { name: /^Continue$/ }).first();
    await expect(cont, `the model ${model} can be submitted`).toBeEnabled({ timeout: 15000 });
    await cont.click();
    await expect(cont, `the add panel closes after ${model}`).toBeHidden({ timeout: 30000 });
  };

  await addRow(ENUMERATED[0]);

  // Ask the product for this provider's model list. The identifiers come from
  // the synthetic upstream plus the owner-reported candidates, scoped to the
  // Sub2API connection and never to another provider.
  const listButton = page.getByRole("button", { name: /^Get model list$/ }).first();
  await expect(listButton, "the model editor is open").toBeVisible({ timeout: 30000 });
  const listing = page.waitForResponse(
    (r: any) => new URL(r.url()).pathname === "/api/settings/test-provider" && r.request().method() === "POST",
    { timeout: 90000 },
  );
  await listButton.click();
  expect((await listing).status()).toBe(200);
  await expect(
    page.getByText(/Model list retrieved/i).first(),
    "the product reports the retrieved list without claiming verified inference",
  ).toBeVisible({ timeout: 30000 });

  // The listed identifiers are real controls: open the editor's model field and
  // choose one, which replaces the row's identifier.
  const editorField = page.getByLabel("Model ID").first();
  await editorField.click();
  const list = page.getByRole("listbox", { name: "Model ID" }).first();
  await expect(list, "the discovered identifiers are offered as a list").toBeVisible({
    timeout: 15000,
  });
  const offered = (await list.getByRole("option").allInnerTexts()).map((text) => text.trim());
  expect([...offered].sort(), "all twelve identifiers are offered exactly").toEqual(
    [...OWNER_MODELS].sort(),
  );
  expect(new Set(offered).size, "no duplicate identifiers are offered").toBe(OWNER_MODELS.length);
  const chosen = "gpt-6-astra";
  await list.getByRole("option", { name: chosen, exact: true }).click();
  await expect(editorField, "choosing a listed identifier updates the model").toHaveValue(chosen, {
    timeout: 15000,
  });

  // Add the rest by manual entry, including the identifier the selection replaced.
  for (const model of OWNER_MODELS.filter((id) => id !== chosen)) await addRow(model);

  const applied = page.waitForResponse(
    (r: any) =>
      new URL(r.url()).pathname === "/api/settings/apply" && r.request().method() === "POST",
    { timeout: 120000 },
  );
  await page.getByRole("button", { name: /^Apply changes$/ }).click();
  expect((await applied).status()).toBe(200);

  const saved = await catalog(page);
  const models: string[] = (saved.catalog?.services?.llm?.profiles ?? []).flatMap(
    (profile: any) => (profile.models ?? []).map((model: any) => model.model),
  );
  expect(
    [...new Set(models)].sort(),
    "the twelve selected models are persisted for the Sub2API profile",
  ).toEqual([...OWNER_MODELS].sort());

  // Persist across a reload of the real page: the model rail must list every
  // identifier again, read from the controls the page actually renders rather
  // than from a count label it does not.
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(addModel, "the model page is ready after reload").toBeVisible({ timeout: 60000 });
  const railLabels = await page
    .locator("button[aria-pressed]")
    .evaluateAll((nodes: any[]) => nodes.map((node) => node.getAttribute("aria-label") || ""));
  const relisted = new Set<string>();
  for (const label of railLabels) {
    const tokens = label.split(/\s+/);
    for (const model of OWNER_MODELS) if (tokens.includes(model)) relisted.add(model);
  }
  expect(
    [...relisted].sort(),
    "the page lists the twelve models after reload",
  ).toEqual([...OWNER_MODELS].sort());

  // And across a backend restart.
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
    { cwd: REPO_ROOT, stdio: "inherit", timeout: 180000 },
  );
  await expect
    .poll(async () => (await page.request.get(`${WEB}/api/auth/status`)).status(), {
      timeout: 120000,
      intervals: [1000, 2000, 5000],
    })
    .toBe(200);
  const afterRestart = await catalog(page);
  const persistedModels: string[] = (afterRestart.catalog?.services?.llm?.profiles ?? []).flatMap(
    (profile: any) => (profile.models ?? []).map((model: any) => model.model),
  );
  expect(
    [...new Set(persistedModels)].sort(),
    "the twelve models survive a backend restart",
  ).toEqual([...OWNER_MODELS].sort());

  expect(completionAttempts, "no inference request was dispatched").toBe(0);
  await page.screenshot({ path: path.join(EVIDENCE, "m-twelve-models.png"), fullPage: true });
});
