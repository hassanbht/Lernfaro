/**
 * Phase 4.43.6 — Chat Practice localization, RTL, responsive and keyboard
 * acceptance.
 *
 * Each locale opens a *different* seeded published course, so every locale
 * starts from a practice objective nobody has graded yet. Every label is read
 * from the locale file the application actually ships and asserted against the
 * rendered card; a locale that silently fell back to English fails.
 */
import { expect, test, type Browser, type Page } from "@playwright/test";

import {
  localeStrings,
  login,
  openCourseChat,
  screenshot,
  seedFixture,
  type Fixture,
  type Locale,
} from "./chat-practice-harness";

test.describe.configure({ mode: "serial" });
test.setTimeout(180_000);

const LOCALES: Locale[] = ["en", "de-AT", "fa-IR", "zh"];
const RTL: Locale[] = ["fa-IR"];

let F: Fixture;

test.beforeAll(() => {
  test.skip(!process.env.E2E_LIVE_API, "E2E_LIVE_API unset: the live suite is opt-in");
  F = seedFixture();
});

async function newContextFor(
  browser: Browser,
  locale: Locale,
  viewport: { width: number; height: number },
) {
  const context = await browser.newContext({ viewport });
  await context.addInitScript((language: string) => {
    try {
      window.localStorage.setItem("deeptutor-language", language);
    } catch {
      /* storage unavailable: the default locale still renders */
    }
  }, locale);
  return context;
}

function overflow(page: Page): Promise<number> {
  return page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
}

/** No option row overlaps the next, and none leaves the viewport. */
async function assertOptionsFit(page: Page, width: number): Promise<void> {
  const boxes = await page.getByTestId("chat-practice-option").evaluateAll((nodes) =>
    nodes.map((node) => {
      const rect = node.getBoundingClientRect();
      return { top: rect.top, bottom: rect.bottom, left: rect.left, right: rect.right };
    }),
  );
  expect(boxes.length).toBeGreaterThanOrEqual(2);
  for (let index = 1; index < boxes.length; index += 1) {
    expect(
      boxes[index].top,
      `option ${index} does not overlap the previous one`,
    ).toBeGreaterThanOrEqual(boxes[index - 1].bottom - 1);
  }
  for (const box of boxes) {
    expect(box.left, `option stays inside the ${width}px viewport`).toBeGreaterThanOrEqual(-1);
    expect(box.right).toBeLessThanOrEqual(width + 1);
  }
}

// The keyboard journey runs first so this locale's course is still ungraded and
// the Start/Submit controls exist to be driven from the keyboard alone.
test("keyboard: start, select and submit without a pointer", async ({ browser }) => {
  const context = await newContextFor(browser, "en", { width: 1440, height: 900 });
  const page = await context.newPage();
  const strings = localeStrings("en");
  await login(page, F.learner.username, F.learner.password);
  await openCourseChat(page, F.locales.en);

  const card = page.locator('[data-testid="chat-practice-card"]');
  await expect(card).toHaveCount(1, { timeout: 30_000 });
  await expect(card).toHaveAttribute("aria-label", strings["Course practice"]);

  const start = page.getByTestId("chat-practice-start");
  await expect(start).toHaveText(strings["Start practice"]);
  await start.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("chat-practice-prompt")).toBeVisible({ timeout: 20_000 });

  // The option group exposes a real legend and native radios.
  await expect(card.locator("legend")).toHaveText(strings["Choose one option"]);

  const radio = page
    .getByTestId("chat-practice-option")
    .filter({ hasText: F.locales.en.correct_body })
    .locator('input[type="radio"]');
  await radio.focus();
  await page.keyboard.press("Space");
  await expect(radio).toBeChecked();

  await page.keyboard.press("Tab");
  const submit = page.getByTestId("chat-practice-submit");
  expect(
    await submit.evaluate((element) => element === document.activeElement),
    "Tab from the radio group reaches the Submit control",
  ).toBe(true);
  await expect(submit).toHaveText(strings["Submit answer"]);
  await page.keyboard.press("Enter");

  // The result is a polite live region, announced when it replaces the submit
  // control after an explicit submission.
  const result = page.getByTestId("chat-practice-result");
  await expect(result).toBeVisible({ timeout: 20_000 });
  await expect(result).toHaveAttribute("role", "status");
  await expect(result).toHaveAttribute("aria-live", "polite");
  await expect(result).toContainText(strings["Correct"]);
  await expect(page.getByTestId("chat-practice-submit")).toHaveCount(0);

  await screenshot(page, "chat-practice-keyboard-1440.png");
  await context.close();
});

