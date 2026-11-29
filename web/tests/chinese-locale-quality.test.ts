import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

function findCatalog(locale: string): Record<string, string> {
  let dir = __dirname;
  for (let i = 0; i < 8; i++) {
    const candidate = path.join(dir, "locales", locale, "app.json");
    if (fs.existsSync(candidate)) {
      return JSON.parse(fs.readFileSync(candidate, "utf8")) as Record<string, string>;
    }
    dir = path.dirname(dir);
  }
  throw new Error(`could not locate locales/${locale}/app.json`);
}

const zh = findCatalog("zh");
const en = findCatalog("en");

/**
 * The AI-usage surfaces were added over three phases and their Chinese entries
 * arrived last. These keys are the release contract for that surface: if one goes
 * missing again the dashboard silently falls back to English for Chinese readers,
 * which is exactly what the parity gate catches but cannot explain.
 */
const AI_USAGE_KEYS = [
  "AI usage",
  "Installation AI usage",
  "Confirmed input tokens",
  "Confirmed output tokens",
  "Confirmed total tokens",
  "Estimated usage",
  "Active reserved capacity",
  "Conservatively held capacity",
  "Released capacity",
  "Unknown-usage requests",
  "Request outcomes",
  "Confirmed usage by model",
  "Confirmed usage by capability",
  "Usage policy",
  "Audit only — not an enforced spending limit",
  "Shadow evaluation",
  "Shadow only — no request was refused",
  "Reconciliation",
  "Unresolved reservations",
  "Release capacity",
  "Release unavailable",
  "Hard quotas are not enabled on this installation.",
];

test("Chinese AI-usage entries exist and are really translated", () => {
  for (const key of AI_USAGE_KEYS) {
    const value = zh[key];
    assert.equal(typeof value, "string", `zh is missing ${JSON.stringify(key)}`);
    assert.ok(value.trim().length > 0, `zh has an empty entry for ${JSON.stringify(key)}`);
    assert.notEqual(
      value,
      en[key],
      `zh copies the English text for ${JSON.stringify(key)} instead of translating it`,
    );
    assert.match(
      value,
      /[\u4e00-\u9fff]/u,
      `zh entry for ${JSON.stringify(key)} contains no Chinese characters`,
    );
  }
});

test("Chinese entries use one consistent terminology for accounting terms", () => {
  // Each concept must read the same way wherever it appears, or a learner sees
  // "预留" on one card and a synonym on the next.
  const expectations: Array<[string, RegExp]> = [
    ["Active reserved capacity", /预留容量/u],
    ["Conservatively held capacity", /保留容量/u],
    ["Released capacity", /已释放容量/u],
    ["Reconciliation", /对账/u],
    ["Confirmed total tokens", /已确认/u],
  ];
  for (const [key, pattern] of expectations) {
    assert.match(zh[key], pattern, `zh ${JSON.stringify(key)} should use its settled term`);
  }
});

test("Chinese translations keep every interpolation placeholder", () => {
  const placeholders = (value: string) =>
    [...value.matchAll(/\{\{\s*([^{}]+?)\s*\}\}/g)].map((m) => m[1].trim()).sort();
  const shared = Object.keys(en).filter((key) => key in zh && en[key].includes("{{"));
  assert.ok(shared.length > 0, "no placeholder keys share an English source");
  for (const key of shared) {
    assert.deepEqual(
      placeholders(zh[key]),
      placeholders(en[key]),
      `zh placeholders differ for ${JSON.stringify(key)}`,
    );
  }
});

test("the Chinese catalogue has no stub or non-string entries", () => {
  for (const [key, value] of Object.entries(zh)) {
    assert.equal(typeof value, "string", `zh ${JSON.stringify(key)} is not a string`);
    assert.ok(value.trim().length > 0, `zh ${JSON.stringify(key)} is empty`);
  }
});
