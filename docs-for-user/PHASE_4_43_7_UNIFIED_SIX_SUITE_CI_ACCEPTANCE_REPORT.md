# Phase 4.43.7 — Unified Six-Suite CI Pipeline & E2E Contract

**Date:** 2026-11-08
**Branch:** `feat/phase-4.19-visual-tutor-foundation`
**HEAD:** `159ca107d29c826783a3c9a8a64b9862471c1bdf` (unchanged)
**Scope:** CI/E2E contract only. No Chat Practice architecture, attach API,
MessageSegment, grading, mastery, adaptive policy or SRS logic was rebuilt. No
staging, commit or push.

This phase turns the Phase 4.43.6 six-suite browser acceptance into one
reproducible contract: a single manifest defines the suites, the runner and the
result report consume it, and GitHub Actions invokes that runner without keeping
a second list. It also investigated the two Phase 4.43.6 fixture assumptions
(test-only LLM capability, SRS `knowledge_types`) and found one of them was
hiding real product behaviour.

---

## 1. Fresh Git / worktree baseline

| Item | Value |
| --- | --- |
| Branch | `feat/phase-4.19-visual-tutor-foundation` |
| HEAD | `159ca107d29c826783a3c9a8a64b9862471c1bdf` |
| Staged files | **0** |
| Modified tracked files | **51** (unchanged from Phase 4.43.6) |
| Untracked files | **423** at the start of this phase, **512** at the end (runner logs, per-run isolated homes and this report) |
| Previous reports | untouched |

No `git reset`, `git clean`, force-checkout, broad restore, `git add .`/`-A`,
staging, commit, push, remote/global-config change, `develop/` change or
upstream merge/rebase/cherry-pick was performed. `upstream` stayed fetch-only.

---

## 2. Phase 4.43.6 six-suite baseline

Phase 4.43.6 delivered the working Chat Practice card and a six-suite local
acceptance: `authentication` 4, `tutor-practice` 9,
`source-to-course-adaptive` 14, `mastery-progression` 3,
`course-factory-practice-authoring` 8, `chat-practice` 9 — **47** Playwright
tests. That is the baseline, not a hardcoded expectation: this phase computes
every count from Playwright's own report.

---

## 3. Existing CI infrastructure (fresh audit)

| Component | Before this phase | Duplicated configuration | Action |
| --- | --- | --- | --- |
| Live suite registry | bash array `DEFAULT_SUITES` plus a `case` for the Chat config | Suite list existed only in the runner | **Replaced** by `scripts/e2e/live-suite-manifest.json` |
| Shell runner | `run_live_acceptance.sh`, per-suite home/backend/frontend, teardown | — | Reads the manifest; adds `--list/--validate/--suite/--all`, result JSON, step summary |
| Playwright configs | `web/playwright.config.ts` (`live-e2e` project) and `web/playwright.chat-practice.config.ts` | Two configs, one per representation | Kept; the manifest names which one each suite uses |
| Python interpreter | `.venv` locally, `PYTHON` override in CI | — | Kept; one interpreter for backend, fixtures and pytest |
| Node version | local v24.13.1; workflow `22` | — | CI stays `22` (declared); Node 22 local run **NOT VERIFIED** |
| `DEEPTUTOR_HOME` | `<run_root>/homes/<suite>`, absolute | — | Kept; the manifest runner owns it |
| Service startup | uvicorn + prebuilt `next start`, readiness polling | — | Kept; listener-PID resolution preserved |
| Process cleanup | listener PID on MSYS, `taskkill /T /F`; `kill`/`wait` elsewhere | — | Kept; failure path now records exit 99 and still tears down |
| Result reporting | console table only, counts not machine-readable | — | **Added** `live-acceptance-summary.json` from Playwright JSON |
| GitHub Actions | three jobs; live job called the runner | Job body had no suite list | Now `--all`, artifacts on `always()` |
| Artifact upload | logs + `web/test-results` on failure only | — | Summary JSON/Markdown + logs + results, `always()` |

The workflow did **not** enumerate suites before, and still does not.

---

## 4. Canonical registry design

`scripts/e2e/live-suite-manifest.json` (`schema_version: 1`) is the single
source of truth:

