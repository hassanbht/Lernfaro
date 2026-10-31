import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";

const script = path.resolve(process.cwd(), "scripts", "generate-contracts.mjs");
const generatedRoot = path.resolve(process.cwd(), "contracts", "generated");

function checkAgainst(outputRoot: string) {
  return spawnSync(process.execPath, [script, "--check"], {
    cwd: process.cwd(),
    encoding: "utf8",
    env: { ...process.env, DEEPTUTOR_CONTRACTS_OUTPUT: outputRoot },
  });
}

function fixture(eol: "\n" | "\r\n") {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "contract-fixture-"));
  for (const name of fs.readdirSync(generatedRoot)) {
    const source = fs.readFileSync(path.join(generatedRoot, name), "utf8");
    fs.writeFileSync(
      path.join(root, name),
      source.replace(/\r\n/g, "\n").replace(/\n/g, eol),
      "utf8",
    );
  }
  return root;
}

test("contract check ignores line-ending conversion but still reports real drift", () => {
  // The generator emits LF; a Windows checkout with core.autocrlf holds CRLF.
  // Git stores LF, so neither form may be reported as a stale contract.
  const fixtures = [fixture("\r\n"), fixture("\n")];
  try {
    for (const root of fixtures) {
      const result = checkAgainst(root);
      assert.equal(result.status, 0, result.stderr);
    }

    // A semantic change must still fail: line-ending tolerance cannot hide a
    // regenerated key, schema field, or route.
    const drifted = fixtures[0];
    const target = path.join(drifted, "api.ts");
    fs.appendFileSync(
      target,
      "\nexport type ContractDriftProbe = { readonly id: string };\n",
      "utf8",
    );
    const result = checkAgainst(drifted);
    assert.equal(result.status, 1, "a changed contract must fail the check");
    assert.match(result.stderr, /stale: .*api\.ts/);
  } finally {
    for (const root of fixtures) {
      fs.rmSync(root, { recursive: true, force: true });
    }
  }
});
