import fs from "node:fs";
import path from "node:path";

function listJsonFiles(dir) {
  const out = [];
  for (const ent of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, ent.name);
    if (ent.isDirectory()) out.push(...listJsonFiles(full));
    else if (ent.isFile() && ent.name.endsWith(".json")) out.push(full);
  }
  return out;
}

function loadJson(p) {
  return JSON.parse(fs.readFileSync(p, "utf8"));
}

function flattenKeys(obj, prefix = "") {
  const keys = [];
  if (!obj || typeof obj !== "object") return keys;
  for (const [k, v] of Object.entries(obj)) {
    const next = prefix ? `${prefix}.${k}` : k;
    if (v && typeof v === "object" && !Array.isArray(v)) keys.push(...flattenKeys(v, next));
    else keys.push(next);
  }
  return keys;
}

function toRel(p, root) {
  return path.relative(root, p).replaceAll("\\", "/");
}

const webRoot = path.resolve(process.cwd());
const localesRoot = path.join(webRoot, "locales");
const enRoot = path.join(localesRoot, "en");
const zhRoot = path.join(localesRoot, "zh");

if (!fs.existsSync(enRoot) || !fs.existsSync(zhRoot)) {
  console.error(`[i18n:parity] Missing locales roots: ${enRoot} or ${zhRoot}`);
  process.exit(2);
}

const enFiles = listJsonFiles(enRoot).map((p) => toRel(p, enRoot)).sort();
const zhFiles = listJsonFiles(zhRoot).map((p) => toRel(p, zhRoot)).sort();

const missingInZh = enFiles.filter((f) => !zhFiles.includes(f));
const extraInZh = zhFiles.filter((f) => !enFiles.includes(f));

let ok = true;
if (missingInZh.length) {
  ok = false;
  console.error("[i18n:parity] Missing zh files:");
  for (const f of missingInZh) console.error(`- ${f}`);
}
if (extraInZh.length) {
  ok = false;
  console.error("[i18n:parity] Extra zh files:");
  for (const f of extraInZh) console.error(`- ${f}`);
}

for (const rel of enFiles) {
  if (!zhFiles.includes(rel)) continue;
  const enPath = path.join(enRoot, rel);
  const zhPath = path.join(zhRoot, rel);
  const enJson = loadJson(enPath);
  const zhJson = loadJson(zhPath);
  const enKeys = new Set(flattenKeys(enJson));
  const zhKeys = new Set(flattenKeys(zhJson));

  const missingKeys = [...enKeys].filter((k) => !zhKeys.has(k)).sort();
  const extraKeys = [...zhKeys].filter((k) => !enKeys.has(k)).sort();

  if (missingKeys.length || extraKeys.length) {
    ok = false;
    console.error(`[i18n:parity] Key mismatch in ${rel}`);
    if (missingKeys.length) {
      console.error("  Missing zh keys:");
      for (const k of missingKeys) console.error(`  - ${k}`);
    }
    if (extraKeys.length) {
      console.error("  Extra zh keys:");
      for (const k of extraKeys) console.error(`  - ${k}`);
    }
  }
}

// ── Every shipped locale directory, not just zh ──────────────────────────────
//
// `zh` above is the file-level contract (en and zh ship the same files). This
// second pass is the *key-level* contract for every locale in `locales/`: a
// locale may add keys (plural categories do exactly that) but may never be
// missing one English key, or readers of that locale fall back to raw key text.
//
// It also records how much of each locale is actually translated. A locale whose
// values still equal the English key is not translated, and coverage floors make
// that visible in CI instead of letting a seeded copy pass as a translation.
//
// Policy for partially translated locales (currently `fa-IR`): any key without a
// locale entry is served in English by i18next's `fallbackLng: "en"`. A locale
// must therefore never *miss* a key (checked here); it may only leave a value
// untranslated, which is reported and floor-guarded below.
const MIN_TRANSLATED_COVERAGE = new Map([
  // fa-IR covers chat, immersive reading, learning and courses/courses-quiz at
  // ~100% of the keys those surfaces reference, plus navigation, auth and the
  // settings shell. 26% of the whole catalog, because settings details,
  // knowledge-base management and the technical/admin surfaces are still
  // English. The floor is a regression guard, not a completeness claim; raise it
  // as coverage grows and see docs-for-user/PRODUCT_IDENTITY_AND_LOCALIZATION.md.
  ["fa-IR", 0.26],
  // de-AT carries the German wording; the gap is keys whose German equals the
  // English term, exactly as in `de`.
  ["de-AT", 0.95],
]);

