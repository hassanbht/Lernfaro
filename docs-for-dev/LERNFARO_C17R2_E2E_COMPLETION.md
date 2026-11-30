# Lernfaro — C17-R2 E2E Completion and Release Verification

Status: complete for the C17-R2 scope. No Product user data was modified and no
live recovery was applied.

- Repository: `D:\Project\DeepTutor-Product`
- Branch: `product/phase-0.5-preserve-product-layer`
- Starting SHA (C17-R1 head): `f1960c7bd971c126ae937ed40bdf96d42e684301`
- Corrective commit: `3a454d718` (code, tests, locales, this report)
- Evidence (outside Git): `D:\AI\release-validation\c17r2\evidence`
- Isolated homes: `D:\AI\release-validation\c17r2\home\{learner,ai-usage,multiuser-fixed,video-fresh2}`
- Ports owned by C17-R2: backend 8430 / 8431, frontend 3431 (the pre-existing
  3417/3418/8417/8418/8419 services and the 18080 gateway were left running)

## 1. What C17-R2 changed in the Product

Only two Product defects needed code, and both were narrow. Everything else in
C17-R2 is evidence, rehearsal and documentation.

| Change | File | Why |
| --- | --- | --- |
| Admission-authority path guard | `deeptutor/services/llm/admission_authority.py` | the guard refused every path containing a `users` component, i.e. all of `C:\Users\…\Temp`. It now matches the ledger shape (`…/users/<owner>/user/…`) on the given **and** the resolved path, so junctions/symlinks still fail closed. |
| Guard tests | `tests/services/llm/test_admission_authority_path.py` (new) | profile temp allowed; owner ledger tree, `..` traversal and symlink refused; no file created on refusal; suffix rule enforced. |
| `kb_move` staging path | `deeptutor/services/workspace/kb_move.py` | `.index_assets/<64-hex>/<name>` pushed real workspace paths past `MAX_PATH` on Windows (`LongPathsEnabled=0`). The staging directory now uses a 16-character digest prefix. |
| Persian AI Usage gap | `web/scripts/add-ai-usage-strings.mjs` + `web/locales/{en,de,de-AT,fa-IR,zh}/app.json` | the status distribution renders `t(status.replace(/_/g, " "))`, and `failed_before_dispatch` had no key, so a raw English label ("failed before dispatch") appeared on the Persian dashboard. Found by the live browser test, not by review. |
| Clip-route test fixture | `tests/multi_user/test_learning_video.py` | the fixture fabricated a readiness report whose `text_to_video` entry came from the machine, so the clip fallback test passed or failed depending on ambient settings. It now states the entry it mocks. |

No prompt, model-approval rule, quota, licence or routing behaviour was changed.

## 2. Data safety (gate A)

- 32 Product SQLite databases were snapshot with `sqlite3.backup` before any
  forensic read; hashes and sizes are in `evidence/snapshots/manifest.json`.
- After every test in this phase, all 32 files were re-hashed: **32/32
  byte-identical, 0 changed, 0 missing**. `live_unchanged: true` is also
  recorded in `recovery/rehearsal-report.json` around the rehearsal.
- The rehearsal ran against copies under
  `D:\AI\release-validation\c17r2\recovery`; the live ledger and chat database
  were read, never written.
- Test homes are copies under `c17r2\home`; the repository `data/` tree was not
  used as a runtime home at any point in this phase.

## 3. Recovery (gates C, D, E)

Full detail is in `LERNFARO_C17R2_DATA_RECOVERY_AUDIT.md`; the owner-facing
version is `LERNFARO_C17R2_RECOVERY_DECISION_FA.md`. Summary of what was
actually proven:

**Chat history — rehearsed, not restored.** Source `chat_history.db`
(`c7a5a07b…`, 5,980,160 bytes, 110 sessions / 215 messages / 1,576 events) was
inserted into a copy of the live database: 110/215/110/110/1576 rows added,
one new table (`reading_quiz_help_events`) created, `foreign_key_check` empty,
`integrity_check ok`, session ids and the session→messages map identical, zero
orphans, ownership preserved, and a running backend's `SQLiteSessionStore`
listed all 110 sessions and read their messages. The pre-insert copy is the
deterministic rollback artifact.

