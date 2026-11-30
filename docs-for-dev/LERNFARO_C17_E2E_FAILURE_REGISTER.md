# Phase 1J.3-C17 — Failure register

Every entry is something that did not go as intended in this phase. They are kept
separate by cause, because "the test was wrong", "the product is wrong" and "this
machine cannot run it" call for different work.

Evidence root: `D:\AI\release-validation\c17\evidence`.

---

## §1 Phase incidents (caused by this acceptance run)

### F3 — test records written into the product's real data home

**What happened.** The first `pytest tests/multi_user` run was started without
`DEEPTUTOR_HOME`, so the suite resolved the product's default (repository) data
home. Four courses were created there at `2026-11-30T17:56:46Z`
(`course_factory.sqlite3`: `c-9f7bbf0b28da`, `c-cdde68f1a8ce`, `c-1517a7d4c594`,
`c-a463761b5a70`), and `chat_history.db` / `usage.sqlite3` were touched.

**Impact.** 4 synthetic courses in a personal dev install. The same run also
inherited the home's synthetic licence (`ST-JOURNEY-002`, `max_users: 2`), which
turned into 6 *test* failures — see F6.

> **Correction (C17-R1).** The claim that no ledger or session record was lost was
> wrong. A read-only audit found that `chat_history.db` and `usage.sqlite3` were
> **replaced** at 17:42Z and 17:44Z — inside the C17 learning-suite run and before
> the 17:56Z multi-user run — losing 110 sessions / 215 messages / 1,576 turn
> events and the 174-call November ledger, and leaving a foreign October ledger in
> its place. The four-course correction still verifies exactly. See
> `LERNFARO_C17R1_DATA_ISOLATION_AUDIT.md`. Nothing was restored.

**Correction.** Both databases were copied to `evidence/product-db-backup/`
(`course_factory.sqlite3.bak`, `usage.sqlite3.bak`), exactly those four rows were
deleted (125 → 121 courses), `PRAGMA integrity_check` = `ok`, and zero rows from
that time window remain. Every subsequent run used `c17\home-pytest`, verified by
re-running `tests/multi_user` in isolation (F6).

**Prevention.** Never run this product's pytest suite without an explicit
`DEEPTUTOR_HOME`; the C17 scripts now pass one for every invocation. Documented
here rather than quietly fixed, because the same mistake is easy to repeat.

---

## §2 Product defects found (open)

### D1 — administrator users page overflows at a 402 px viewport

- **Where:** `web/app/(admin)/admin/users`, measured at 402×874.
- **Measured:** `documentElement.scrollWidth` 571 px vs viewport 402 px → **169 px
  of horizontal overflow**; the role column and row actions are pushed off-screen
  (evidence: `screens/admin-users-narrow.png`).
- **Impact:** an administrator on a phone must scroll sideways to read a user's
  role; the last column is not reachable without horizontal scrolling.
- **Not fixed in C17:** the fix is a layout change in a product UI surface that no
  other C17 evidence depends on, and choosing between "compact the table" and
  "stack the row into cards" is a design decision.
- **Fixed in C17-R1:** page root contained (`overflow-x-hidden`), table in its own
  `overflow-x-auto` region with `min-w-[42rem]`, header stacked below `sm`. 0 px of
  document scroll at 375/402/768/1280, table scrolls internally, all four columns
  and the Add-user action present. 15/15 browser checks + 2/2 live Playwright
  regression (`admin-ui.live.ts`); screenshots inspected.
- **Status:** FIXED (C17-R1).

### D2 — two Persian strings are not localized on the installation usage page

- **Where:** `web/app/(admin)/admin/ai-usage`, locale `fa-IR`.
- **Observed:** the active tab renders as **"Overview"** in Latin script, and the
  request-status line renders as **"16 completed"** — only the number is Persian.
  Everything else on the page is correctly RTL Persian (evidence:
  `screens-gateway/gw-admin-ai-usage-persian.png`).
- **Impact:** cosmetic but visible in a released language; the layout itself is
  correct, so this is a missing key, not an RTL defect.
- **Fixed in C17-R1:** keys added to `locales/fa-IR/app.json` (`Overview` →
  `نمای کلی`, `completed` → `تکمیل‌شده`) plus the six ledger status values, mirrored
  into de/de-AT/en/zh; parity exit 0; live RTL check sees no English status token.
  Long explanatory footnotes on that page remain English (separate backlog).
- **Status:** FIXED (C17-R1) for status labels and headings.

---

## §3 Defects found and corrected during the phase

### D3 — adopting the replay fix broke the product's SDK client stubs

