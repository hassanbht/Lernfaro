import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

import { resolveResponseLanguage } from "../context/app-shell-storage";
import { APP_LANGUAGES, isAppLanguage, normalizeLanguage } from "../i18n/languages";

test("the locale registry accepts every supported language", () => {
  // fa-IR and de-AT are additive: the previously shipped locales stay selectable
  // because removing one would silently reset those readers' stored preference.
  assert.deepEqual(APP_LANGUAGES.map(({ code }) => code), [
    "en",
    "fa-IR",
    "de-AT",
    "zh",
    "fr",
    "de",
    "uk",
    "pl",
  ]);
  for (const { code } of APP_LANGUAGES) assert.equal(isAppLanguage(code), true);
  assert.equal(isAppLanguage("xx"), false);
  assert.equal(normalizeLanguage("uk-UA"), "uk");
  assert.equal(normalizeLanguage("fr-FR"), "fr");
  // Austrian German is its own locale now, so it must not collapse into `de`.
  assert.equal(normalizeLanguage("de-AT"), "de-AT");
  assert.equal(normalizeLanguage("de_AT"), "de-AT");
  assert.equal(normalizeLanguage("de-CH"), "de");
  assert.equal(normalizeLanguage("pl-PL"), "pl");
  assert.equal(normalizeLanguage("Polish"), "pl");
  assert.equal(normalizeLanguage("Polski"), "pl");
  assert.equal(normalizeLanguage("fa"), "fa-IR");
  assert.equal(normalizeLanguage("fa_IR"), "fa-IR");
  assert.equal(normalizeLanguage("Farsi"), "fa-IR");
  // Unknown or malformed input is total and deterministic, never a crash.
  assert.equal(normalizeLanguage("klingon"), "en");
  assert.equal(normalizeLanguage(null), "en");
  assert.equal(normalizeLanguage(42), "en");
});

test("response language remains independent from the interface language", () => {
  assert.equal(resolveResponseLanguage("zh", "en"), "zh");
  assert.equal(resolveResponseLanguage("en", "zh"), "en");
  assert.equal(resolveResponseLanguage("fr", "en"), "fr");
  assert.equal(resolveResponseLanguage("en", "fr"), "en");
  assert.equal(resolveResponseLanguage("uk", "en"), "uk");
  assert.equal(resolveResponseLanguage("en", "uk"), "en");
});

test("response language accepts and normalizes the extended registry", () => {
  assert.equal(resolveResponseLanguage("ja", "en"), "ja");
  assert.equal(resolveResponseLanguage("zh-tw", "en"), "zh-tw");
  assert.equal(resolveResponseLanguage("Japanese", "en"), "ja");
  assert.equal(resolveResponseLanguage("zh-cn", "en"), "zh");
  assert.equal(resolveResponseLanguage("pt-BR", "en"), "pt");
  assert.equal(resolveResponseLanguage("ms-MY", "en"), "ms");
  assert.equal(resolveResponseLanguage("Malay", "en"), "ms");
  assert.equal(resolveResponseLanguage("klingon", "zh"), "zh");
});

test("legacy settings inherit the interface language when response language is missing", () => {
  assert.equal(resolveResponseLanguage(null, "zh"), "zh");
  assert.equal(resolveResponseLanguage(undefined, "en"), "en");
  assert.equal(resolveResponseLanguage(null, "fr"), "fr");
  assert.equal(resolveResponseLanguage(null, "uk"), "uk");
});
