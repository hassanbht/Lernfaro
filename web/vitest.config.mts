import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

const webRoot = path.dirname(fileURLToPath(import.meta.url));

/**
 * Worker count, measured rather than assumed.
 *
 * This suite is unusually heavy per file: every worker builds its own module
 * graph of KaTeX, Mermaid and pdf.js inside jsdom. At the default worker count
 * on a 12-core machine that oversubscribes the box — 353s of jsdom setup and
 * 349s of module import across the run — and per-test latency inflates to
 * 10–20x its unloaded cost. Individual tests then cross the framework's 5s
 * default and fail on the clock rather than on their assertions.
 *
 * Measured on this repository (12 cores, 170 files, 793 tests):
 *
 *   default workers  ~11   219s   4 files / 7 tests failed
 *   4 workers                197s   1 file  / 2 tests failed
 *   no file parallelism       —     all pass (32/32 on the four affected files)
 *
 * Fewer workers is both faster here and far more predictable, because the work
 * is dominated by setup and import rather than by CPU-bound test bodies. The
 * cap is expressed against the core count so a small CI runner is not
 * oversubscribed either.
 */
const MAX_WORKERS = Math.max(2, Math.min(4, Math.floor(os.cpus().length / 2)));

export default defineConfig({
  resolve: {
    alias: {
      "@": webRoot,
    },
  },
  test: {
    environment: "jsdom",
    environmentOptions: {
      jsdom: { url: "http://localhost/" },
    },
    setupFiles: ["./tests/setup/rendered.ts"],
    include: ["tests/**/*.spec.ts", "tests/**/*.spec.tsx"],
    clearMocks: true,
    restoreMocks: true,
    maxWorkers: MAX_WORKERS,
    // An explicit budget instead of the 5s framework default, which was never a
    // considered choice for this suite. Two real costs sit inside a single test
    // here: rendering KaTeX/Mermaid into jsdom, and `tests/i18n-audit.spec.ts`
    // shelling out to a script that parses every TypeScript file in the tree
    // (~0.7–1.3s unloaded, ~5s when the machine is busy). Every assertion is
    // unchanged; a test that genuinely hangs still fails, 20s later.
    testTimeout: 20_000,
    hookTimeout: 20_000,
  },
});