- **What happened.** The first version of `_sanitize_chat_client()` read
  `client.chat.completions.create` unconditionally, as upstream does. Three
  existing product tests stub the SDK with objects that have no `chat` attribute,
  so `_build_openai_client` raised `AttributeError`:
  `test_agentic_client_does_not_force_responses_for_azure`,
  `test_agentic_client_forced_chat_completions_beats_auto_responses`,
  `test_agentic_client_passes_disable_ssl_http_client`.
- **Why it matters.** This is exactly the class of regression a blind cherry-pick
  introduces: the upstream commit is correct in upstream's test world and wrong in
  this product's.
- **Correction.** The wrapper now resolves the chain defensively and returns the
  client untouched when it has no callable `chat.completions.create`, so client
  construction semantics never change. Re-verified: those files plus both new test
  files pass (24/24), and the affected suite dropped from 18 to 16 failures with
  no new ones.

### D4 — the storage fix alone still failed under concurrent renames on Windows

- **What happened.** With upstream's unique-staging-file change applied, 24
  concurrent writes to one attachment target still raised
  `PermissionError: [WinError 5]` from `os.replace`.
- **Why it matters.** The upstream fix removes the *staging-file collision* but
  assumes the final rename is a wait-and-swap. It is not on Windows, and this
  product runs on Windows.
- **Correction.** Added a bounded retry (40 × 10 ms) around `os.replace` for
  `PermissionError` only; every other `OSError` still propagates. The test that
  found it now passes for the right reason.

---

## §4 Harness corrections (the test was wrong, not the product)

| # | Harness assumption | Reality | Fix |
| --- | --- | --- | --- |
| H1 | Citations sit inline on each concept (`concept["evidence"]`) | Evidence is a revision-level collection referenced by `evidence_ids` | Read `revision["evidence"]` |
| H2 | A practice draft answers `{id, status, questions}` | It answers `{batch: {status, generation.validation}, drafts: [...]}` | Read the envelope; assert `accepted == proposed == len(drafts)` |
| H3 | Malformed output returns an HTTP error | The product records a **failed batch** and answers 201 with `error_code` | Assert `batch.status: generation_failed` and that no draft was added |
| H4 | A ledger count for "today" equals this run's dispatches | The window is the whole UTC day and includes earlier runs | Compare the **delta** against receipts (3 == 3) |
| H5 | Receipts carry a correlation id | get-tok forwards the request but not the correlation header, so `request_id` is null | Assert `auth: present`, `response_format: json_object`, `prompt_chars > 0` instead |
| H6 | Changing the *product's* active model could test invalid output | That trips the approval gate (`approved_model_mismatch`) and proves nothing about validation | Keep the approved model and route the **gateway key** to a misbehaving fixture |
| H7 | `pytest --timeout=300` is available | `pytest-timeout` is not installed | Drop the flag |
| H8 | A fresh isolated home is enough to run `tests/multi_user` | Two modules need `data/user/settings/main.yaml` | Copy settings into the isolated home |

---

## §5 Pre-existing failures (baseline-identical, not caused here)

Established by running the same tests in a **disposable worktree at the
authoritative HEAD** (`f2df331b9`), then removing that worktree.

| Suite | Baseline (`f2df331b9`, unmodified) | Patched tree | Classification |
| --- | --- | --- | --- |
| `tests/multi_user` (6 affected modules) | **11 failed, 172 passed** | identical 11 failures, 943 passed overall in the isolated full run | pre-existing |
| `tests/services/llm` | not re-run in full at baseline | **16 failed, 952 passed, 21 errors** — 8 admission-integration, 2 enforcement-readiness, 2 copilot, 1 claude-code, 2 provider-pool | environmental (see below) |
| `deeptutor/learning/tests` | — | **1441 passed** | green |
| `tests/core` | — | **3 failed** (`test_exec_tool_runs_python_via_sandbox`, `test_exec_tool_compiles_cpp`, one more exec case), 386 passed | environmental: no sandbox/compiler toolchain on this machine; matches the C16 known-failure list |
| `tests/services/storage` | — | green | green |

The 11 `tests/multi_user` failures: `test_account_presets` (3), `test_audience`
(2), `test_kb_move` (2), `test_learning_surface_map` (1), `test_owner_path_service`
(2), `test_partner_access` (1). One representative traceback is
`MissingIdentityError: No authenticated identity is bound to this operation` —
these fixtures expect an identity/home wiring that this machine's environment
does not supply. They reproduce byte-for-byte on the untouched HEAD, so they are
not C17 regressions and were **not** "fixed" by weakening them.

