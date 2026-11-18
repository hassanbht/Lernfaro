/**
 * Phase 4.30.2 — final browser acceptance and security evidence.
 *
 * Closes the four gaps left by Phase 4.30 / 4.30.1:
 *   1. Cross-learner access attempts issued from learner A's real authenticated
 *      browser context (not from a test-only HTTP client).
 *   2. Both learners start at revision 1, so A's update proves B is untouched.
 *   3. Real Tab / Shift+Tab traversal — no element.focus() anywhere.
 *   4. Desktop, 390px mobile, Persian RTL, Austrian German and Chinese
 *      screenshots of the CourseReview update surface.
 *
 * Requires: a running backend (E2E_LIVE_API) and web app (E2E_LIVE_WEB) that
 * both share DEEPTUTOR_HOME, because the fixture seeds state through the same
 * isolated runtime home the server reads.
 */
import { execFileSync } from "node:child_process";
import path from "node:path";
import fs from "node:fs";

import { expect, test, type BrowserContext, type Page } from "@playwright/test";

const API = process.env.E2E_LIVE_API || "http://127.0.0.1:8199";
const WEB = process.env.E2E_LIVE_WEB || "http://127.0.0.1:3010";
const REPO_ROOT = path.resolve(__dirname, "..", "..", "..");
const RUNTIME_HOME = process.env.DEEPTUTOR_HOME || path.join(REPO_ROOT, ".tmp-430-home");
const EVIDENCE_DIR = path.join(REPO_ROOT, "docs-for-user", "e2e-evidence", "phase-4-30-2");

type VisualAudit = {
  name: string;
  lang: string;
  dir: string;
  docOverflow: number;
  sectionOverflow: number;
  buttons: { text: string; width: number; height: number; left: number; right: number }[];
  rawLookingKeys: string[];
  unnamedControls: number;
};

const visualAudits: VisualAudit[] = [];

function runFixture(command: "seed" | "snapshot", username?: string) {
  const args = ["-m", "tests.e2e_fixtures.course_revision_update_fixture", command];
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
    maxBuffer: 64 * 1024 * 1024,
  });
  const lines = output.trim().split(/\r?\n/).filter(Boolean);
  return JSON.parse(lines[lines.length - 1]);
}

async function login(page: Page, username: string, password: string) {
  await page.goto(`${WEB}/login`);
  await page.locator("#username").fill(username);
  await page.locator("#password").fill(password);
  await page.locator('form button[type="submit"]').click();
  await page.waitForURL((url) => !url.pathname.startsWith("/login"), { timeout: 60_000 });
  // Adults-only deployments gate the rest of the app behind one acknowledgement.
  // Wait for the gate instead of sampling it: on a fresh runtime home it appears
  // a moment after the post-login redirect, and a missed click leaves the whole
  // run staring at the declaration dialog.
  await page.goto(`${WEB}`);
  await dismissAgeGate(page, 25_000);
}

async function dismissAgeGate(page: Page, timeout = 3_000) {
  const ack = page.getByRole("button", { name: "I am 18 or older" });
  const appeared = await ack
    .waitFor({ state: "visible", timeout })
    .then(() => true)
    .catch(() => false);
  if (!appeared) return false;
  await ack.click();
  await ack.waitFor({ state: "hidden", timeout: 30_000 }).catch(() => undefined);
  return true;
}

async function whoami(ctx: BrowserContext) {
  const r = await ctx.request.get(API + "/api/auth/status");
  return (await r.json()) as { authenticated: boolean; user_id: string; username: string };
}

async function snap(page: Page, name: string) {
  fs.mkdirSync(EVIDENCE_DIR, { recursive: true });
  await page.screenshot({ path: path.join(EVIDENCE_DIR, name), fullPage: true });
}

function section(p: Page) {
  return p.locator('section[aria-labelledby="start-learning"]');
}

type ActiveInfo = { tag: string; text: string; aria: string; role: string };