for (const locale of LOCALES) {
  test(`${locale}: card labels, direction, desktop and 390px layout`, async ({ browser }) => {
    const strings = localeStrings(locale);
    const labels = [
      "Course practice",
      "Start practice",
      "Submit answer",
      "Choose one option",
      "Loading practice…",
      "Submitting…",
      "Starting…",
      "Correct",
      "Not correct yet",
      "Mastery",
      "Attempts",
      "This concept has no published practice item yet.",
    ];
    // Reused keys are not translations: every label must exist, and outside
    // English it must differ from the English source string.
    for (const label of labels) {
      expect(strings[label], `${locale} ships "${label}"`).toBeTruthy();
      if (locale !== "en") {
        expect(strings[label], `${locale} translates "${label}"`).not.toBe(label);
      }
    }

    const context = await newContextFor(browser, locale, { width: 1440, height: 900 });
    const page = await context.newPage();
    const pageErrors: string[] = [];
    page.on("pageerror", (error) => pageErrors.push(String(error)));

    await login(page, F.learner.username, F.learner.password);
    const opened = await openCourseChat(page, F.locales[locale]);
    expect(opened.attachStatus).toBe(200);

    const expectedDir = RTL.includes(locale) ? "rtl" : "ltr";
    expect(await page.evaluate(() => document.documentElement.getAttribute("dir"))).toBe(
      expectedDir,
    );

    const card = page.locator('[data-testid="chat-practice-card"]');
    await expect(card).toHaveCount(1, { timeout: 30_000 });
    await expect(card).toHaveAttribute("aria-label", strings["Course practice"]);
    expect(
      await card.evaluate((element) => getComputedStyle(element).direction),
      "the card inherits the document direction",
    ).toBe(expectedDir);

    // Fresh course: Start and Submit labels are rendered before they are used.
    const start = page.getByTestId("chat-practice-start");
    const result = page.getByTestId("chat-practice-result");
    // Same rule as the harness: the card renders before its payload resolves,
    // so wait for Start-or-result rather than sampling a count.
    await expect(start.or(result)).toBeVisible({ timeout: 30_000 });
    if ((await start.count()) > 0) {
      await expect(start).toHaveText(strings["Start practice"]);
      await start.click();
      await expect(page.getByTestId("chat-practice-prompt")).toBeVisible({ timeout: 20_000 });
      await expect(card.locator("legend")).toHaveText(strings["Choose one option"]);
      await expect(page.getByTestId("chat-practice-submit")).toHaveText(strings["Submit answer"]);
      await page
        .getByTestId("chat-practice-option")
        .filter({ hasText: F.locales[locale].correct_body })
        .locator('input[type="radio"]')
        .check();
      await page.getByTestId("chat-practice-submit").click();
    }

    await expect(result).toBeVisible({ timeout: 20_000 });
    await expect(result).toContainText(strings["Correct"]);
    await expect(result).toContainText(strings["Mastery"]);
    await expect(result).toContainText(strings["Attempts"]);
    await expect(page.getByTestId("chat-practice-submit")).toHaveCount(0);

    // Desktop: no horizontal overflow, readable question text, no overlaps.
    expect(
      await overflow(page),
      `${locale} has no horizontal overflow at 1440`,
    ).toBeLessThanOrEqual(1);
    await assertOptionsFit(page, 1440);
    const questionFont = await page
      .getByTestId("chat-practice-prompt")
      .evaluate((element) => Number.parseFloat(getComputedStyle(element).fontSize));
    expect(questionFont, `${locale} question text is readable`).toBeGreaterThanOrEqual(12);
    await screenshot(page, `chat-practice-${locale}-1440.png`);

    if (locale === "fa-IR") {
      // RTL: the radio sits at the start (right) of its option row, and the
      // question paragraph itself is right-to-left.
      const option = page.getByTestId("chat-practice-option").first();
      const radioBox = await option.locator('input[type="radio"]').boundingBox();
      const textBox = await option.locator("span").boundingBox();
      expect(radioBox && textBox).toBeTruthy();
      expect(radioBox!.x, "the radio control is on the right in RTL").toBeGreaterThan(textBox!.x);
      expect(
        await page
          .getByTestId("chat-practice-prompt")
          .evaluate((element) => getComputedStyle(element).direction),
      ).toBe("rtl");
    }

    // Mobile (~390px): no clipped or overlapping content.
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(card).toBeVisible();
    expect(await overflow(page), `${locale} has no horizontal overflow at 390`).toBeLessThanOrEqual(
      1,
    );
    await assertOptionsFit(page, 390);
    const cardBox = await card.boundingBox();
    expect(cardBox && cardBox.width <= 390, `${locale} card fits the viewport`).toBeTruthy();
    await screenshot(page, `chat-practice-${locale}-390.png`);

    expect(pageErrors, `${locale} renders without uncaught errors`).toEqual([]);
    await context.close();
  });
}
