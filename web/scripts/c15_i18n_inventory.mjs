// C15 acceptance aid: a source-backed localization inventory.
//
// Reads the shipped bundles and reports, per locale, exactly what is missing,
// extra, untranslated (value equals the English key text) or not a string. The
// parity checker answers "does the gate fail"; this answers "what is actually
// absent", which is what the release-acceptance record needs.
import fs from "node:fs";
import path from "node:path";

const webRoot = process.cwd();
const localesRoot = path.join(webRoot, "locales");
const enRoot = path.join(localesRoot, "en");

function files(dir, base = dir) {
  const out = [];
  for (const ent of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, ent.name);
    if (ent.isDirectory()) out.push(...files(full, base));
    else if (ent.name.endsWith(".json")) out.push(path.relative(base, full).replaceAll("\\", "/"));
  }
  return out;
}

function flatten(obj, prefix = "") {
  const out = {};
  for (const [k, v] of Object.entries(obj)) {
    const next = prefix ? `${prefix}.${k}` : k;
    if (v && typeof v === "object" && !Array.isArray(v)) Object.assign(out, flatten(v, next));
    else out[next] = v;
  }
  return out;
}

const enFiles = files(enRoot).sort();
const report = {};

for (const locale of fs.readdirSync(localesRoot).sort()) {
  const root = path.join(localesRoot, locale);
  if (!fs.statSync(root).isDirectory() || locale === "en") continue;
  const have = files(root).sort();
  const missingFiles = enFiles.filter((f) => !have.includes(f));
  const missingKeys = [];
  const extraKeys = [];
  const untranslated = [];
  const notString = [];
  for (const rel of enFiles) {
    if (!have.includes(rel)) continue;
    const en = flatten(JSON.parse(fs.readFileSync(path.join(enRoot, rel), "utf8")));
    const loc = flatten(JSON.parse(fs.readFileSync(path.join(root, rel), "utf8")));
    for (const [key, value] of Object.entries(en)) {
      if (!(key in loc)) missingKeys.push(`${rel}:${key}`);
      else if (typeof loc[key] !== "string") notString.push(`${rel}:${key}`);
      else if (loc[key] === value && /\s/.test(value)) untranslated.push(`${rel}:${key}`);
    }
    for (const key of Object.keys(loc)) if (!(key in en)) extraKeys.push(`${rel}:${key}`);
  }
  report[locale] = {
    missingFiles,
    missingKeys,
    extraKeys,
    notString,
    untranslatedCount: untranslated.length,
    untranslatedSample: untranslated.slice(0, 5),
    totalEnKeys: enFiles
      .filter((f) => have.includes(f))
      .reduce(
        (n, rel) => n + Object.keys(flatten(JSON.parse(fs.readFileSync(path.join(enRoot, rel), "utf8")))).length,
        0,
      ),
  };
}

const outPath = process.env.C15_INVENTORY_OUT;
if (outPath) {
  fs.writeFileSync(outPath, JSON.stringify(report, null, 2));
} else {
  console.log(JSON.stringify(report, null, 2));
}
for (const [locale, r] of Object.entries(report)) {
  console.log(
    `${locale}: missing=${r.missingKeys.length} extra=${r.extraKeys.length} notString=${r.notString.length} untranslated=${r.untranslatedCount}/${r.totalEnKeys}`,
  );
}
