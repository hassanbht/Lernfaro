# Phase 4.25.2 — Live Guided Practice E2E & Production Acceptance

**Decision: PARTIAL.** Backend acceptance, the new route-level concurrency
tests, and the first four live browser journeys pass against real servers. One
journey blocks the rest of the browser matrix, and the reason is a genuine
product behaviour, not a test artifact, so the phase cannot be called COMPLETE.
Nothing was staged, committed, pushed, reset, stashed, or changed under
`develop/`.

---

## 1. Repository and Git

| Item | Value |
| --- | --- |
| Root | `C:/Kplus_Project/DeepTutor-Product` |
| Branch | `feat/phase-4.19-visual-tutor-foundation` |
| HEAD start / end | `159ca107d29c826783a3c9a8a64b9862471c1bdf` (unchanged) |
| `origin` | `git@github-personal:hassanbht/SmartTutor.git` fetch + push |
| `upstream` | fetch `https://github.com/HKUDS/DeepTutor.git`, push sentinel `https://invalid.invalid/DO-NOT-PUSH.git` |

Inventory before: staged **0**, modified tracked **24**, untracked **75**.
After: staged **0**, modified tracked **24** (same files, same content this
phase did not touch), untracked **83** (75 preserved + 4 deliverables below +
4 run artifacts: `test-results/` output and scratch logs). `git status --
develop` is empty. No pre-existing modified or untracked work was overwritten or
removed.

## 2. Changes made in this phase

| File | Kind | Purpose |
| --- | --- | --- |
| `tests/e2e_fixtures/tutor_practice_fixture.py` | new | Isolated live fixture: two learners, published course, lesson, concept map, one published question per selectable element. |
| `web/tests/e2e-live/tutor-practice.live.ts` | new | Nine live browser/API acceptance journeys (A–F, disclosure, responsive/RTL). |
| `tests/multi_user/test_tutor_practice_concurrency.py` | new | Route-level HTTP concurrency for answer submission. |
| `docs-for-user/PHASE_4_25_2_PRODUCTION_ACCEPTANCE_REPORT.md` | new | This report. |

No production code was modified in this phase. Phase 4.25.1's fixes
(`tutor.py` resolver, `GuidedPracticePanel.tsx` load effect) were read and
exercised, not rewritten.

## 3. Test environment

* Backend: `DEEPTUTOR_HOME=<fresh dir> python -m deeptutor_cli.main serve --port 8130`,
  `/api/auth/status` → 200.
* Frontend: `NEXT_PUBLIC_API_BASE=http://127.0.0.1:8130 npm run dev -- -p 3000`,
  `/login` → 200.
* Two synthetic accounts (`e2e_multi_a`, `e2e_multi_b`), a published course,
  a lesson with three blocks, three objective concepts, and a learning path
  with five knowledge points (`Photosynthesis`, `Chlorophyll`, `Glucose`,
  `Absorb light`, `Convert energy`) and one published authored question each.
* No provider calls, no real customer data. Everything under `.tmp-e2e-run*/`.

## 4. Journey results (run `pw3`, the best complete pass)

| # | Journey | Result |
| --- | --- | --- |
| A | Concept map → practice → **correct** answer, server-confirmed | **PASS** (4.1 s) |
| A2 | Concept map → practice → **incorrect** answer, committed correct answer shown | **PASS** (4.7 s) |
| B | Process flow step → practice resolves the authoritative step | **PASS** (3.5 s) |
| C | Comparison entity resolves or fails closed; forged ids refused | **PASS** (424 ms) |
| D | Read-only boundary | failed (timeout waiting for a flow step) |
| E | Cross-user security | not run (serial stop) |
| F | Duplicate / conflicting submission | not run |
| 8 | Responsive 390 + `fa-IR` RTL | not run |
| 9 | `de-AT` desktop | not run |
| — | Concurrency pytest | 2 passed |

After hardening A with an explicit "what element did the browser ask for?"
assertion, A began failing deterministically for a different reason (§5), which
blocks D–9 under serial mode. I did **not** delete that assertion to restore a
green run.

## 5. Finding — an open session shadows the selected element

The captured request body is `{visual_element_id: "c_photo", visual_element_type: "concept"}`,
and the response is:

```
{"session": {"objective": {"id": "kp-chloro", "name": "Chlorophyll"},
             "resumed": true, ...}}
```

`practice.start()` looks up an active interaction on the **path** and resumes it
before considering the selected objective. Any unanswered practice question on
that path therefore returns *its* objective, whatever element was clicked. The
UI faithfully renders the resumed session, so a learner who opens practice from
a different node can be shown an earlier, unrelated question with no
indication that their selection was ignored.