The `tests/services/llm` errors are
`ValueError: the admission authority must not live inside an owner ledger tree` at
fixture setup — an installation-authority path guard interacting with the test
home on this machine, not with the code paths C17 changed.

### F6 — the repository's synthetic licence constrained the tests

The repository data home carries `ST-JOURNEY-002` (`max_users: 2`, features
course_factory/adaptive_learning/visual_tutor, signed, `kid: journey-key-2`).
Tests that inherit that home hit `generation_not_licensed` when creating a third
account. **This is licensing working correctly**; the C17 homes carry no licence
and are unlimited. Re-running with an isolated home reduced `tests/multi_user`
from 17 to 11 failures (the 6 licence-driven ones disappeared).

---

## §6 Blocked / not executed, with reasons

| Item | Why | Status |
| --- | --- | --- |
| `web/tests/e2e-live/ai-usage.live.ts` (21 tests, green in C16) | C17: fixture hardcoded `D:\AI\gateway-r8\state.json`. **C17-R1: unblocked** — the fixture now takes env/state-file configuration (no historical path), and `next start` got `NEXT_PUBLIC_API_BASE`; **21 passed, 0 failed, 0 skipped** against the real backend + frontend with an isolated home | PASS (C17-R1) |
| Adaptive-learning attempt lifecycle (answer → correctness → adaptive next step) | C17: not driven. **C17-R1: driven** — 21/21 attempt checks + 6/6 post-restart verify, including incorrect grading without mastery claim, adaptive next step, correct-answer advancement exactly as reported, and learner-B denial | PASS (C17-R1) |
| Guided practice / visual tutor generated answers | C17: not driven. **C17-R1: driven** — 13/13 (grounded guided turn, local visual rendering, cross-user denial, no mastery change) | PASS (C17-R1) |
| Tutor invalid provider output; turn timeout / cancellation | Not driven in either phase; the deterministic fake upstream could produce both | NOT_TESTED (C17-R1 remaining) |
| Licence issuing / install-ID stability / deployment-profile switching | Out of scope by instruction (never create or modify a customer licence) | NOT_TESTED |
| Product version upgrade path | No newer product release exists to upgrade to | NOT_TESTED |
| Concurrent provider dispatch storm | `test_admission_integration` needs POSIX multi-process and fails identically on baseline | NOT_TESTED (environmental) |

## §6a C17-R1 re-test of the eleven multi-user failures

Isolated rerun (`DEEPTUTOR_HOME` under `c17r1\home`): **181 passed, 2 failed**.
Nine of the eleven pass once the home/licence is isolated (fixture configuration,
not product behaviour); the two `test_kb_move` cases fail inside `shutil.copy2` /
`mkdir` with `[WinError 3]` on paths longer than `MAX_PATH` with
`LongPathsEnabled=0` — environmental and identical on the untouched baseline. No
licence limit was raised and no test was skipped. Details:
`LERNFARO_C17R1_CORRECTIVE_ACCEPTANCE.md` §2.7.

## §7 Environment notes (not defects, recorded so they are not re-discovered)

| Note | Detail |
| --- | --- |
| E1 | `next start` warns that the build uses `output: standalone`. The served frontend works (307 → `/login`, pages render, all checks above). Same note as C16. |
| E2 | The historical `deeptutor` container is `unhealthy` (its environment predates the production security gate). Owned by another project; **not** stopped, not pruned, and not used by this product's native runtime. |
| E3 | The model-approval contract requires `DEEPTUTOR_COURSE_FACTORY_APPROVED_MODEL` **and** `DEEPTUTOR_COURSE_FACTORY_LANGUAGES` in addition to the provider: an approval is an operator declaration, not just an active catalog model. The first gateway run failed with `approved_model_missing` because of this — correct behaviour, wrong harness config. |
| E4 | A port collision during setup produced two backends on 8418 (one failed to bind inside its own log). Resolved by killing only the recorded PID and restarting through `start-backend.sh`; the final listener is owned by the script's pidfile. |
| E5 | Docker was not running at the start of the phase. It was started (Docker Desktop) to run the pinned get-tok stack, and its pre-existing `deeptutor*` containers came up with it. They were left untouched. |

## §9 C17-R2 corrective pass

### F7 — the Product data home was rolled back to the C13 archive

