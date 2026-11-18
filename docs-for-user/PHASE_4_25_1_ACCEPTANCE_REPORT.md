# Phase 4.25.1 — Guided Practice Acceptance & Security Hardening

**Status: PARTIAL.** All backend, frontend and static checks pass, and the
defects found in the Phase 4.25 bridge are fixed and independently verified.
The mandatory **live authenticated Playwright journeys were not executed** in
this session, so the browser acceptance gate is open. Nothing was staged,
committed, pushed, reset, stashed, or touched under `develop/`.

---

## 1. Repository state

| Item | Value |
| --- | --- |
| Repository root | `C:/Kplus_Project/DeepTutor-Product` |
| Branch | `feat/phase-4.19-visual-tutor-foundation` |
| HEAD (start and end) | `159ca107d29c826783a3c9a8a64b9862471c1bdf` |
| `origin` | `git@github-personal:hassanbht/SmartTutor.git` (fetch + push) |
| `upstream` | fetch `https://github.com/HKUDS/DeepTutor.git`, push sentinel `https://invalid.invalid/DO-NOT-PUSH.git` |

### Fresh Git inventory

| Measure | Before | After |
| --- | --- | --- |
| Staged files | 0 | 0 |
| Modified tracked files | 24 | 24 |
| Untracked paths | 72 | 75 (this phase added 4; 2 scratch logs) |

The "24 vs 25" disagreement in the earlier summaries is resolved: **24**
modified tracked files, measured directly from `git status --porcelain` at the
start of this phase. No historical count was reused.

Before: ` M` on 24 files (`adaptive.py`, `tutor.py`, `learning/adaptive.py`,
`course_factory/models.py`, `course_factory/service.py`, `policy.py`, five
learning tests, `learning/tutor.py`, `guardian_feedback.py`, the Phase 4.18.2
audit doc, `tests/multi_user/test_adaptive.py`, two web pages, `VisualRenderer`,
`adaptive-api.ts`, `adaptive-practice-api.ts`, `tutor-api.ts`, three locale
files) plus 72 untracked paths (Phase 4.18–4.25 reports, tutor tests, four
`e2e-live` specs, `Interactive*.tsx`, `GuidedPracticePanel.tsx`, e2e evidence
PNGs, `tests/e2e_fixtures/`).

After: the same 24 modified files, byte-identical (this phase did not edit any
of them), and the same 72 untracked paths plus the four files below. No
pre-existing modified or untracked file was overwritten or removed.

## 2. Files changed by this phase

| File | Change |
| --- | --- |
| `deeptutor/api/routers/tutor.py` | Element resolver hardened: objective-scoped concept/entity, lesson-sourced step labels, matrix-cell requirement, fail-closed ambiguity (`409`), `Literal` element type. |
| `web/components/tutor/GuidedPracticePanel.tsx` | Mount effect actually runs (`useCallback` → `useEffect`); loader decoupled from the translator so it fires once; rule-of-hooks/render-loop fix; unused imports removed. |
| `tests/multi_user/test_tutor_practice_resolution.py` | **New** — 18 acceptance tests (resolution, ambiguity, disclosure, read-only, lifecycle, cross-user). |
| `web/tests/guided-practice-panel.spec.tsx` | **New** — 11 panel tests. |
| `docs-for-user/PHASE_4_25_1_ACCEPTANCE_REPORT.md` | **New** — this report. |

Scratch logs `.tmp-4251-backend.log`, `.tmp-4251-backend2.log`,
`.tmp-4251-vitest.log` are test output, not deliverables, and are untracked.

## 3. What Phase 4.25 already had correct

* One `LearningProgress` aggregate, one `LearningStore` (SQLite, CAS via
  revision compare-and-swap), one `LearningService.grade_interaction()` write
  path, the existing mastery policy, assessment history and
  `SpacedRepetitionScheduler`. Guided Practice adds no store, engine,
  scheduler, or client-authoritative state, and no visual-selection
  persistence: the panel holds selection in React state only.
* `practice.start()` selects a question and registers it through
  `register_question()`; it never grades. Grading only happens in
  `submit_answer()` → `record_question_answer()` → `grade_interaction()`.
* The question card (`build_question_card`) never carries `expected_answer` or
  `explanation`; the citation link is withheld until the interaction is graded.
* Course ownership is structural (the per-user `CourseStore`), not a check.

## 4. Defects found and fixed

1. **Guided Practice never loaded (critical).** The panel called
   `load()` inside `useCallback` instead of `useEffect`, so it rendered
   "Loading…" forever and no question ever appeared. Any live journey would
   have stalled at step 6. Fixed with a mount effect.