```json
{
  "schema_version": 1,
  "defaults": { "api_port": 8331, "web_port": 3331 },
  "suites": [
    {
      "id": "authentication",
      "name": "Authentication",
      "mandatory": true,
      "playwright": { "project": "live-e2e", "spec": "tests/e2e-live/authentication.live.ts" },
      "requires": ["backend", "frontend"]
    }
  ]
}
```

`tests/e2e_fixtures/live_suites.py` loads, validates, and renders it:

- `validate` rejects an unknown top-level/suite/playwright key, a non-1 schema
  version, an unsafe or duplicate `id`, a missing `name`, a non-boolean
  `mandatory`, an unknown `requires` value, a missing `config` **and**
  `project+spec` (or both), a duplicated target, and a spec/config file that
  does not exist. It also refuses a registry with no mandatory suite.
- `--shell` prints `id|name|mandatory|playwright-target`; the bash runner has no
  suite list of its own.
- `--list`, `--ids`, `--validate` support the documented commands.
- `report` builds the result file from actual rows.

The runner accepts `--all` (default), `--suite <id>` (repeatable; also accepted
positionally for compatibility), `--list`, `--validate`, `--help`. A subset run
is stamped `"gate": "subset"` and exits 0 only if every executed suite passed;
it can never be presented as the six-suite gate.

---

## 5. Exact suite IDs and paths

| ID | Name | Playwright target | Tests (final run) |
| --- | --- | --- | ---: |
| `authentication` | Authentication | `--project=live-e2e tests/e2e-live/authentication.live.ts` | 4 |
| `tutor-practice` | Tutor Practice | `--project=live-e2e tests/e2e-live/tutor-practice.live.ts` | 9 |
| `source-to-course-adaptive` | Source-to-Course Adaptive | `--project=live-e2e tests/e2e-live/source-to-course-adaptive.live.ts` | 14 |
| `mastery-progression` | Mastery Progression | `--project=live-e2e tests/e2e-live/mastery-progression.live.ts` | 3 |
| `course-factory-practice-authoring` | Course Factory Practice Authoring | `--project=live-e2e tests/e2e-live/course-factory-practice-authoring.live.ts` | 8 |
| `chat-practice` | Persisted Chat Practice Card | `--config=playwright.chat-practice.config.ts` | 9 |
| | | **Total** | **47** |

---

## 6. Machine-readable result schema

Written to `$E2E_RUN_ROOT/live-acceptance-summary.json` on every execution that
reaches the reporting step:

```json
{
  "schema_version": 1,
  "run_id": "20261108T105339Z-3253",
  "started_at": "2026-11-08T10:53:39Z",
  "finished_at": "2026-11-08T11:05:00Z",
  "duration_seconds": 681,
  "platform": "MINGW64_NT-10.0-19045 3.4.10.x86_64",
  "python": "3.12.0",
  "node": "v24.13.1",
  "playwright": "1.57.0",
  "backend_url": "http://127.0.0.1:8331",
  "frontend_url": "http://127.0.0.1:3331",
  "gate": "full",
  "result": "passed",
  "registered_suites": 6,
  "mandatory_suites": 6,
  "executed_suites": 6,
  "passed_suites": 6,
  "failed_suites": 0,
  "missing_mandatory_suites": [],
  "totals": { "tests": 47, "passed": 47, "failed": 0, "skipped": 0 },
  "suites": [
    {
      "id": "authentication",
      "name": "Authentication",
      "mandatory": true,
      "result": "passed",
      "exit_code": 0,
      "duration_seconds": 35,
      "tests": 4,
      "passed": 4,
      "failed": 0,
      "skipped": 0,
      "flaky": 0,
      "playwright_report": ".../logs/authentication-playwright.json",
      "log": ".../logs/authentication-playwright.log",
      "evidence": ".../docs-for-user/e2e-evidence/phase-4-41"
    }
  ]
}
```

Classification is deliberate:

- `passed` — exit 0, no unexpected test, at least one test ran, no flaky result;
- `failed` — nonzero exit, an unexpected test, or a retried-green test;
- `skipped` — every test skipped (did not run);
- `not_executed` — zero tests in the report;
- `infrastructure` — the Playwright JSON report is missing/unreadable.

`result` is `passed` only for a **full** gate with no missing mandatory suite and
no non-passing suite. A suite with no report is never a pass.

---

## 7. Playwright count extraction

