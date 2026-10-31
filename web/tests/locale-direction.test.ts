import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

import {
  APP_LANGUAGES,
  DEFAULT_LANGUAGE,
  isRtlLanguage,
  languageDirection,
  normalizeLanguage,
} from "../i18n/languages";
import { formatDate, getLocale } from "../lib/datetime";

// The node-test runner executes with the web package root as cwd (and compiles
// this file to CommonJS, where `import.meta` is unavailable).
const webRoot = path.resolve(process.cwd());
const catalog = (locale: string) =>
  JSON.parse(fs.readFileSync(path.join(webRoot, `locales/${locale}/app.json`), "utf8")) as Record<
    string,
    unknown
  >;

test("direction follows the language subtag, not the UI setting", () => {
  assert.equal(languageDirection("fa-IR"), "rtl");
  assert.equal(languageDirection("fa"), "rtl");
  assert.equal(languageDirection("fa_IR"), "rtl");
  assert.equal(languageDirection("de-AT"), "ltr");
  assert.equal(languageDirection("de"), "ltr");
  assert.equal(languageDirection("en"), "ltr");
  assert.equal(languageDirection("zh"), "ltr");
  // Deterministic for junk: an unknown locale resolves to the LTR default.
  assert.equal(languageDirection("klingon"), "ltr");
  assert.equal(isRtlLanguage("en"), false);
  assert.equal(isRtlLanguage("fa-IR"), true);
});

test("every registered locale round-trips through normalization", () => {
  for (const { code } of APP_LANGUAGES) {
    assert.equal(normalizeLanguage(code), code);
    assert.equal(languageDirection(code), code === "fa-IR" ? "rtl" : "ltr");
  }
  assert.equal(DEFAULT_LANGUAGE, "en");
});

test("the language selector labels exist in every shipped catalog", () => {
  // The selector renders these through APP_LANGUAGES.labelKey, so a missing key
  // would surface as a raw key name in the dropdown.
  for (const { code, labelKey } of APP_LANGUAGES) {
    for (const locale of ["en", "fa-IR", "de-AT"]) {
      assert.equal(
        typeof catalog(locale)[labelKey],
        "string",
        `${locale} is missing ${labelKey}`,
      );
    }
    assert.equal(typeof code, "string");
  }
});

test("Persian covers the critical journeys in Persian script", () => {
  const fa = catalog("fa-IR");
  // One representative string per journey that was translated.
  const required = [
    "Sign in",
    "Sign in to your account",
    "Email or username",
    "Password",
    "Sign out",
    "Settings",
    "Interface language",
    "Model output language",
    "Knowledge bases",
    "Drop files to add them",
    "Continue learning",
    "Loading resources…",
    "Retry",
  ];
  for (const key of required) {
    const value = fa[key];
    assert.equal(typeof value, "string", `fa-IR is missing ${key}`);
    assert.match(
      value as string,
      /[\u0600-\u06FF]/,
      `fa-IR value for ${key} is not Persian: ${JSON.stringify(value)}`,
    );
  }
});

test("Persian keeps interpolation placeholders and never renders a raw key", () => {
  const en = catalog("en");
  const fa = catalog("fa-IR");
  const pattern = /\{\{\s*[^{}]+\s*\}\}/g;
  for (const key of ["{{count}} resources selected", "{{used}} / {{limit}} characters"]) {
    const expected = String(en[key]).match(pattern) ?? [];
    const actual = String(fa[key]).match(pattern) ?? [];
    assert.deepEqual(actual.sort(), expected.sort(), `placeholders differ for ${key}`);
  }
  // Keys without a Persian value fall back to English rather than to the key
  // path, so no locale may be missing an English key.
  for (const key of Object.keys(en)) {
    assert.ok(key in fa, `fa-IR has no entry for ${JSON.stringify(key)}`);
  }
});