2. **Re-fetch loop.** Making the effect depend on `load` was not sufficient:
   `load`'s `describe` dependency is rebuilt on every render (`t` identity), so
   the effect re-fired. Regression test caught it (`startTutorPractice` called
   3×). Fixed by storing the raw error and translating at render time, so
   `load` depends only on the element inputs.
3. **Forged process-flow step accepted.** `visual_element_id` was used verbatim
   as the concept name for `step`, with no check that the objective's
   authoritative flow contains such a step. A client could pass any string and
   reach an unrelated knowledge point with that name.
4. **Concept/entity not restricted to the objective.** Resolution searched all
   module concepts, so a node belonging to a *different* objective in the same
   module resolved.
5. **Comparison entity never checked against the matrix.** Entity resolution
   stopped at the module concept; it never verified that the server-authoritative
   matrix actually places that entity in a populated cell.
6. **Ambiguous knowledge points resolved by first match.** The scan across
   `LearningStore.list_all()` returned whichever path sorted first.
7. **Unsupported element type** produced a generic 404 instead of a schema
   rejection.

## 5. Resolver contract (verified behaviour)

`POST /api/tutor/practice/start` resolves in this order: course (per-user
`CourseStore`, foreign course absent → `404`) → revision (`422` when it is not a
readable revision) → objective (`422` when it is not in that revision) → element
→ learner knowledge point.

| Element type | Authoritative source | Accepted | Refused |
| --- | --- | --- | --- |
| `concept` | `objective.concept_ids` ∩ module concepts | id of a concept this objective declares | unknown id, forged id, concept of another objective → `404` |
| `step` | `revision.lesson_for_module(module).blocks` **for this objective** (same labels `/visual` renders) | exactly one block whose heading/first sentence equals the label | label absent from the flow, step of another objective, blank label → `404`; two blocks sharing the label → `409` |
| `entity` | module concepts ∩ objective, then `_comparison_evidence(..., [id])` | entity that the authoritative matrix places in at least one supported/conflict cell | entity with no populated cell → `409` |

The step contract is label equality because the stored visual identity *is* the
label (`InteractiveProcessFlow` sends `steps[i]`). Duplicate labels are
rejected rather than disambiguated, and no fuzzy or case-folded matching exists
anywhere.

### Ambiguous knowledge points

| Case | Result |
| --- | --- |
| exactly one KP with the exact name | session starts |
| no KP with that name | `404` |
| same name in two paths | `409` |
| same name twice in one path | `409` |
| similar but unequal name (`"Photosynthesis "`) | `404` |

There is no authoritative course↔path link in the data model, so ambiguity is
refused, never guessed. Each case has its own test.

## 6. Authorization and ownership

Derived from the authenticated token, never the body: learner identity
(`require_auth` → `user_from_token_payload` → `user_context`), course
ownership, path ownership, KP ownership (the store is per-user), and session
ownership (`submit_answer` loads the path inside the caller's context; a foreign
session is `PracticeNotFound`).

Request bodies are `extra="forbid"`: question text, expected answer, mastery,
review dates, citations and objective claims are rejected with `422`.

Negative tests: unauthenticated start (`401/403`), cross-user start (`404`),
unsupported type (`422`), unexpected field (`422`), forged concept (`404`),
forged step (`404`), step from another objective (`404`), entity without a cell
(`409`), duplicate step label (`409`), two-path and intra-path ambiguity
(`409`), cross-user answer submission (refused, one attempt remains).

## 7. Answer-key non-disclosure

Verified on the **serialized HTTP response** of `/practice/start`: a recursive
key scan asserts none of `expected_answer`, `correct_answer`, `correct_label`,
`correct_body`, `correct_option`, `answer_key`, `is_correct`, `explanation`,
`graded` appears anywhere in the payload, and that `feedback` is absent. The
card exposes only `question_id`, `prompt`, `objective`, `difficulty`, `attempt`,
`options[{label, body}]`, plus `allow_free_text`. Option bodies are answer
*choices*, which is permitted.

The correct label is only learned by submitting (the test submits a blind option
and reads `correct_label` afterwards). Browser network/DOM checks were **not**
performed — see §11.

## 8. Answer lifecycle, idempotency, concurrency

Verified through `practice.submit_answer` over a real session created by the
route:

* **Grade** — one new `QuizAttempt`, `replayed: false`, non-empty
  `correct_label`/`explanation`, `mastery.attempts` advanced by exactly one,
  `review.next_review_at` set by `SpacedRepetitionScheduler`.
* **Duplicate** — same answer again: `replayed: true`, same outcome, attempt
  count unchanged; no second evidence row, no second scheduling effect.
* **Conflicting retry** — different answer on the graded question: the
  committed outcome, correct label and learner label are returned unchanged; the
  attempt count stays put. No re-grade, no second logical attempt.
* **Persistence** — a fresh `LearningStore().load()` after the transaction
  observes the committed result.