Consequences for acceptance: the mapping itself is correct (A/B/C passed when no
session was open, and `c_photo` resolves to `Photosynthesis` at the API level),
but the **journey** "select element X → receive practice for X" is not
guaranteed while a session is open. This needs a product decision (resume
explicitly, or refuse and let the learner finish first). It was not fixed here
because it changes behaviour outside this phase's "no new functionality" scope.

## 6. Answer-key non-disclosure

Verified in the passing journeys:
* recursive scan of the real `/api/tutor/practice/start` response body for
  `expected_answer`, `correct_answer`, `correct_label`, `correct_body`,
  `correct_option`, `answer_key`, `is_correct`, `explanation`, `graded` → none;
* before grading the DOM contains no explanation text, no "Correct answer"
  label, no "Why" block and no `role="status"` feedback region;
* exactly three authored choices are offered;
* after submitting, feedback appears only from the server response, and the
  submit control disappears once a result is committed.
Option bodies are necessarily visible: they are the answer choices.

## 7. Read-only boundary

The backend read-only test from Phase 4.25.1 still passes
(`test_starting_practice_writes_no_learning_state`). The browser version (D)
did not complete: it timed out waiting for a process-flow step after switching
visual types, so **no browser-level read-only claim is made** in this phase.

## 8. Cross-user, retry, concurrency

* Cross-user: API-level refusals for foreign course (`404`), foreign context
  (`404`) and foreign session answer are implemented in journey E but E did not
  run to completion; the Phase 4.25.1 service-level coverage still passes.
* Retry/idempotency: covered by the passing Phase 4.25.1 suite (grade once,
  replay immutable, conflicting retry immutable). Journey F did not run.
* **Route-level concurrency: PASS.** `tests/multi_user/test_tutor_practice_concurrency.py`
  → 2 passed. Four independent `TestClient` connections release from a
  `threading.Barrier` and POST the answer route on one SQLite store: exactly one
  graded attempt, one evidence row, identical learner label across all `200`
  responses; a late conflicting submission leaves the stored outcome, mastery
  and repetition state unchanged, and a reopened store shows the same records.

## 9. Responsive / RTL / localisation

Not executed (blocked by §5 and the serial stop). No screenshots were produced
this phase, so **no desktop, mobile, RTL or German layout claim is made**.

`npm run i18n:check` was not re-run in this phase. Phase 4.25.1 recorded exit 1
with 62 English `visual.*` keys missing from `zh` and one placeholder mismatch,
inherited from Phase 4.25; this phase added no locale keys and edited no locale
file, so that debt is unchanged.

## 10. Commands and exit codes (this phase)

| Command | Exit | Result |
| --- | --- | --- |
| `python -m tests.e2e_fixtures.tutor_practice_fixture seed` | 0 | fixture seeded |
| `python -m pytest tests/multi_user/test_tutor_practice_concurrency.py -q` | 0 | **2 passed** |
| `npx playwright test --project=live-e2e tests/e2e-live/tutor-practice.live.ts` | 1 | **4 passed, 1 failed, 4 not run** |
| `curl POST /api/tutor/practice/start` (entity `c_chloro`) | 200 | resolved to `kp-chloro`, `resumed: true` |

Not re-run this phase (Phase 4.25.1 evidence still the latest): the 1306-test
backend regression, `typecheck`, ESLint, `i18n:check`, `npm run build`.

## 11. Known limitations and blockers

1. §5 open-session shadowing blocks the multi-journey browser scenario.
2. Serial mode (`PW_SERIAL=1`) stops the run at the first failure, so D–9 have
   no result either way.
3. The runtime home is not fully isolated per run: earlier failed attempts left
   an open interaction that later runs resumed, which is how §5 surfaced.
4. No screenshots this phase.

## 12. Acceptance classification

| Item | Status |
| --- | --- |
| Fixture, live spec, concurrency test | Implemented |
| Concept-map correct journey | Independently verified (pw3) |
| Concept-map incorrect journey | Independently verified (pw3) |
| Process-flow step resolution | Independently verified (pw3) |
| Entity resolution / fail-closed | Independently verified (API, pw3 + curl) |
| Answer-key non-disclosure (wire + DOM) | Independently verified on the passing journeys |
| Route-level concurrency | Independently verified |
| Read-only boundary (browser) | **Not verified** |
| Cross-user (browser/API end-to-end) | **Not verified** (service-level only) |
| Retry/conflict journeys | Partially verified (service-level) |
| Responsive / RTL / de-AT | **Not verified** |
| Supported-element contract under an open session | **Defect found, unfixed** |

**COMPLETE is not claimed.** The unexecuted and failing gates above are exactly
the ones §17 of the phase brief requires.
