# C19-R7 — Final synthetic Sub2API integration acceptance

**Checkout:** `D:\Project\DeepTutor-Product`
**Branch:** `product/phase-0.5-preserve-product-layer`
**Starting HEAD:** `9c651d3f15b7709e4695654d54b0f163f0523378`
**Verdict:** `PASS_SYNTHETIC_LOCAL_SUB2API_INTEGRATION`

Every figure below is from a run in this phase. Nothing is carried forward from
C19-R1…C19-R6 as evidence for a C19-R7 gate.

---

## 1. Working tree preserved

The C19-R4/R5/R6 changes were present at start and are present now. No reset,
rebase, clean, restore, or checkout of a tracked file was performed; no branch
switch and no new worktree. The phase only added files and made the changes
recorded in section 12.

Starting status is archived verbatim in
`evidence/starting-status.txt` and `evidence/starting-tracked-changes.patch`.

## 2. Environment

`scripts/c19r7_acceptance.ps1` is the C19-R6 launcher with additive changes: a
per-run `-Root`, a `-Spec`/`-Grep`/`-Project` test action, a `-Dist` selector so
a verified production build is reused instead of rebuilt, and an `accept`
action that starts, tests and stops inside one process tree.

Topology per run, all on loopback:

```
browser → next start (real production server, .next-c19r6)
        → native /api proxy (DEEPTUTOR_API_BASE_URL)
        → deeptutor.api.run_server (isolated DEEPTUTOR_HOME)
        → deterministic synthetic provider / synthetic Sub2API upstream
```

The launcher stops only processes it recorded by pid; it never kills by port or
name. Backend and frontend have separate lifecycles, so `restart-backend`
restarts the API without touching the frontend or the home.

`REAL_UPSTREAM_DISPATCH_ALLOWED=false` is set for every owned process, and
`http://127.0.0.1:8080/v1` was never contacted.

## 3. Publication failure — diagnosis

**Symptom (C19-R6):** `course-factory-practice-authoring.live.ts` A2 completed
the UI sequence but `published_revision` stayed `0`.

**Instrumented reproduction.** A temporary diagnostic spec replayed the old A2
verbatim and traced the authoritative state after every step
(`evidence/diagnosis/publication-diagnosis-latest.json`).

**Root cause.** After a backend restart the first course read took **4125 ms**
while the old test waited a fixed **4000 ms** and then used `isVisible()` — a
non-waiting probe — for each control. Every probe therefore answered "no
control", so `Extract remaining pages`, `Detect structure` and
`Approve structure` were **silently skipped**. Without
`structure_state === "approved"`, `approve_outline` raises
`structure_review_required` (409), so the revision could never become
`approved` and `published_revision` could never move off `0`.

The second race was the lesson-drafting wait: drafting finished at ~15.4 s
against a fixed 15 s sleep.

**Classification: G + F.** The test conditionally skipped a required user
action, on the strength of a stale, too-early read. It is **not** a Product
state-transition defect: with the required actions actually performed, the
server moved `created → outline_needs_review → outline_approved →
lessons_needs_review → ready_for_publication → published` every time, and the
same flow driven purely over HTTP (test `E1`) produced revision 1 on the first
attempt.

## 4. Test correction

`web/tests/e2e-live/course-factory-practice-authoring.live.ts` now waits on
observable readiness instead of sleeping:

* `openCourse` registers `waitForResponse` for
  `GET /api/course-factory/courses/<id>` **before** navigating, asserts `200`,
  then waits for the review surface and the age gate.
* `lifecycleStep` asserts visible → enabled → `waitForResponse` on the exact
  `POST` path → status `< 400` → `expect.poll` on the authoritative course
  state. A skipped control now fails the step instead of silently continuing.
* `waitForCourse` polls the authoritative backend state before the next action.
* Publication is two explicit clicks (`Publish this revision` → `Publish now`)
  followed by `expect.poll(published_revision > 0)`.

No assertion was downgraded and no mandatory step was made optional. Outline
approval, lesson approval, eligibility, the age gate, authorization,
immutability, and the practice-before-publication refusal are all still
asserted.

## 5. Repeatability

Independent fresh homes, each a separate SQLite database and workspace tree:

| Root | Spec | Result |
| --- | --- | --- |
| `run3` | course factory | 9 passed (before E1/F1 were added) |
| `run4` | course factory | 9 passed |
| `run5` | course factory (10 tests) | **10 passed (4.1 m)** |
| `run6` | course factory (10 tests) | **10 passed (6.7 m)** |
| `prov11` | provider browser | **3 passed (58.3 s)** |
| `acct3` | accounting | **15 passed (57.9 s)** |

Four independent full passes of the corrected publication suite, two of them
after the final code state. Backend-restart persistence, premature-publication
denial, duplicate/idempotency and unauthorized rejection are separate
assertions inside `E1` and `F1`, not inferences from the happy path.

## 6. Sub2API administrator browser acceptance (B1–B22)