The C17-R1 audit could prove the replacement and its window but not its content.
C17-R2 identified it: the live `chat_history.db`, `usage.sqlite3`, the 121
courses and 15 of the 17 mastery paths are **the `product-data-c13.tar.gz`
archive state**, the same artifact restored into `D:\AI\tmp\c14-restore` on
2026-11-29. All 50 ledger rows are value-identical, and the course id set is
121/121. The home was rolled back, apparently through a supported restore
routine, in the 2026-11-29 15:25Z → 2026-11-30 17:42Z window; the executing
command is still unidentified. Nothing was restored. Full evidence and the
three owner decisions: `LERNFARO_C17R2_DATA_RECOVERY_AUDIT.md` and
`LERNFARO_C17R2_RECOVERY_DECISION_FA.md`.

### D4 — the admission-authority path guard rejected every Windows temp path

`admission_authority._validated_path` refused any path containing a `users`
component, which on Windows is `C:\Users\<name>\…` — i.e. every pytest temporary
directory. It failed closed, but it made 30 `tests/services/llm` cases
unrunnable and it did not express the actual invariant ("not inside
`data/users/<owner>/user`").

Fixed narrowly: the guard now matches the ledger shape structurally, checks both
the given and the resolved path (so a symlink/junction into a ledger tree is
still refused), and keeps the `.sqlite3` suffix rule. New tests:
`tests/services/llm/test_admission_authority_path.py` — profile temp paths
allowed, product owner tree refused with no file created, `..` traversal
refused, symlink refused, lookalike names allowed, suffix enforced.

Result: `tests/services/llm` **996 passed, 3 failed** (from 2 428 passed / 13
failed / 21 errors). The three remaining failures are provider CLI state
(`claude_code` login, two `github_copilot` model-availability cases), unchanged
and unrelated.

### D5 — `test_kb_move` overflowed `MAX_PATH` through a 64-character digest

The two failures were real: `kb_move` staged indexed images under
`.index_assets/<sha256-hex>/<file>`, and a realistic workspace path plus 63
characters of digest exceeded Windows' default 260-character limit
(`[WinError 3]`).

Fixed minimally: the staging directory uses a 16-character digest prefix (the
file name still disambiguates). `tests/multi_user/test_kb_move.py` — **14 passed**
with a short `--basetemp`. The machine's default pytest temp root
(`C:\Users\Adak\AppData\Local\Temp\pytest-…`) is still too deep for these two
fixtures on its own, so the suite is run with a short basetemp; the test itself
was not weakened or skipped.

### F8 — one AI Usage status label was still English on the Persian dashboard

The C17-R1 localisation added keys for the statuses we knew about. The live
browser test showed a sixth: the distribution renders `t(status.replace(/_/g,
" "))`, and `failed_before_dispatch` had no key, so it printed as
"failed before dispatch" inside an otherwise Persian card.

Fixed in `web/scripts/add-ai-usage-strings.mjs` (+1 key, all five locales) and
regenerated. `admin-ui.live.ts` is now 2/2 and `i18n:parity` is OK.

### E6 — the Tutor error-path harness was passing for the wrong reason

The first runs reported 19/29 and then 25/29 with T2/T4/T5/T8 green. They were
not: `start-backend.sh stop` used a pidfile that named an already-exited wrapper
while the server child kept port 8430, so the "restarted" backend was still on
the previous model and `/practice/status` answered
`approved_model_mismatch`. Every failed request was therefore refused before
dispatch — which the checks read as the expected failure.

The harness now resolves the real listener from `netstat`, kills it, waits for
the port, and asserts `practice/status.model` equals the scenario model before
running that scenario. Result: **29/29**, and the review target is real.

### F9 — `test_learning_video` clip test depended on ambient provider settings

The clip-fallback test fabricated a readiness report from
`probe_readiness()` and then overrode narration, visuals and assembly — but not
`text_to_video`, which is what `_clip_available()` reads. On a machine whose
settings hold no text-to-video provider the job was correctly recorded as
blocked, and the test failed. The fixture now states the entry it mocks; the
module is 21/21 and `tests/multi_user` is 954/954.

## §8 Remaining unsupported capabilities (unchanged by C17)

1. **Hard quota enforcement** — the shadow layer is audit-only; nothing in this
   phase enabled or weakened it.
2. **Commercial billing guarantees** — a local fake upstream proves routing,
   settlement and accounting, not commercial provider semantics or price accuracy.
3. **Desktop packaging** — not built, not evaluated, not required by this
   deployment profile; this is why the v1.7.4 signing rotation does not apply.
4. **MCP OAuth grant refresh** — upstream improved it; the product does not use it
   in its release path, so adopting it would be unverified change.
5. **`v1.7.2`–`v1.7.4` feature migration** — deferred as a scoped phase; see
   `LERNFARO_C17_UPSTREAM_COMPARISON.md` §7.
