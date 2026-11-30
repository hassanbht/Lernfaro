/**
 * Live admin UI acceptance: responsive users table + Persian AI usage (C17-R1).
 *
 * Two defects shipped through C17 because "the page rendered" was accepted as
 * coverage: the users table pushed the whole document sideways on a phone, and
 * the Persian dashboard showed English status values. Both are layout/i18n
 * facts, so the regression has to measure them in a real browser against the
 * real frontend — a DOM unit test cannot see either one.
 *
 * Opt-in through ``E2E_LIVE_WEB`` plus an admin account, like the other live
 * suites; nothing here invents a fixture or a mock.
 */
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { REPO_ROOT, loginThroughForm } from "./runtime";

const WEB = process.env.E2E_LIVE_WEB || "";
const ADMIN = process.env.E2E_ADMIN_USER || "e2e_ai_admin";
const ADMIN_PASSWORD = process.env.E2E_ADMIN_PASSWORD || "";

const EVIDENCE = path.resolve(
  process.env.E2E_EVIDENCE_DIR || path.join(REPO_ROOT, "evidence", "c17r1", "screenshots"),
);

const WIDTHS = [375, 402, 768, 1280];

// Ledger statuses the dashboard prints. Every one has a Persian entry in
// ``locales/fa-IR/app.json``; an English value here means a missing key.
const STATUS_TOKENS = [
  "completed",
  "ambiguous",
  "cancelled",
  "timed out",
  "released undispatched",
  "not attempted",
  "failed",
];

async function signIn(page: Page): Promise<void> {
  await loginThroughForm(page, WEB, ADMIN, ADMIN_PASSWORD);
}

test.describe.configure({ mode: "serial" });

test.beforeAll(() => {
  if (!WEB) test.skip(true, "E2E_LIVE_WEB is not set");
  if (!ADMIN_PASSWORD) test.skip(true, "E2E_ADMIN_PASSWORD is not set");
  // eslint-disable-next-line @typescript-eslint/no-var-requires
  require("node:fs").mkdirSync(EVIDENCE, { recursive: true });
});

test("admin users stays inside the viewport at phone and desktop widths", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await signIn(page);

  for (const width of WIDTHS) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto(`${WEB}/admin/users`, { waitUntil: "networkidle" });
    await expect(page.locator("table")).toBeVisible();

    // A clipped descendant still contributes to `scrollWidth`, so the assertion
    // is a real drag: if the document moves, the user has to pan the page.
    const moved = await page.evaluate(() => {
      window.scrollTo(600, 0);
      const x = Math.round(window.scrollX || document.scrollingElement!.scrollLeft || 0);
      window.scrollTo(0, 0);
      return x;
    });
    expect(moved, `document must not scroll horizontally at ${width}px`).toBe(0);

    // The data and the controls have to survive the fix: an overflow fix that
    // hides the role column would pass the assertion above and fail the point.
    const headers = await page.$$eval("table thead th", (cells) =>
      cells.map((cell) => (cell.textContent || "").trim()).filter(Boolean),
    );
    expect(headers.length, "users table keeps its columns").toBeGreaterThanOrEqual(4);
    await expect(page.getByRole("button", { name: /Add user/i })).toBeVisible();

    if (width <= 402) {
      const scrollsInside = await page.evaluate(() => {
        const table = document.querySelector("table")!;
        const region = table.parentElement!;
        return region.scrollWidth > region.clientWidth;
      });
      expect(scrollsInside, "the table itself is the scroll region").toBe(true);
      await page.screenshot({
        path: path.join(EVIDENCE, `admin-users-${width}.png`),
        fullPage: true,
      });
    }
  }
});

test("Persian AI usage shows no English status values", async ({ page }) => {
  await page.addInitScript(() => window.localStorage.setItem("deeptutor-language", "fa-IR"));
  await page.setViewportSize({ width: 1280, height: 900 });
  await signIn(page);
  await page.goto(`${WEB}/admin/ai-usage`, { waitUntil: "networkidle" });
  await expect(page.locator('[data-testid="admin-ai-usage-page"]')).toBeVisible();

  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  await expect(page.locator('[data-testid="tab-overview"]')).not.toHaveText("Overview");
  await expect(page.locator('[data-testid="tab-overview"]')).toHaveText(/[\u0600-\u06FF]/);

  // Scope to the status card: the dashboard's long explanatory footnotes are a
  // separate translation backlog and are not status labels.
  const statusCard = await page.evaluate(() => {
    const title = Array.from(document.querySelectorAll("*")).find(
      (element) =>
        element.children.length === 0 && /توزیع وضعیت/.test(element.textContent || ""),
    );
    if (!title) return "";
    let card: Element = title;
    for (let i = 0; i < 2 && card.parentElement; i += 1) card = card.parentElement;
    return (card as HTMLElement).innerText;
  });
  expect(statusCard, "status distribution card is present in Persian").not.toBe("");

  const untranslated = STATUS_TOKENS.filter((token) =>
    new RegExp(`\\b${token}\\b`, "i").test(statusCard),
  );
  expect(untranslated, "status values are translated").toEqual([]);

  // Model identifiers stay Latin: they are provider contracts, not copy.
  expect(statusCard).toMatch(/[A-Za-z][A-Za-z0-9._-]{5,}/);

  await page.screenshot({ path: path.join(EVIDENCE, "ai-usage-fa.png"), fullPage: true });
});