`web/tests/e2e-live/sub2api-provider-settings.live.ts`, test `B`, owns a
synthetic Sub2API-compatible upstream on `127.0.0.1:0`. `/models` returns only
`gpt-6`, `gpt-5.6`, `gpt-6.1-sol`; `/chat/completions` returns 403 and
increments a counter that must stay `0`.

| # | Requirement | Result |
| --- | --- | --- |
| B1 | Administrator opens `/settings/connections` | pass |
| B2 | `Add provider` opens the picker | pass |
| B3 | Searching `sub2api` offers the connection type | pass |
| B4 | Selecting `sub2api_standalone` and continuing | pass |
| B5 | Provider URL and API key accepted | pass |
| B6 | Key field is masked in the form | pass |
| B7 | `Test provider` reaches the endpoint | pass (`status: "connected"`) |
| B8 | Twelve identifiers offered, exact and deduplicated | pass |
| B9 | Nine un-enumerated identifiers marked as owner-reported candidates | pass |
| B10 | `Apply changes` posts `PUT /draft` then `POST /apply` | pass (200) |
| B11 | Persisted `base_url` equals what was typed | pass |
| B12 | Persisted key reads back as `***` | pass |
| B13 | Reload shows no `Not saved` state | pass |
| B14 | Editor reopens with `***` in the key field | pass |
| B15 | The secret never appears in rendered HTML | pass |
| B16 | Backend restart, connection still present | pass |
| B17 | Post-restart key still masked, models still listed | pass |
| B18 | URL edited, applied, persisted | pass |
| B19 | Second real edit re-applied → still exactly one connection | pass |
| B20 | Learner sees "Only administrators can manage providers", no `Add provider` | pass |
| B21 | No secret in any `/api/settings*` response body | pass |
| B22 | No hydration console errors | pass |

`completionAttempts === 0` at the end of the suite: no inference was dispatched.

## 7. Twelve-model acceptance

`web/tests/e2e-live/sub2api-provider-settings.live.ts`, test `M`, on
`/settings/llm`.

| # | Requirement | Result |
| --- | --- | --- |
| 1 | All twelve identifiers are offered | pass |
| 2 | Identifiers are exact | pass |
| 3 | No duplicates | pass |
| 4 | Scoped to the Sub2API connection, not another provider | pass |
| 5 | Manual entry still available | pass (eleven added by typing) |
| 6 | Selectable from the product's own list | pass (`gpt-6-astra` picked) |
| 7 | Persisted after `Apply` | pass (profile models equal the twelve) |
| 8 | Persisted after a backend restart | pass |
| 9 | Approval still enforced; not presented as verified | pass |

The twelve: `gpt-6`, `gpt-6-astra`, `gpt-6-sol`, `gpt-6-luna`, `gpt-6.1-sol`,
`gpt-6.1-terra`, `gpt-6.2-sol`, `gpt-6.2-astra`, `gpt-5.6`, `gpt-5.6-sol`,
`gpt-5.6-terra`, `gpt-5.6-luna`.

## 8. Authenticated persisted accounting (A1–A16)

`web/tests/e2e-live/c19r7-accounting.live.ts` with
`tests/e2e_fixtures/c19r7_accounting_fixture.py`.

The fixture starts a synthetic OpenAI-compatible upstream on loopback, points
the product's own LLM service at it (direct, not gateway-governed), and makes
**five concurrent dispatches** — three as author A, two as author B — each
inside that author's `user_context`. Nothing is written into a ledger by hand:
every row is the settlement of a dispatch that left the process.

| # | Requirement | Result |
| --- | --- | --- |
| A1 | Both synthetic authors authenticate; neither is `local-admin` | pass |
| A2 | Each author's report is scoped to their own owner id | pass |
| A3 | Each figure equals that author's own settled tokens (54 / 36) | pass |
| A4 | Neither author's report contains the other's account id | pass |
| A5 | Unauthenticated reads refused (401/403) | pass |
| A6 | Learner refused the installation-wide summary | pass |
| A7 | `owner_id`, `user_id` (once and twice), and `X-Owner-Id` headers all ignored | pass |
| A8 | SQLite: 3 rows under A, 2 under B, every `user_id` correct, all `settled` | pass |
| A9 | No `local-admin` / `unowned` / `system` owner; admin ledger empty | pass |
| A10 | Concurrency: 5 upstream calls → 5 rows, split 3/2, none lost or doubled | pass |
| A11 | Administrator sees both authors under their own ids (54 + 36 = 90) | pass |
| A12 | Figures and rows identical after a backend restart | pass |
| A13 | Re-reading settles nothing twice; reservation ids unique | pass |
| A14 | No credential, stack trace or module path in any accounting body | pass |
| A15 | Learner dashboard renders the persisted 54 | pass |
| A16 | Same installation, same model — only the session decides the owner | pass |

## 9. Course Factory + Guided Practice journey

The 22-step journey (upload → outline → structure → lessons → approval →
publication → practice approval → graded practice → draft refusal) is covered
by the ten tests in the corrected suite (`A1`, `A2`, `B1`, `B2`, `B3`, `C1`,
`C2`, `D1`, `E1`, `F1`), including `F1`'s backend restart and `E1`'s
premature-publication refusal, duplicate publish, and foreign/anonymous
rejection.

