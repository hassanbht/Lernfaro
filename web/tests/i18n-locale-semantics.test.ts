import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

// Resolve <web>/locales by walking up from the compiled test location
// (dist/node-tests/tests/*.js) until we find the locales directory.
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
const locales = fs
  .readdirSync(localesRoot, { withFileTypes: true })
  .filter((entry) => entry.isDirectory())
  .map((entry) => entry.name)
  .sort();

const catalog = (locale: string): Record<string, unknown> =>
  JSON.parse(fs.readFileSync(path.join(localesRoot, locale, "app.json"), "utf8"));

// The language picker lists every shipped locale by its own endonym/exonym. Two
// labels that resolve to the same text make a language unselectable in practice:
// the German catalog once carried "Deutsch (Österreich)" under both
// `language.germanAustrian` and `language.persian`, so a German reader saw two
// identical rows and no Persian entry at all. A presence-only assertion cannot
// catch that, so compare the values.
const PERSIAN_LABEL = /فارسی|pers|перс|波斯/i;

for (const locale of locales) {
  test(`${locale}: the Persian language label is distinct from Austrian German`, () => {
    const entries = catalog(locale);
    const persian = entries["language.persian"];
    const austrian = entries["language.germanAustrian"];
    assert.equal(typeof persian, "string", `${locale} has no language.persian string`);
    assert.equal(typeof austrian, "string", `${locale} has no language.germanAustrian string`);
    assert.notEqual(
      persian,
      austrian,
      `${locale}: language.persian duplicates the Austrian German label (${String(austrian)})`,
    );
  });

  test(`${locale}: the Persian language label actually names Persian`, () => {
    const persian = catalog(locale)["language.persian"];
    assert.match(
      String(persian),
      PERSIAN_LABEL,
      `${locale}: language.persian (${String(persian)}) does not name Persian`,
    );
  });
}

test("German catalogs name Persian in German", () => {
  for (const locale of ["de", "de-AT"]) {
    if (!locales.includes(locale)) continue;
    assert.equal(catalog(locale)["language.persian"], "Persisch");
  }
});