Each suite runs with `--reporter=list,json --retries=0` and
`PLAYWRIGHT_JSON_OUTPUT_NAME=<run>/logs/<suite>-playwright.json`. Counts come
from the report's `stats` block (`expected`, `unexpected`, `skipped`, `flaky`);
no console-output parsing and no invented numbers. Human output is still captured
in `<suite>-playwright.log` with the original failure text.

Retries are disabled in the runner on purpose: a retried-green test is recorded
as `failed`, and a genuine retry is a new recorded gate attempt.

---

## 8. Environment isolation

For every suite: a fresh absolute `DEEPTUTOR_HOME` at
`$E2E_RUN_ROOT/homes/<suite>`, its own backend and frontend, `AUTH_ENABLED=true`,
`DEEPTUTOR_PRODUCT_AUDIENCE=adults_only`, deterministic Course Factory and
question-drafting providers, and the project interpreter. Ports are checked free
before each suite; the runner refuses to continue if a previous suite's
listeners remain. No suite reads another suite's home, and no suite depends on
execution order (the final run and the isolated runs prove both).

---

## 9. Python and Node selection

| Item | Value |
| --- | --- |
| Local interpreter | `.venv/Scripts/python.exe`, Python **3.12.0** |
| Backend / fixtures / pytest | same interpreter (no system site-packages) |
| Local Node | **v24.13.1** |
| CI Node | **22** (declared by the existing workflows; unchanged) |
| Local Playwright | **1.57.0** |

The new workflow pins Python `3.12` and Node `22`, matching the repository's
existing jobs. **Node 22 was not run locally**, so Node 22 compatibility remains
NOT VERIFIED.

---

## 10. Test-only LLM capability fixture (safety)

Phase 4.43.6 gave the test learner an inert catalog profile plus a `save_grant`
so the normal (not bypassed) `RequireCapability` gate unlocks Chat. This phase
added a fail-closed guard, `_require_isolated_home()`:

- `DEEPTUTOR_HOME` must be set — otherwise `SystemExit` before any profile write;
- it must resolve inside the E2E test root (`tests.e2e_fixtures.paths`), otherwise
  `ValueError: test home ... is outside the isolated test root` (verified by
  running `seed` with an outside home: **exit 1**).

The profile is also checked after catalog normalisation: any **non-empty**
`api_key`, `api_secret`, `token` or `access_token` aborts the fixture. An empty
credential field is expected because the catalog normalises profiles; the first
gate attempt failed precisely because the guard treated that empty field as a
secret (attempt 1, §16) — the check was corrected, not removed.

The grant is written only for `LEARNER_A` in that home. No production provider,
credential, network call or `RequireCapability` change was added. Four tests in
`tests/e2e_fixtures/test_chat_practice_fixture.py` pin the boundary and the
double `module_id`/`course_module_id` + `concept_id`/`course_concept_id` key
spelling the attach resolver depends on.

---

## 11. SRS `knowledge_types` investigation (finding)

Question: is `progress.knowledge_types` normally initialised by enrollment, or is
the Phase 4.43.6 fixture backfill a test-only field?

Answer: **the product initialises it on the canonical enrollment path.**
`LearningService.replace_modules_for_path()` → `_replace_module_set()` writes
`knowledge_types[kp.id] = kp.type` (`deeptutor/learning/service.py:469`, `:1801`),
and `grade_and_record` only advances `SpacedRepetitionScheduler` when that type is
present (`service.py:678`). `CourseStore`-based enrollment
(`course_factory.service.ensure_learning_path`) additionally binds
`source_course_id` / `source_course_revision`.

The Phase 4.43.6 fixture bypassed all of that: it constructed a
`LearningProgress` and wrote it straight to `LearningStore`, so the type was
absent and the review never scheduled; the backfill compensated for the bypass,
not for a product gap.

Corrective action (fixture only, no policy or scheduler change):

- enrollment now goes through `LearningService.replace_modules_for_path()`;
- the course provenance is bound in a store transaction, mirroring
  `ensure_learning_path` (this was the reason `practice/start` returned **409**
  in the first gate attempt);
- the practice item is published through `practice_authoring.add_item_in_tx()`
  (the same rule set as the UI), not appended to a hand-saved aggregate;
- the manual `knowledge_types` backfill was removed.