**Usage ledger — three options materialised, merge rejected.** The live ledger
(50 calls, 25 reservations, `inst_b9a446892a52473791b01af0ecb4a841`) and the
pre-incident ledger (174 calls, 3 reservations) are different installations with
disjoint identities; a logical merge would sum unrelated accounting. Option C is
rejected with that evidence. Options A and B were both built and verified on
copies.

**Mastery — identity conflict.** Zero path-id overlap between the 5 pre-incident
paths and the 17 current paths; 5 pre-incident paths reference sessions that no
longer exist. Copying rows would attach scores to a causal history that is not
there, so neither a merge nor an overwrite is recommended; keep current, archive
the old.

## 4. Guided/Visual Tutor error paths (gate G)

`c17r2\e2e\tutor_error_paths.py` — **29/29 checks passed**, against the running
Product (backend 8430, isolated learner home, pinned local gateway on 18080 with
deterministic scenario models). Evidence: `evidence/tutor-error-paths.log` and
`.json`.

| Check | Result | What it proves |
| --- | --- | --- |
| T1 | PASS | grounded tutor answer returns with citations from in-scope sources |
| T2 | PASS | malformed provider output is refused (`generation_failed`), no partial draft stored |
| T3 | PASS | no invented source scope in the answer |
| T4 | PASS | timeout before content is reported as a failure, nothing settled |
| T5 | PASS | timeout after partial streamed content keeps the job unsettled and non-confirmed |
| T8 | PASS | ambiguous provider outcome is reported, survives a backend restart, and the user can still sign in |
| T9 | PASS | a second learner is denied the course and its practice route |
| T10 | PASS | tutoring produces no mastery progression |
| T11 | PASS | a repeated request id does not double-settle the reservation |
| T12 | PASS | ambiguous dispatch stays in conservative hold across a restart, never settled as confirmed |
| setup.* | PASS | each scenario is asserted to be running against its own approved model (`…-badjson`, `…-idle`, `…-delayed-content`, `…-ambiguous`) |

Notes that matter for the reading of this table:

- The tutor **explanatory** turn is served locally (retrieval over pinned
  sources, no provider dispatch), so malformed output and timeouts cannot occur
  on `/api/tutor/context`. The real provider boundary is the practice-draft
  route (`POST /api/course-factory/courses/{id}/practice/drafts`), which is where
  T2/T4/T5/T8/T11/T12 are exercised.
- T6/T7 (cancellation before/after dispatch) are covered by the ledger's own
  reservation tests rather than by a browser action; there is no cancellation
  control on this route to drive from a UI. They are reported as covered at the
  API level, not as browser-driven checks.
- Visual Tutor: the rendered visual is produced locally; nothing in these checks
  calls a billable image/video provider. No paid provider was used in C17-R2.
- An earlier revision of this harness reported "25/29" with green T2/T4/T5/T8.
  Those were **false passes**: the restarted backend was still serving the
  previous process (the pidfile named an exited wrapper while the child kept the
  port), so drafting was `approved_model_mismatch` and every request failed for
  the wrong reason. The harness now resolves the real listener from `netstat` and
  kills it before restarting, and asserts the active model before each scenario.

## 5. Product E2E re-run (gate I)

All runs used isolated homes under `c17r2\home` and the local gateway.