test("the localized workspaces use logical, direction-aware utilities", () => {
  // These are the surfaces this phase localized. A physical `text-left` or
  // `border-l` in one of them does not flip with the document direction, so the
  // Persian reader gets labels pinned to the wrong edge. Converted to the
  // logical equivalents (identical rendering in LTR), and guarded here so a new
  // physical utility cannot quietly undo it.
  const surfaces = [
    "components/chat",
    "features/chat",
    "components/reading",
    "components/learning",
    // components/courses was removed with the Courses feature upstream (v1.7.0).
    "components/quiz",
  ];
  const physical = /(?:^|[\s"'`])(?:text-(?:left|right)|border-[lr])(?=[\s"'`]|$)/;
  const walk = (dir: string): string[] =>
    fs.readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) return walk(full);
      return /\.tsx?$/.test(entry.name) ? [full] : [];
    });

  const offenders: string[] = [];
  for (const surface of surfaces) {
    for (const file of walk(path.join(webRoot, surface))) {
      const source = fs.readFileSync(file, "utf8");
      if (physical.test(source)) offenders.push(path.relative(webRoot, file));
    }
  }
  assert.deepEqual(offenders, [], "physical direction utilities remain in localized surfaces");
});

test("the localized surfaces render Persian, not the English fallback", () => {
  // One string per journey this phase translated. Each is a key the component
  // actually references, so a missing translation shows up as English in the UI.
  const fa = catalog("fa-IR");
  const en = catalog("en");
  const journeys: Record<string, string[]> = {
    chat: ["How can I help you today?", "Stop generating", "Attachments", "Sources"],
    reading: ["Start reading", "Reading companion", "Annotations", "Transcript"],
    learning: ["Today's review", "Practice", "Outline", "Flash Cards"],
    courses: ["My courses", "Syllabus", "Check Answer", "Difficulty"],
  };
  for (const [journey, keys] of Object.entries(journeys)) {
    for (const key of keys) {
      const value = fa[key];
      assert.equal(typeof value, "string", `${journey}: fa-IR has no value for ${key}`);
      assert.match(String(value), /[\u0600-\u06FF]/, `${journey}: ${key} is not Persian`);
      assert.notEqual(value, en[key], `${journey}: ${key} is still the English copy`);
    }
  }
});

test("region-qualified locales format dates with their own conventions", () => {
  // A region-qualified locale that falls back to `en-US` here would render a
  // Persian reader's dates in English, next to Persian labels.
  assert.equal(getLocale("fa-IR"), "fa-IR");
  assert.equal(getLocale("de-AT"), "de-AT");
  // The pre-existing single-language mappings must not regress.
  assert.equal(getLocale("de"), "de-DE");
  assert.equal(getLocale("en"), "en-US");

  const january = new Date(Date.UTC(2026, 0, 15, 12));
  const month = { month: "long" } as const;
  // Austrian German says „Jänner"; Germany says „Januar“. This is the one place
  // where de-AT genuinely differs from de in this product (month names come
  // from Intl, not from the catalog).
  assert.equal(formatDate(january, "de-AT", month), "Jänner");
  assert.equal(formatDate(january, "de", month), "Januar");
  // Persian uses the Solar Hijri calendar and Persian-Indic digits.
  const persian = formatDate(january, "fa-IR", { year: "numeric", month: "numeric", day: "numeric" });
  assert.match(persian, /[\u06F0-\u06F9]/, `expected Persian digits, got ${persian}`);
  // 2026-01-15 Gregorian is 25 Dey 1404 in the Solar Hijri calendar
  // (۱۴۰۴/۱۰/۲۵), written with Persian-Indic digits.
  assert.match(persian, /^\u200f?\u06F1\u06F4\u06F0\u06F4\//, `expected ۱۴۰۴, got ${persian}`);
});

test("customer-facing branding comes from the central identity", () => {
  const identity = fs.readFileSync(path.join(webRoot, "lib/productIdentity.ts"), "utf8");
  assert.match(identity, /displayName:\s*"SmartBookTutor"/);
  // Attribution is required and must keep naming the upstream project.
  assert.match(identity, /upstreamAttribution:\s*"Based on DeepTutor \(HKUDS\)\."/);
  assert.match(identity, /licenseName:\s*"Apache-2\.0"/);

  // The login/register wordmark and the tab title read the identity, not a
  // hardcoded string, so the final brand decision is a one-file change.
  const layout = fs.readFileSync(path.join(webRoot, "app/layout.tsx"), "utf8");
  assert.match(layout, /PRODUCT_IDENTITY\.applicationTitle/);
  for (const page of ["app/(auth)/login/page.tsx", "app/(auth)/register/page.tsx"]) {
    const source = fs.readFileSync(path.join(webRoot, page), "utf8");
    assert.match(source, /PRODUCT_IDENTITY\.displayName/);
    assert.doesNotMatch(source, />\s*DeepTutor\s*</);
  }
});