New regression test `deeptutor/learning/tests/test_enrollment_srs.py` proves the
chain on the real services: canonical enrollment populates
`KnowledgeType.MEMORY`; grading yields `review_count == 1`, a positive
`next_review_at` and a review-queue entry. A companion test documents the old
failure mode (hand-written aggregate → no schedule), so the bypass cannot return
silently.

---

## 12. Process management and cleanup

- Backend PID is the native listener resolved with
  `Get-NetTCPConnection` on MSYS (the Phase 4.43.6 correction is preserved); the
  shell wrapper stays as fallback.
- Only runner-owned PIDs are stopped: frontend, backend, and the replacement
  backend a restart test records in `E2E_BACKEND_PID_FILE` / `E2E_BACKEND_PID`.
- Teardown runs from the `EXIT` trap on success, failure and interruption;
  ports are then verified free before the next suite, and the runner exits 2
  rather than continuing on a dirty port.
- A suite whose services fail to start records exit **99** (classified
  `infrastructure`) and the runner still tears down and continues.
- No `taskkill /IM python.exe` or `pkill -f` pattern is used.

Linux/CI cleanup uses the same `kill`/`wait` branch; it is **not** exercised
locally (§22).

---

## 13. GitHub Actions workflow changes

`.github/workflows/smarttutor-learning-journey.yml`:

- Header now describes the live job as the manifest's suites (six today).
- The live step runs `bash scripts/e2e/run_live_acceptance.sh --all`. Its comment
  states that no suite names appear in the workflow. Verified by grep: the
  workflow contains **no** suite id.
- Artifacts upload on `if: always()`: `live-acceptance-summary.json`,
  `live-acceptance-summary.md`, `logs/` and `web/test-results`.
- The per-suite Markdown table is produced by the runner from the same JSON and
  appended to `GITHUB_STEP_SUMMARY`; the YAML's `journey-summary` job only
  reports job-level status and does not duplicate suite names.
- Permissions remain `contents: read`; concurrency keeps the pre-existing
  `cancel-in-progress: true` for the same ref.
- `frontend-quality` and `backend-regression` jobs are unchanged in scope (Node
  22 / Python 3.12, lockfile install, typecheck/lint/build, focused pytest).

---

## 14. Workflow validation

`actionlint` is **not installed** on this machine and no global tooling was
installed. Validation performed:

- YAML parses (`yaml.safe_load`) and exposes four jobs
  (`frontend-quality`, `backend-regression`, `live-browser-acceptance`,
  `journey-summary`);
- the live job contains the Chromium install and exactly one runner invocation,
  `bash scripts/e2e/run_live_acceptance.sh --all`;
- permissions are `contents: read`;
- `bash -n scripts/e2e/run_live_acceptance.sh` → 0;
- the registry validates (`manifest valid: 6 suites, 6 mandatory`) and
  `tests/e2e_fixtures/test_live_suites.py` (18 tests) fails on duplicate ids,
  missing specs, duplicate targets, unknown keys, an all-skipped suite, a
  missing report, and a subset run being mistaken for the gate.

Hosted execution is **NOT VERIFIED** (§22).

---

## 15. Local independent suite results

Each suite runs from its own fresh home. Standalone runs were performed for the
suites involved in a failure; the others were green in every combined run.

| Suite | Standalone evidence | Result |
| --- | --- | --- |
| `authentication` | `20261108T100102Z-1888` — 4/4, 34 s | passed |
| `tutor-practice` | `20261108T100102Z-1888` — 9/9, 56 s | passed |
| `chat-practice` | `20261108T093731Z-1993` — 9/9, 107 s | passed |
| `course-factory-practice-authoring` | `20261108T105037Z-3165` — 8/8, 172 s | passed |
| `source-to-course-adaptive` | green in every combined run (14/14) | passed |
| `mastery-progression` | green in every combined run (3/3) | passed |

---

## 16. Combined six-suite result — and every attempt

**Final combined gate: PASSED — 6/6 suites, 47/47 tests, 681 s**
(`20261108T105339Z-3253`, `.tmp-4437-gate-final`).