async function activeInfo(p: Page): Promise<ActiveInfo> {
  return p.evaluate(() => {
    const el = document.activeElement as HTMLElement | null;
    return {
      tag: el?.tagName || "",
      text: (el?.textContent || "").replace(/\s+/g, " ").trim(),
      aria: el?.getAttribute("aria-label") || "",
      role: el?.getAttribute("role") || "",
    };
  });
}

/** Press Tab (or Shift+Tab) until the focused element matches, one press at a time. */
async function tabUntil(
  p: Page,
  match: (info: ActiveInfo) => boolean,
  { max = 240, reverse = false }: { max?: number; reverse?: boolean } = {},
) {
  const key = reverse ? "Shift+Tab" : "Tab";
  for (let i = 1; i <= max; i++) {
    await p.keyboard.press(key);
    const info = await activeInfo(p);
    if (match(info)) return { presses: i, info };
  }
  throw new Error(`focus target not reached after ${max} × ${key} presses`);
}

function installEventRecorder(p: Page) {
  return p.evaluate(() => {
    const w = window as unknown as { __events: unknown[] };
    w.__events = [];
    const active = () => {
      const el = document.activeElement as HTMLElement | null;
      return {
        tag: el?.tagName || "",
        text: (el?.textContent || "").replace(/\s+/g, " ").trim().slice(0, 60),
        aria: el?.getAttribute("aria-label") || "",
      };
    };
    for (const type of ["keydown", "keyup", "click"]) {
      document.addEventListener(
        type,
        (event) => {
          const e = event as KeyboardEvent | MouseEvent;
          w.__events.push({
            type: e.type,
            trusted: e.isTrusted,
            key: (e as KeyboardEvent).key || "",
            shift: (e as KeyboardEvent).shiftKey ?? false,
            target: (e.target as HTMLElement | null)?.tagName || "",
            targetText: ((e.target as HTMLElement | null)?.textContent || "")
              .replace(/\s+/g, " ")
              .trim()
              .slice(0, 60),
            active: active(),
          });
        },
        true,
      );
    }
  });
}

async function auditVisual(p: Page, name: string): Promise<VisualAudit> {
  const raw = await p.evaluate(() => {
    const doc = document.documentElement;
    const sectionEl = document.querySelector('section[aria-labelledby="start-learning"]');
    const buttons = Array.from(sectionEl?.querySelectorAll("button") ?? []).map((b) => {
      const r = b.getBoundingClientRect();
      return {
        text: (b.textContent || "").replace(/\s+/g, " ").trim(),
        width: Math.round(r.width),
        height: Math.round(r.height),
        left: Math.round(r.left),
        right: Math.round(r.right),
        accessibleName: (b.getAttribute("aria-label") || b.textContent || "").trim(),
      };
    });
    const rawLookingKeys = Array.from(
      new Set(
        (document.body.innerText || "")
          .split("\n")
          .map((line) => line.trim())
          .filter((line) => /^[a-z][a-zA-Z0-9]*(\.[a-zA-Z0-9_]+){1,3}$/.test(line)),
      ),
    );
    return {
      lang: doc.lang,
      dir: doc.dir || "ltr",
      docOverflow: doc.scrollWidth - window.innerWidth,
      sectionOverflow: sectionEl
        ? (sectionEl as HTMLElement).scrollWidth - (sectionEl as HTMLElement).clientWidth
        : 0,
      buttons,
      rawLookingKeys,
    };
  });
  return {
    name,
    lang: raw.lang,
    dir: raw.dir,
    docOverflow: raw.docOverflow,
    sectionOverflow: raw.sectionOverflow,
    buttons: raw.buttons.map(({ text, width, height, left, right }) => ({
      text,
      width,
      height,
      left,
      right,
    })),
    rawLookingKeys: raw.rawLookingKeys,
    unnamedControls: raw.buttons.filter((b) => !b.accessibleName).length,
  };
}

test.describe.configure({ mode: "serial", timeout: 1_200_000 });