* **Cross-user** — another learner's session is not found; the owner still has
  exactly one graded attempt.

Route-level HTTP concurrency for the answer endpoint was **not** re-run in this
phase; the existing Phase 4.24 route-level suite
(`tests/multi_user/test_adaptive_concurrency.py`) was executed and passed as
part of the regression run. The new route in this phase (`/practice/start`) was
exercised serially.

## 9. Read-only boundary

Test `test_starting_practice_writes_no_learning_state` snapshots the path before
and after a successful `/practice/start`: `quiz_attempts`, `mastery_levels`,
`repetition_states` and `learning_evidence` are byte-identical. `practice.start`
does create a durable interaction row and sets `pending_question` (session
preparation, one revision bump) — that is the existing Phase 4.24 contract, not
learning evidence, and it is distinguished from progress mutation in the test's
name and assertions.

Not verified: the same boundary after DOM interactions (select/deselect,
step navigation, matrix cell selection, panel open/close) in a real browser.

## 10. Frontend tests

`web/tests/guided-practice-panel.spec.tsx` — **11 passed**, covering: loading
state, question loaded, unavailable (`noQuestionYet`), `404` authentication
failure, `409` ambiguous/unsupported mapping, network failure, option selection,
pending state, triple-click duplicate-submit protection (exactly one call),
correct feedback, incorrect feedback with committed correct answer, committed
result lock after grading, no answer-key text before grading, retry after a
recoverable failure, and element type passthrough. The connection from
`VisualRenderer` → panel is covered by `tests/interactive-visual.spec.tsx`
(**21 passed**), which asserts `onPracticeStart(elementId, "concept"|"step"|"entity")`.

## 11. Not verified / blocked

* **Live authenticated Playwright journeys A–F: NOT RUN.** The harness exists
  (`web/tests/e2e-live/*.live.ts`, fixtures in `tests/e2e_fixtures/`, browsers
  installed) and is opt-in via `E2E_LIVE_API` / `E2E_LIVE_WEB` with
  `DEEPTUTOR_HOME=.tmp-e2e-home`. No practice journey spec exists yet, and this
  session did not stand up the backend + frontend + seeded practice data to run
  one. **This is the sole reason the phase is PARTIAL.**
* Desktop 1440 / mobile 390 / `fa-IR` RTL / `de-AT` layouts: not executed (they
  require the same live environment). No claim is made about them.
* Browser-level answer-key inspection (network tab, DOM) — covered only at the
  serialization layer.
* Scenario not exercised at route level: concurrent overlapping submissions on
  one session through HTTP (service-layer idempotency verified instead).

## 12. Localization

`npm run i18n:check` → **exit 1**, pre-existing and unrelated to this phase:
62 English `visual.*` keys have no `zh` entry, one `zh` placeholder mismatch,
`zh` at 6703/6854 (97.8%). This phase added no locale keys and edited no locale
file; the gap comes from Phase 4.25 shipping `en`/`fa-IR`/`de-AT` only. No
translation was removed or altered to force parity.

## 13. Commands and exit codes

| Command | Exit | Result |
| --- | --- | --- |
| `python -m pytest tests/multi_user/test_tutor_practice_resolution.py tests/multi_user/test_tutor_practice.py -q` | 0 | 25 passed (18 new + 7 existing) |
| `python -m pytest deeptutor/learning/tests/ …test_tutor_practice*.py test_adaptive.py test_adaptive_concurrency.py -q` | 0 | **1306 passed**, 2 warnings, 199s |
| `npx vitest run tests/guided-practice-panel.spec.tsx` | 0 | 11 passed |
| `npx vitest run tests/interactive-visual.spec.tsx` | 0 | 21 passed |
| `npm run typecheck` | 0 | clean |
| `npx eslint components/tutor/GuidedPracticePanel.tsx lib/adaptive-practice-api.ts` | 0 | clean |
| `npm run i18n:check` | 1 | pre-existing `zh` parity gap (§12) |
| `npx playwright test --project=live-e2e` | — | **not run** |

An earlier attempt to run the 1306-test suite in the foreground was cancelled by
the tool's 5-minute cap; it was re-run in the background to completion with the
exit status captured above.

## 14. Acceptance decision

**PARTIAL.**

Complete: all three element types have an independently verified
resolution contract; ambiguity and unsupported mappings fail safely; cross-user
start and answer submission are refused; the start response carries no answer
key; correct/incorrect grading follows the existing single write path; duplicate
and conflicting submissions preserve one authoritative result across a store
reload; starting practice mutates no learning state; the panel now actually
loads and has focused tests; backend and frontend regressions are green.

Outstanding before COMPLETE: authenticated Playwright journeys A–F, and the
desktop/mobile/RTL/localization layout checks, which depend on that live
environment.