| Area | Command surface | Result |
| --- | --- | --- |
| AI Usage (browser) | `web/tests/e2e-live/ai-usage.live.ts` against frontend 3431 + backend 8431 | **21 / 21 passed** (1.4 m) |
| Admin UI (browser) | `web/tests/e2e-live/admin-ui.live.ts` | **2 / 2 passed** after the locale fix (initially 1 failed: raw `failed before dispatch` on the Persian dashboard) |
| Guided/Visual Tutor error paths | `c17r2/e2e/tutor_error_paths.py` | **29 / 29 passed** |
| Security regression | `tests/core/test_agentic_chat_wire_messages.py`, `tests/services/storage/test_attachment_store_atomic_writes.py` | **6 / 6 passed** |
| Multi-user isolation | `tests/multi_user` (short `--basetemp`, isolated home) | **954 passed, 0 failed** (953 + the clip test after its fixture was made deterministic) |
| `test_kb_move` | `tests/multi_user/test_kb_move.py` | **14 / 14 passed** |
| LLM admission authority | `tests/services/llm` | **996 passed, 3 failed** (from 2 428 / 13 / 21) |
| Guard suite | `scripts/run_isolated_tests.py --suite llm-guard` | **64 passed** |
| Frontend | `next build` (includes TypeScript), `npm run i18n:parity`, `eslint` on the changed script | build OK, parity OK, lint clean |
| Backup / restore | recovery rehearsal on disposable copies | see §3 |

The three remaining `tests/services/llm` failures are provider CLI state, not
Product logic: `test_claude_code_provider::test_missing_login_is_reported_as_error_response`
and `test_github_copilot_provider::test_unavailable_model_does_not_send_inference[False]`
/ `[True]`. They fail on a machine without those CLIs signed in, and they were
failing for the same reason before this phase.

`npm run i18n:audit` exits 1 on pre-existing findings that are not translations
of UI copy (CLI command literals in a settings hint, the `Lernfaro` brand in
`alt`/`aria-label`, the literal `"tokens"` in a usage help section). Parity —
which is what the new key could break — passes.

## 6. Gate verdicts

| Gate | Verdict | Basis |
| --- | --- | --- |
| A. Original Product data unchanged | **PASS** | 32/32 database hashes identical after all work |
| B. Backups and forensic evidence preserved | **PASS** | C15/C16 snapshots, pre-C17 snapshot, C17-R2 snapshot manifest with SHA-256 and WAL sidecars |
| C. Chat recovery rehearsal validated | **PASS** | insert-only rehearsal on a copy, 110/215/1,576 rows, FK/integrity clean, app reopened every session |
| D. Ledger provenance and alternatives | **PASS** | identity proven different; A and B built, C rejected with evidence |
| E. Mastery provenance and alternatives | **PASS** | 0 path overlap, 5 orphaned pre-incident paths, merge invalid |
| F. Persian owner decision package | **PASS** | three separate decisions, checklists, exact approval sentences |
| G. Tutor error paths tested | **PASS** | 29/29 with per-scenario model assertions |
| H. Guards remain fail-closed | **PASS** | new guard tests including symlink/traversal refusal and "no write on rejection" |
| I. Product E2E pass or classified | **PASS** | AI Usage 21/21, admin 2/2, tutor 29/29, security 6/6, multi-user 954/954; 3 LLM failures classified as provider CLI state |
| J. Prohibited actions avoided | **PASS** | no paid provider, no quota activation, no licence change, no Sub2API action, no push |

## 7. Remaining limitations

1. **No data was restored.** The Product still holds the C13 archive state: zero
   chat messages, the older 50-row ledger, and 17 mastery paths of which 15
   match neither incident generation exactly. Recovery waits on the owner's
   three decisions.
2. **The writer of the replacement is still unidentified.** The content is
   proven (C13 archive); the executing command is not. Recorded as unresolved
   rather than guessed.
3. **Cancellation paths (T6/T7)** are covered at the API level, not through a
   browser control.
4. **`test_kb_move` needs a short `--basetemp`** on this machine. The Product
   defect is fixed; the default Windows pytest temp root is still deep enough
   that the profile path itself can exceed `MAX_PATH`.
5. **`i18n:audit`** reports pre-existing non-copy findings; parity passes.
6. The three provider-CLI LLM tests need those CLIs installed and signed in.

## 8. Next necessary action

Owner decision on the three recovery items in
`LERNFARO_C17R2_RECOVERY_DECISION_FA.md`. Nothing else in C17-R2 blocks normal
manual testing: the Product layer is intact, the guards are closed, and the
supported E2E surfaces pass on an isolated home.