| Suite | Tests | Passed | Failed | Skipped | Duration | Exit |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Authentication | 4 | 4 | 0 | 0 | 35 s | 0 |
| Tutor Practice | 9 | 9 | 0 | 0 | 55 s | 0 |
| Source-to-Course Adaptive | 14 | 14 | 0 | 0 | 259 s | 0 |
| Mastery Progression | 3 | 3 | 0 | 0 | 43 s | 0 |
| Course Factory Practice Authoring | 8 | 8 | 0 | 0 | 169 s | 0 |
| Persisted Chat Practice Card | 9 | 9 | 0 | 0 | 116 s | 0 |

Attempt history (no silent retries; every attempt is a new recorded run):

| # | Run | Result | Failure and correction |
| --- | --- | --- | --- |
| 1 | `20261108T092318Z-491` | 5/6, 602 s | Chat Practice 4 failed/5 skipped. Two fixture defects I introduced: the new credential guard rejected the catalog's normalised *empty* `api_key`, and the canonical-enrollment change dropped `source_course_id`, so `practice/start` returned 409. Guard now rejects only non-empty secrets; course binding added. |
| 2 | `.tmp-4437-gate` | stopped | Authentication C failed with `net::ERR_ABORTED` from the navigation wait (middleware redirect races the document load). Fixed by retrying the redirect round-trip instead of failing on which call observed the abort. Attempt stopped after the failure was recorded (its remaining suites duplicate attempt 3). |
| 3 | `20261108T094400Z-1171` | 4/6, 700 s | Authentication A and Tutor Practice RTL: login click landed before hydration — **zero** `POST /api/auth/login` requests in the suite's backend log. Added `loginThroughForm` (retry until a session is proven). |
| 4 | `20261108T101906Z-2492` | 5/6, 752 s | Course Factory A1 timed out on the KB page. I had rebuilt the frontend by hand without `NEXT_PUBLIC_API_BASE`, and the runner reused that build; the client fell back to `:8001`. Added a build stamp. |
| 5 | `.tmp-4437-final2` | 5/6 | Same factory timeout after a correct rebuild: the shared login helper's extra navigation was the regression for this serial suite. Factory reverted to its original single-click login (verified 8/8 standalone in `20261108T105037Z-3165`). |
| 6 | `20261108T105339Z-3253` | **6/6, 681 s** | Clean pass, all six suites, 47/47. |

The failures were diagnosed from evidence (backend request logs, Playwright page
snapshots, JSON stats), not by loosening assertions. Retries stayed at zero.

---

## 17. Backend regression

CI-equivalent focused set (the 22 learning/authoring files from the workflow plus
the new contract tests), fresh `DEEPTUTOR_HOME`:

```
555 passed, 1 warning in 85.88s
```

`tests/e2e_fixtures/` + `test_enrollment_srs.py`: **33 passed**.

---

## 18. Frontend quality gates

| Gate | Result |
| --- | --- |
| `npm run typecheck` | exit 0 (run twice: before and after the test changes) |
| `npm run lint` | exit 0 — **0 errors, 57 warnings** (inherited, unchanged) |
| `npm run build` | exit 0 (production build; runner rebuilds with `NEXT_PUBLIC_API_BASE=http://127.0.0.1:8331`) |
| `web/.next/E2E_API_BASE` | `http://127.0.0.1:8331` (stamp added so a build for another port is never silently reused) |

---

## 19. Artifact and security policy

Uploaded on success and failure: result JSON, result Markdown, runner logs,
`web/test-results`. Not uploaded: `.env` files, homes, cookies, browser storage
state, JWTs, credentials, traces. Both Playwright configs keep tracing off for
the live projects because a trace records request headers and cookies. Artifact
retention stays 7 days.

---

## 20. Known inherited test failures (not hidden, not re-run)

From Phase 4.43.6, unchanged by this phase:

- focused session-store subset: **56 passed / 6 failed / 1 skipped** (five
  inherited `MissingIdentityError` fixtures and
  `test_sqlite_store_migrates_legacy_chat_history_db`, which also fails in
  isolation on Windows in an untouched file);
- Node tests: **1,453 passed / 11 failed** (ten locale/label, one proxy-policy
  harness);
- ESLint: 0 errors / 57 warnings.

They remain visible in the pre-existing `tests.yml` (`web-tests` → `npm run
check`, `python-tests` → `pytest tests deeptutor/learning/tests`); this phase did
not exclude, suppress or delete them, and did not run those full suites, so no
new pass is claimed for them. The six-suite live gate is a separate, mandatory
acceptance contract, and it is green on its own terms.

