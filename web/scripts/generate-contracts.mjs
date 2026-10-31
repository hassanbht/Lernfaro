import { spawnSync } from "node:child_process";
import { mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { format } from "prettier";

const scriptDirectory = path.dirname(fileURLToPath(import.meta.url));
const webRoot = path.resolve(scriptDirectory, "..");
const schemaRoot = path.join(webRoot, "contracts", "schema");
// The destination is overridable so the regression suite can run this script
// against fixture copies without touching the checked-in contracts.
const generatedRoot = process.env.DEEPTUTOR_CONTRACTS_OUTPUT
  ? path.resolve(process.env.DEEPTUTOR_CONTRACTS_OUTPUT)
  : path.join(webRoot, "contracts", "generated");
const generatedLabel = path.relative(webRoot, generatedRoot) || ".";
const check = process.argv.includes("--check");

// A Windows checkout with `core.autocrlf` rewrites these files to CRLF while
// the generator emits LF. Git stores LF, so that difference is not drift. A
// real change to a key, schema field, or route still differs after this step.
const normalizeLineEndings = (text) => text.replace(/\r\n/g, "\n");
const temporaryRoot = mkdtempSync(path.join(tmpdir(), "deeptutor-contracts-"));

const outputs = [
  {
    name: "api.ts",
    command: path.join(webRoot, "node_modules", "openapi-typescript", "bin", "cli.js"),
    args: [
      path.join(schemaRoot, "openapi.json"),
      "--output",
      path.join(temporaryRoot, "api.ts"),
      "--alphabetize",
      "--immutable",
      "--root-types",
    ],
  },
  {
    name: "turn-protocol.ts",
    command: path.join(
      webRoot,
      "node_modules",
      "json-schema-to-typescript",
      "dist",
      "src",
      "cli.js",
    ),
    args: [
      "--input",
      path.join(schemaRoot, "turn-protocol.json"),
      "--output",
      path.join(temporaryRoot, "turn-protocol.ts"),
      "--unknownAny",
      "--unreachableDefinitions",
      "--style.printWidth=100",
    ],
  },
];

let hasDrift = false;

try {
  for (const output of outputs) {
    const result = spawnSync(process.execPath, [output.command, ...output.args], {
      cwd: webRoot,
      encoding: "utf8",
    });
    if (result.status !== 0) {
      process.stderr.write(result.stderr || result.stdout);
      process.exit(result.status ?? 1);
    }

    const target = path.join(generatedRoot, output.name);
    const generated = await format(
      readFileSync(path.join(temporaryRoot, output.name), "utf8"),
      { filepath: target },
    );
    let current = null;
    try {
      current = readFileSync(target, "utf8");
    } catch (error) {
      if (error.code !== "ENOENT") throw error;
    }

    if (
      current !== null &&
      normalizeLineEndings(current) === normalizeLineEndings(generated)
    ) {
      continue;
    }
    hasDrift = true;
    if (check) {
      console.error(
        `Generated contract is stale: ${path.join(generatedLabel, output.name)}`,
      );
      continue;
    }
    mkdirSync(generatedRoot, { recursive: true });
    writeFileSync(target, generated, "utf8");
    console.log(`Updated ${path.join(generatedLabel, output.name)}`);
  }
} finally {
  rmSync(temporaryRoot, { recursive: true, force: true });
}

if (check && hasDrift) process.exit(1);