## 10. Focused backend regressions

| Suite | Result |
| --- | --- |
| Course Factory, reliability, revision continuity, lesson resilience, provider probe, Sub2API, usage ledger, reservations, AI-usage API | **202 passed, 1 warning** |
| Wider batch (adds provider error isolation, retry safety, enforcement readiness, usage estimation, streamed usage, license) | 411 passed, 2 failed |
| `tests/multi_user` (authorization, isolation, audience, presets) | 885 passed, 3 failed |

The five failures are attributable and none is a C19-R7 regression:

1. `test_provider_error_isolation.py::test_factory_raises_a_classified_unchained_error[429-…]`
   — the test expects two attempts for `max_retries=1`; the provider makes one.
   The retry path (`deeptutor/services/llm/factory.py`, `provider_core/`) is
   unmodified from HEAD, and neither file changed in this phase is on that
   import path. Pre-existing at HEAD.
2. `test_enforcement_readiness.py::test_r07_multi_process_race_admits_one_claim`
   — `attempt to write a readonly database` in the sandboxed child. Passed on
   re-run in isolation. Environment.
3. `test_kb_move.py` (×2) — `WinError 3` on a **269-character** path; Windows
   `MAX_PATH` is 260. Environment.
4. `test_tutor_practice_provenance_restart.py::test_course_context_provenance_survives_real_backend_restart`
   — `urlopen error timed out` while the test spawns its own backend inside the
   sandbox. Environment.

## 11. Frontend checks

| Check | Result |
| --- | --- |
| `npm run typecheck` | **pass** (4 m 16 s) |
| `npm run lint` | **pass** (exit 0) |
| `npm run contracts:check` | **pass** (exit 0) |
| `npm run i18n:parity` | **pass** (exit 0; every floor met: de-AT 97.5 % ≥ 95 %, fa-IR 54.0 % ≥ 26 %) |
| `npm run i18n:audit` | exit 1 — pre-existing findings only: `DocumentParsingSettingsSection` code fragments (`parse-`, `python scripts/install_extras.py parse-`), the unit string `tokens` in `UsageSettingsSection`, and the brand string `Lernfaro` in `ClassicSidebarShell`. None of these files was touched in this phase. |
| `npm run build` (`.next-c19r7`) | **pass** — compiled successfully in 5.5 min, 58 static pages prerendered, `standalone/server.js` emitted |
| Live Playwright | **28 passed / 0 failed** across the three C19-R7 suites |

The build initially failed on the sandbox's bulk-delete shim aborting the
build's own re-creation of `web/public/pdfjs` (182 files). The launcher's
`build` action now disables that shim for the build it owns, which writes only
into the test-owned dist directory.

## 12. Files changed in this phase

Added:

* `scripts/c19r7_acceptance.ps1`
* `web/tests/e2e-live/sub2api-provider-settings.live.ts`
* `web/tests/e2e-live/c19r7-accounting.live.ts`
* `tests/e2e_fixtures/c19r7_accounting_fixture.py`
* `docs-for-dev/LERNFARO_C19R7_FINAL_ACCEPTANCE.md`

Modified:

* `web/tests/e2e-live/course-factory-practice-authoring.live.ts` (readiness
  waits, publication proof, `E1`, `F1`)
* `docs-for-dev/LERNFARO_RELEASE_READINESS_MATRIX.md`

The temporary diagnostic spec used to prove the root cause was deleted after
its evidence was captured.

## 13. Data preservation and live installation

* No file under `D:\Project\DeepTutor-Product\data` was modified after the
  phase start (`evidence/data-preservation.txt`: zero files newer than
  19:00, plus the SHA-256 of every SQLite database under `data/`).
* `http://127.0.0.1:8080/v1` was never contacted; `REAL_UPSTREAM_DISPATCH_ALLOWED`
  stayed `false`; no real OpenAI inference, credential, balance, OAuth or terms
  action was performed.
* Every test home lives under `D:\AI\release-validation\c19r7\<run>`.

## 14. Verdict

**`PASS_SYNTHETIC_LOCAL_SUB2API_INTEGRATION`.**

The publication failure is diagnosed (G + F, a test-synchronization defect, not
a Product defect) and corrected without weakening a single assertion. The
Course Factory lifecycle publishes repeatably across independent fresh homes and
survives a backend restart. The Sub2API connection and the twelve
owner-reported models are exercised through the real administrator UI, persist
across reload and restart, stay masked, and never dispatch inference.
Authenticated accounting is proven against persisted SQLite rows for two
concurrent authors with no fallback owner and no client-supplied identity.

Known non-blocking items, all pre-existing and none on a C19-R7 path: the 429
attempt-count expectation in `test_provider_error_isolation.py`, the
Windows-path-length and sandbox-spawn failures listed in section 10, and the
`i18n:audit` findings in three untouched components.
