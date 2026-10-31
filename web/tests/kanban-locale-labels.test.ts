import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

/**
 * The Kanban board must not show English column labels to a Persian reader.
 *
 * Key parity cannot catch this: the Persian catalog had every `kanban.*` key,
 * with the English value copied into it. The board therefore rendered "To do",
 * "In progress" and "Done" inside an otherwise Persian, right-to-left page
 * while every localization check reported full coverage. These tests compare the
 * *values* — a language-specific translation must differ from English and must
 * actually be written in that language's script.
 *
 * Technical identifiers are out of scope on purpose: the board's status values
 * (`todo`, `doing`, `done`) are persisted by the API and never translated; only
 * the display label behind each one is.
 */

function findLocalesRoot(): string {
  let dir = __dirname;
  for (let i = 0; i < 8; i++) {
    const candidate = path.join(dir, "locales");
    if (fs.existsSync(path.join(candidate, "en"))) return candidate;
    dir = path.dirname(dir);
  }
  throw new Error("could not locate locales/ directory from " + __dirname);
}

const localesRoot = findLocalesRoot();

function catalog(locale: string): Record<string, string> {
  const file = path.join(localesRoot, locale, "app.json");
  return JSON.parse(fs.readFileSync(file, "utf8")) as Record<string, string>;
}

const LOCALES = ["fa-IR", "de", "de-AT", "fr", "pl", "uk", "zh"] as const;

/** Everything the board renders as a label, hint, empty state or error. */
const KANBAN_KEYS = [
  "kanban.todo",
  "kanban.todoHint",
  "kanban.doing",
  "kanban.doingHint",
  "kanban.done",
  "kanban.doneHint",
  "kanban.empty",
  "kanban.archive",
  "kanban.loadError",
  "kanban.saveError",
  "kanban.showArchived",
  "kanban.showActive",
  "kanban.restore",
  "kanban.emptyArchive",
] as const;

const en = catalog("en");

test("every locale defines every Kanban key", () => {
  for (const locale of LOCALES) {
    const bundle = catalog(locale);
    const missing = KANBAN_KEYS.filter((key) => !(key in bundle));
    assert.deepEqual(missing, [], `${locale} is missing ${missing.join(", ")}`);
  }
});

test("no locale ships the English Kanban copy as its own", () => {
  for (const locale of LOCALES) {
    const bundle = catalog(locale);
    const untranslated = KANBAN_KEYS.filter(
      (key) => bundle[key].trim() === en[key].trim(),
    );
    assert.deepEqual(
      untranslated,
      [],
      `${locale} still renders English for ${untranslated.join(", ")}`,
    );
  }
});

test("Persian Kanban copy is written in Persian", () => {
  const fa = catalog("fa-IR");
  const persian = /[\u0600-\u06FF]/;
  const notPersian = KANBAN_KEYS.filter((key) => !persian.test(fa[key]));
  assert.deepEqual(notPersian, [], `not Persian: ${notPersian.join(", ")}`);
  // The three column headings in particular: no Latin letters in them at all.
  for (const key of ["kanban.todo", "kanban.doing", "kanban.done"] as const) {
    assert.doesNotMatch(fa[key], /[A-Za-z]/, `${key} contains Latin letters: ${fa[key]}`);
  }
});

test("the Kanban labels are distinct per language, not copies of each other", () => {
  const fa = catalog("fa-IR");
  const de = catalog("de");
  assert.notEqual(fa["kanban.doing"], de["kanban.doing"]);
  assert.notEqual(fa["kanban.doing"], en["kanban.doing"]);
  assert.notEqual(catalog("de-AT")["kanban.done"], en["kanban.done"]);
});

test("placeholders survive translation", () => {
  // No Kanban label takes a value today; assert that a translation never
  // invents one either, because an unused {{name}} would render literally.
  for (const locale of ["en", ...LOCALES] as const) {
    const bundle = catalog(locale);
    for (const key of KANBAN_KEYS) {
      assert.equal(
        /\{\{/.test(bundle[key]),
        false,
        `${locale} ${key} contains a placeholder: ${bundle[key]}`,
      );
    }
  }
});