// New locales must satisfy the whole contract below. Pre-existing locale data
// gaps are reported so they stay visible, but they do not fail the build here:
// `fr` has always been knowingly partial (i18n_audit floors it at 0.65) and `zh`
// carries a legacy non-string entry and one plural placeholder mismatch. Fixing
// those is a data-cleanup task of its own, not a condition of this check.
const STRICT_LOCALES = new Set(["fa-IR", "de-AT"]);

const enApp = loadJson(path.join(enRoot, "app.json"));
const enAppKeys = new Set(Object.keys(enApp));
const placeholderPattern = /\{\{\s*([^{}]+?)\s*\}\}/g;
const placeholders = (value) =>
  typeof value === "string"
    ? [...value.matchAll(placeholderPattern)].map((m) => m[1].trim()).sort().join("|")
    : "";

const locales = fs
  .readdirSync(localesRoot, { withFileTypes: true })
  .filter((entry) => entry.isDirectory())
  .map((entry) => entry.name)
  .sort();

for (const locale of locales) {
  const appPath = path.join(localesRoot, locale, "app.json");
  if (!fs.existsSync(appPath)) {
    ok = false;
    console.error(`[i18n:parity] ${locale}: missing app.json`);
    continue;
  }
  const catalog = loadJson(appPath);
  const keys = Object.keys(catalog);
  const present = new Set(keys);

  const strict = STRICT_LOCALES.has(locale);
  const report = strict ? console.error.bind(console) : console.warn.bind(console);

  const missing = [...enAppKeys].filter((key) => !present.has(key));
  if (missing.length) {
    if (strict) ok = false;
    report(`[i18n:parity] ${locale}: ${missing.length} English keys have no entry`);
    for (const key of missing.slice(0, 10)) report(`  - ${JSON.stringify(key)}`);
  }

  const empty = keys.filter((key) => typeof catalog[key] !== "string" || catalog[key] === "");
  if (empty.length) {
    if (strict) ok = false;
    report(
      `[i18n:parity] ${locale}: ${empty.length} entries are not a non-empty string: ` +
        empty.slice(0, 3).map((key) => JSON.stringify(key)).join(", "),
    );
  }

  // A translation may not drop or invent an interpolation placeholder.
  const placeholderBreaks = keys.filter(
    (key) => enAppKeys.has(key) && placeholders(enApp[key]) !== placeholders(catalog[key]),
  );
  if (placeholderBreaks.length) {
    if (strict) ok = false;
    report(`[i18n:parity] ${locale}: ${placeholderBreaks.length} placeholder mismatches`);
    for (const key of placeholderBreaks.slice(0, 10)) report(`  - ${JSON.stringify(key)}`);
  }

  const translated = [...enAppKeys].filter(
    (key) => present.has(key) && catalog[key] !== enApp[key],
  ).length;
  const coverage = enAppKeys.size ? translated / enAppKeys.size : 1;
  const percent = `${(coverage * 100).toFixed(1)}%`;
  const floor = MIN_TRANSLATED_COVERAGE.get(locale);
  const floorLabel = floor === undefined ? "no floor" : `floor ${(floor * 100).toFixed(1)}%`;
  console.log(
    `[i18n:parity] ${locale}: ${translated}/${enAppKeys.size} values translated (${percent}), ${floorLabel}`,
  );
  if (floor !== undefined && coverage < floor) {
    ok = false;
    console.error(`[i18n:parity] ${locale}: translation coverage below ${(floor * 100).toFixed(1)}%`);
  }
}

if (!ok) process.exit(1);
console.log("[i18n:parity] OK");