let F: {
  learner_a: { username: string; password: string };
  learner_b: { username: string; password: string };
  course_id: string;
  path_id: string;
  b_private_path: string;
  kp0: string;
  kp1: string;
  kp_reset: string;
  a_mastery: Record<string, number>;
  b_mastery: Record<string, number>;
  a_attempts: number;
  b_attempts: number;
};

test.beforeAll(async () => {
  F = runFixture("seed") as typeof F;
});

test("Phase 4.30.2 two-learner isolation, keyboard and locale acceptance", async ({
  browser,
}) => {
  const ctxA = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const ctxB = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const pageA = await ctxA.newPage();
  const pageB = await ctxB.newPage();

  // ------------------------------------------------------------------ identity
  await login(pageA, F.learner_a.username, F.learner_a.password);
  await login(pageB, F.learner_b.username, F.learner_b.password);

  const idA = await whoami(ctxA);
  const idB = await whoami(ctxB);
  expect(idA.authenticated, "A authenticated by the server").toBe(true);
  expect(idB.authenticated, "B authenticated by the server").toBe(true);
  expect(idA.user_id, "distinct server-side user ids").not.toBe(idB.user_id);
  expect(idA.username).toBe(F.learner_a.username);
  expect(idB.username).toBe(F.learner_b.username);

  fs.mkdirSync(EVIDENCE_DIR, { recursive: true });
  fs.writeFileSync(
    path.join(EVIDENCE_DIR, "identities.json"),
    JSON.stringify({ learner_a: idA, learner_b: idB }, null, 2),
    "utf8",
  );

  // ------------------------------------------------- both learners at revision 1
  const beforeA = runFixture("snapshot", F.learner_a.username);
  const beforeB = runFixture("snapshot", F.learner_b.username);
  expect(beforeA.paths[F.path_id].source_course_revision, "A starts at rev 1").toBe(1);
  expect(beforeB.paths[F.path_id].source_course_revision, "B starts at rev 1").toBe(1);
  expect(beforeA.paths[F.path_id].revision_updates).toEqual([]);
  expect(beforeB.paths[F.path_id].revision_updates).toEqual([]);
  expect(beforeA.paths[F.path_id].mastery_levels).toMatchObject(F.a_mastery);
  expect(beforeB.paths[F.path_id].mastery_levels).toMatchObject(F.b_mastery);
  expect(beforeA.paths[F.path_id].quiz_attempts.length).toBe(F.a_attempts);
  expect(beforeB.paths[F.path_id].quiz_attempts.length).toBe(F.b_attempts);
  expect(beforeB.paths[F.b_private_path], "B owns a private path").toBeTruthy();

  // ------------------------------------- responsive / locale visual acceptance
  const storageA = await ctxA.storageState();

  async function captureLocale(
    name: string,
    locale: string,
    viewport: { width: number; height: number },
  ) {
    const ctx = await browser.newContext({ storageState: storageA, viewport });
    await ctx.addInitScript((lang) => {
      try {
        localStorage.setItem("deeptutor-language", lang as string);
      } catch {
        /* storage may be unavailable; the default locale still renders */
      }
    }, locale);
    const p = await ctx.newPage();
    await p.goto(`${WEB}/course-factory/${F.course_id}`, { waitUntil: "domcontentloaded" });
    await dismissAgeGate(p);
    await expect(section(p)).toBeVisible({ timeout: 90_000 });

    const buttons = section(p).locator("button");
    await expect(buttons, `${name}: update available, single action`).toHaveCount(1, {
      timeout: 60_000,
    });
    const lang = await p.evaluate(() => document.documentElement.lang);
    expect(lang.toLowerCase().split("-")[0], `${name}: document language`).toBe(
      locale.split("-")[0],
    );
    if (locale === "fa-IR") {
      expect(await p.evaluate(() => document.documentElement.dir), "fa-IR is RTL").toBe("rtl");
    }
    await p.waitForTimeout(600);
    await section(p).scrollIntoViewIfNeeded();
    await p.waitForTimeout(200);
    visualAudits.push(await auditVisual(p, `${name}-update-available`));
    await snap(p, `${name}-update-available.png`);
    await section(p).screenshot({
      path: path.join(EVIDENCE_DIR, `${name}-update-available-section.png`),
    });

    if (name === "mobile-en-390") {
      // Keyboard focus visibility on a 390px viewport: reach the control with
      // real Tab traversal and capture the focus indicator it renders.
      const reachedMobile = await tabUntil(p, (i) => i.text === "Review update", {
        max: 160,
      });
      expect(reachedMobile.info.tag).toBe("BUTTON");
      const ring = await p.evaluate(() => {
        const el = document.activeElement as HTMLElement;
        const s = getComputedStyle(el);
        return { outlineStyle: s.outlineStyle, outlineWidth: parseFloat(s.outlineWidth || "0") };
      });
      expect(ring.outlineStyle, "mobile focus indicator is an outline").toBe("solid");
      expect(ring.outlineWidth, "mobile outline is at least 2px").toBeGreaterThanOrEqual(2);
      await section(p).scrollIntoViewIfNeeded();
      await snap(p, `${name}-focus-ring.png`);
      await section(p).screenshot({
        path: path.join(EVIDENCE_DIR, `${name}-focus-ring-section.png`),
      });
    }

    await buttons.first().click();
    await expect(buttons, `${name}: preview open, confirm + keep`).toHaveCount(2, {
      timeout: 60_000,
    });
    await p.waitForTimeout(600);
    await section(p).scrollIntoViewIfNeeded();
    await p.waitForTimeout(200);
    visualAudits.push(await auditVisual(p, `${name}-preview-open`));
    await snap(p, `${name}-preview-open.png`);
    await section(p).screenshot({
      path: path.join(EVIDENCE_DIR, `${name}-preview-open-section.png`),
    });
    await ctx.close();
  }

  await captureLocale("desktop-en-1440", "en", { width: 1440, height: 900 });
  await captureLocale("mobile-en-390", "en", { width: 390, height: 844 });
  await captureLocale("mobile-fa-390", "fa-IR", { width: 390, height: 844 });
  await captureLocale("desktop-de-1440", "de-AT", { width: 1440, height: 900 });
  await captureLocale("desktop-zh-1440", "zh", { width: 1440, height: 900 });
  await captureLocale("mobile-zh-390", "zh", { width: 390, height: 844 });

  // -------------------------------------------------- learner A keyboard journey
  await pageA.goto(`${WEB}/course-factory/${F.course_id}`, { waitUntil: "domcontentloaded" });
  await expect(section(pageA)).toBeVisible({ timeout: 90_000 });
  await expect(section(pageA).locator("button")).toHaveCount(1, { timeout: 60_000 });

  await installEventRecorder(pageA);

  const natural = await activeInfo(pageA);
  expect(natural.tag, "page starts with body focused (no scripted focus)").toBe("BODY");

  // 1. Real Tab traversal from the natural initial focus to the update control.
  const reached = await tabUntil(pageA, (i) => i.text === "Review update");
  expect(reached.info.tag).toBe("BUTTON");
  await expect(section(pageA).getByRole("button", { name: "Review update" })).toBeFocused();

  const focusRing = await pageA.evaluate(() => {
    const el = document.activeElement as HTMLElement;
    const s = getComputedStyle(el);
    return { outlineStyle: s.outlineStyle, outlineWidth: parseFloat(s.outlineWidth || "0") };
  });
  expect(focusRing.outlineStyle, "focused control shows an outline").toBe("solid");
  expect(focusRing.outlineWidth, "outline is at least 2px").toBeGreaterThanOrEqual(2);

  // 2. Activate with a trusted Enter keypress.
  await pageA.keyboard.press("Enter");
  await expect(section(pageA).locator("button")).toHaveCount(2, { timeout: 60_000 });

  // 3. Focus must survive the panel replacing the button that opened it.
  const focusAfterOpen = await activeInfo(pageA);
  expect(
    focusAfterOpen.tag,
    "focus stays inside the preview panel after it opens",
  ).not.toBe("BODY");
  expect(focusAfterOpen.text).toBe("Keep current version");
  await snap(pageA, "journey-a-preview-open-keyboard-1440.png");
  await section(pageA).screenshot({
    path: path.join(EVIDENCE_DIR, "journey-a-preview-open-keyboard-section-1440.png"),
  });

  // 4. Reverse traversal among the preview controls.
  const backToConfirm = await tabUntil(pageA, (i) => i.text === "Confirm update", {
    reverse: true,
    max: 8,
  });
  expect(backToConfirm.info.tag).toBe("BUTTON");
  const forwardToKeep = await tabUntil(pageA, (i) => i.text === "Keep current version", {
    max: 8,
  });
  expect(forwardToKeep.info.tag).toBe("BUTTON");

  // 5. Close with Space (native button activation) — nothing must persist.
  await pageA.keyboard.press("Space");
  await expect(section(pageA).locator("button")).toHaveCount(1, { timeout: 60_000 });
  const focusAfterCancel = await activeInfo(pageA);
  expect(focusAfterCancel.text, "focus returns to the control that opened the panel").toBe(
    "Review update",
  );
  await snap(pageA, "journey-a-preview-cancelled-1440.png");

  const afterCancel = runFixture("snapshot", F.learner_a.username);
  expect(afterCancel.paths[F.path_id].source_course_revision, "cancel persists nothing").toBe(1);
  expect(afterCancel.paths[F.path_id].revision_updates).toEqual([]);

  // 6. Reopen using real traversal only: Tab away, Shift+Tab back, Enter.
  const away = await tabUntil(pageA, (i) => i.text !== "Review update", { max: 4 });
  expect(away.info.text).not.toBe("Review update");
  const back = await tabUntil(pageA, (i) => i.text === "Review update", {
    reverse: true,
    max: 8,
  });
  expect(back.presses, "traversal moved focus at least once").toBeGreaterThan(0);
  await expect(section(pageA).getByRole("button", { name: "Review update" })).toBeFocused();
  await pageA.keyboard.press("Enter");
  await expect(section(pageA).locator("button")).toHaveCount(2, { timeout: 60_000 });

  // 7. Reach Confirm update by keyboard and confirm.
  const toConfirm = await tabUntil(pageA, (i) => i.text === "Confirm update", {
    reverse: true,
    max: 8,
  });
  expect(toConfirm.info.tag).toBe("BUTTON");
  await pageA.keyboard.press("Enter");

  await expect(pageA.getByText(/Learning path updated to revision 2/i)).toBeVisible({
    timeout: 90_000,
  });
  await snap(pageA, "journey-a-confirmed-1440.png");
  await section(pageA).screenshot({
    path: path.join(EVIDENCE_DIR, "journey-a-confirmed-section-1440.png"),
  });

  // -------------------------------------------- trusted keyboard event evidence
  const events = (await pageA.evaluate(() => (window as unknown as { __events: unknown[] }).__events)) as {
    type: string;
    trusted: boolean;
    key: string;
    shift: boolean;
    target: string;
    targetText: string;
    active: { tag: string; text: string };
  }[];
  expect(events.length, "keyboard/pointer events captured").toBeGreaterThan(10);
  expect(events.every((e) => e.trusted === true), "every captured event is trusted").toBe(true);
  expect(
    events.some((e) => e.type === "keydown" && e.key === "Tab" && !e.shift),
    "forward Tab keydowns observed",
  ).toBe(true);
  expect(
    events.some((e) => e.type === "keydown" && e.key === "Tab" && e.shift),
    "Shift+Tab keydowns observed",
  ).toBe(true);
  expect(
    events.some((e) => e.type === "keydown" && e.key === "Enter"),
    "Enter keydowns observed",
  ).toBe(true);
  expect(
    events.some((e) => e.type === "keydown" && (e.key === " " || e.key === "Spacebar")),
    "Space keydowns observed",
  ).toBe(true);
  expect(
    events.some((e) => e.type === "click" && e.target === "BUTTON"),
    "browser-generated activation click observed",
  ).toBe(true);

  fs.mkdirSync(EVIDENCE_DIR, { recursive: true });
  fs.writeFileSync(
    path.join(EVIDENCE_DIR, "keyboard-event-trace.json"),
    JSON.stringify(events, null, 2),
    "utf8",
  );

  // ---------------------------------------------------------------- persisted
  await pageA.reload({ waitUntil: "domcontentloaded" });
  await expect(section(pageA)).toBeVisible({ timeout: 90_000 });
  // The reloaded UI must reflect the persisted revision, not the pre-update one.
  await expect(
    section(pageA),
    "after reload the path is reported on the published revision",
  ).toContainText("Your learning path is on the published revision.", { timeout: 60_000 });
  await expect(section(pageA).locator("button"), "no update left to review").toHaveCount(0);
  await section(pageA).scrollIntoViewIfNeeded();
  await snap(pageA, "journey-a-reloaded-1440.png");
  await section(pageA).screenshot({
    path: path.join(EVIDENCE_DIR, "journey-a-reloaded-section-1440.png"),
  });

  // --------------------------- cross-learner access from A's browser context
  const own = await ctxA.request.get(API + `/api/mastery-paths/progress/${F.path_id}`);
  expect(own.status(), "A can read its own path").toBe(200);
  const ownBody = await own.json();
  expect(ownBody.source_course_revision).toBe(2);
  expect(ownBody.mastery_levels[F.kp0]).toBeCloseTo(0.42, 5);

  const listA = await ctxA.request.get(API + "/api/mastery-paths/progress");
  expect(listA.status()).toBe(200);
  expect(JSON.stringify(await listA.json())).not.toContain(F.b_private_path);

  const crossRead = await ctxA.request.get(
    API + `/api/mastery-paths/progress/${F.b_private_path}`,
  );
  expect(crossRead.status(), "A cannot read B's private path").toBe(404);
  const crossReadText = await crossRead.text();
  expect(crossReadText).not.toContain("0.77");
  expect(crossReadText.toLowerCase()).not.toContain("private goal");

  const crossDelete = await ctxA.request.delete(
    API + `/api/mastery-paths/progress/${F.b_private_path}`,
  );
  expect([403, 404], "A cannot delete B's private path").toContain(crossDelete.status());

  // The revision-update surface resolves the path from the caller's own
  // identity, so A can only ever preview its own path — assert that explicitly
  // instead of inventing a B-addressed URL it does not accept.
  const ownPreview = await ctxA.request.get(
    API + `/api/course-factory/courses/${F.course_id}/learning-path/revision-update`,
  );
  expect(ownPreview.status()).toBe(200);
  const ownPlan = await ownPreview.json();
  expect(ownPlan.plan.path_id).toBe(F.path_id);
  expect(ownPlan.plan.state).toBe("current");

  // B's private path is untouched by the denied attempts.
  const bPrivateForB = await ctxB.request.get(API + `/api/mastery-paths/progress/${F.b_private_path}`);
  expect(bPrivateForB.status(), "B still reads its own private path").toBe(200);
  const bPrivateBody = await bPrivateForB.json();
  expect(bPrivateBody.mastery_levels["b-private-kp0"]).toBeCloseTo(0.77, 5);

  // --------------------------------------- learner B is untouched by A's update
  await pageB.goto(`${WEB}/course-factory/${F.course_id}`, { waitUntil: "domcontentloaded" });
  await expect(section(pageB)).toBeVisible({ timeout: 90_000 });
  await expect(
    section(pageB),
    "B still sees its own path on the earlier revision",
  ).toContainText("keeps the earlier revision", { timeout: 60_000 });
  await expect(
    section(pageB).getByRole("button", { name: "Review update" }),
    "B can still review its own update",
  ).toBeVisible({ timeout: 60_000 });
  await section(pageB).scrollIntoViewIfNeeded();
  await snap(pageB, "journey-b-still-revision-1-1440.png");
  await section(pageB).screenshot({
    path: path.join(EVIDENCE_DIR, "journey-b-still-revision-1-section-1440.png"),
  });

  const afterB = runFixture("snapshot", F.learner_b.username);
  expect(afterB.paths[F.path_id].source_course_revision, "B stays at rev 1").toBe(1);
  expect(afterB.paths[F.path_id].revision_updates).toEqual([]);
  expect(afterB.paths[F.path_id].mastery_levels).toMatchObject(F.b_mastery);
  expect(afterB.paths[F.path_id].quiz_attempts.length).toBe(F.b_attempts);
  expect(afterB.paths[F.b_private_path].mastery_levels["b-private-kp0"]).toBeCloseTo(0.77, 5);

  // ------------------------------------- learner A applied exactly one update
  const afterA = runFixture("snapshot", F.learner_a.username);
  const pathA = afterA.paths[F.path_id];
  expect(pathA.source_course_revision).toBe(2);
  expect(pathA.revision_updates.length, "exactly one update applied").toBe(1);
  const record = pathA.revision_updates[0];
  expect(record.from_revision).toBe(1);
  expect(record.to_revision).toBe(2);
  expect(record.retained.length, "retained objectives").toBe(2);
  expect(record.reset.length, "reset objectives").toBe(1);
  expect(record.added.length, "added objectives").toBe(1);
  expect(record.removed.length, "removed objectives").toBe(1);

  // Retained mastery survives; the reset objective's old mastery does not.
  expect(pathA.mastery_levels[F.kp0]).toBeCloseTo(0.42, 5);
  expect(pathA.mastery_levels[F.kp_reset], "reset objective drops old mastery").toBeUndefined();
  expect(pathA.mastery_levels[record.reset[0]], "reset objective starts clean").toBeUndefined();

  // Recorded assessment history is preserved, not fabricated or dropped.
  expect(pathA.quiz_attempts.length, "no attempts added or dropped").toBe(F.a_attempts);
  expect(
    pathA.quiz_attempts.filter((a: { knowledge_point_id: string }) => a.knowledge_point_id === F.kp_reset)
      .length,
    "archived reset objective keeps its history",
  ).toBe(1);

  // ------------------------------------------------------ visual inspection
  const failures: string[] = [];
  for (const audit of visualAudits) {
    if (audit.docOverflow > 1) failures.push(`${audit.name}: page overflows by ${audit.docOverflow}px`);
    if (audit.sectionOverflow > 1)
      failures.push(`${audit.name}: update section overflows by ${audit.sectionOverflow}px`);
    if (audit.rawLookingKeys.length > 0)
      failures.push(`${audit.name}: raw keys ${audit.rawLookingKeys.join(", ")}`);
    if (audit.unnamedControls > 0)
      failures.push(`${audit.name}: ${audit.unnamedControls} unnamed control(s)`);
    for (const b of audit.buttons) {
      if (b.width <= 0 || b.height <= 0) failures.push(`${audit.name}: zero-size "${b.text}"`);
      if (b.left < -1 || b.right > (audit.name.includes("mobile") ? 391 : 1441))
        failures.push(`${audit.name}: "${b.text}" outside viewport (${b.left}..${b.right})`);
    }
  }
  fs.writeFileSync(
    path.join(EVIDENCE_DIR, "visual-audit.json"),
    JSON.stringify(visualAudits, null, 2),
    "utf8",
  );
  fs.writeFileSync(
    path.join(EVIDENCE_DIR, "final-state-learner-a.json"),
    JSON.stringify(afterA, null, 2),
    "utf8",
  );
  fs.writeFileSync(
    path.join(EVIDENCE_DIR, "final-state-learner-b.json"),
    JSON.stringify(afterB, null, 2),
    "utf8",
  );
  expect(failures, `visual defects: ${failures.join(" | ")}`).toEqual([]);

  await ctxA.close();
  await ctxB.close();
});