---

## 21. Node 22 status

**NOT VERIFIED.** Only Node v24.13.1 was available locally. The workflow pins 22
as the repository already declares; no version change was made.

## 22. Hosted CI status

**NOT VERIFIED.** No commit or push was authorized, so no GitHub Actions run
occurred. The workflow is CI-ready (`--all`, manifest-driven, artifacts,
`GITHUB_STEP_SUMMARY`). After a branch update, the check names to configure as
required are:

- `Frontend quality`
- `Backend learning regression`
- `Live browser acceptance`
- `Journey gate summary`

`actionlint` and Linux process cleanup are likewise unexercised locally.

---

## 23. Exact commands and results

```bash
python -m tests.e2e_fixtures.live_suites validate      # manifest valid: 6 suites, 6 mandatory (0)
python -m tests.e2e_fixtures.live_suites list          # 6 rows, exit 0
python -m tests.e2e_fixtures.live_suites shell         # id|name|mandatory|target, exit 0
bash -n scripts/e2e/run_live_acceptance.sh             # exit 0
pytest -q tests/e2e_fixtures/ deeptutor/learning/tests/test_enrollment_srs.py   # 33 passed
pytest -q <22 CI files + 4 new>                        # 555 passed, 85.88 s
bash scripts/e2e/run_live_acceptance.sh --suite chat-practice              # 9/9, 107 s
bash scripts/e2e/run_live_acceptance.sh --suite authentication --suite tutor-practice  # 13/13, 91 s
bash scripts/e2e/run_live_acceptance.sh --suite course-factory-practice-authoring      # 8/8, 172 s
bash scripts/e2e/run_live_acceptance.sh --all          # 6/6 suites, 47/47, 681 s, exit 0
cd web && npm run typecheck                            # exit 0
cd web && npm run lint                                 # exit 0, 0 errors / 57 warnings
cd web && npm run build                                # exit 0
```

Run roots retained: `.tmp-4437-gate-final`, `.tmp-4437-factory3`,
`.tmp-4437-verify`, `.tmp-4437-chat-only`, `.tmp-4437-run`, `.tmp-4437-gate2`,
`.tmp-4437-final`, plus every attempt log `.tmp-4437-*.log`. Superseded run
roots for repeated attempts were removed when the same attempt was re-run; the
logs of those attempts are kept and are the evidence cited in §16.

---

## 24. Final Git / worktree status

| Item | Value |
| --- | --- |
| Branch | `feat/phase-4.19-visual-tutor-foundation` |
| HEAD | `159ca107d29c826783a3c9a8a64b9862471c1bdf` |
| Staged | **0** |
| Modified tracked | **51** (same set as before the phase) |
| Untracked | **512** (evidence, logs, homes, this report) |
| Ports 8331 / 3331 | free after teardown |
| Commit / push | none |

New files this phase: `scripts/e2e/live-suite-manifest.json`,
`tests/e2e_fixtures/live_suites.py`, `tests/e2e_fixtures/test_live_suites.py`,
`tests/e2e_fixtures/test_chat_practice_fixture.py`,
`deeptutor/learning/tests/test_enrollment_srs.py`, and this report. Modified:
`scripts/e2e/run_live_acceptance.sh`,
`.github/workflows/smarttutor-learning-journey.yml`,
`tests/e2e_fixtures/chat_practice_fixture.py`,
`web/tests/e2e-live/runtime.ts`, and the login helpers in
`authentication.live.ts`, `tutor-practice.live.ts`,
`source-to-course-adaptive.live.ts`, `mastery-progression.live.ts`.

---

## Summary

The six-suite gate now has one source of truth. The manifest defines it, the
runner executes it and writes a machine-readable result whose counts come from
Playwright, and CI invokes the runner without a second list. The SRS fixture
assumption was wrong and is fixed at its real cause — canonical enrollment, not a
manual field backfill — with a regression test. The test-only capability profile
cannot leave an isolated home or carry a credential.

Locally: **6/6 suites, 47/47 tests, three frontend gates and 555 backend tests
pass**. Hosted GitHub Actions and Node 22 remain **NOT VERIFIED**, and the
inherited session-store/Node failures remain open and visible.
