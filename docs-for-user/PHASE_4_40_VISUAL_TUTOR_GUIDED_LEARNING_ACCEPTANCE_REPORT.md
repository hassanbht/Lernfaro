# Phase 4.40 — Visual Tutor Rendering Repair & Complete Guided Learning Loop

Status: **COMPLETE** (with one inherited-failure note and one documented policy outcome).

Scope: repair the Visual Tutor rendering blocker reported by Phase 4.39, then run
the full learner journey from published course to persisted mastery, adaptive
next objective and spaced review in a real browser.

All work was executed on the local checkout
`D:\Project\DeepTutor-Product`, on branch
`feat/phase-4.19-visual-tutor-foundation`.

---

## 1. Fresh Git / worktree baseline

| Item | Value |
| --- | --- |
| Repository | `D:\Project\DeepTutor-Product` |
| Branch | `feat/phase-4.19-visual-tutor-foundation` |
| HEAD | `159ca107d29c826783a3c9a8a64b9862471c1bdf` |
| Staged files | 0 |
| Modified tracked files | 42 |
| Untracked files | 234 |

Baseline was captured before any edit. Nothing was staged, committed, reset,
cleaned, force-checked-out, or pushed during this phase. No remotes, global
config, `develop/` content, or credentials were touched. All pre-existing
modified and untracked work from Phases 4.18–4.39 was preserved; the only
tracked-file edits made in this phase are listed in §8.

Final status is identical except for the phase's own files (§30).

---

## 2. Phase 4.39 audit findings

Phase 4.39 concluded that "concept nodes do not render in the frontend". That
conclusion was **wrong**, and this phase proves it three ways:

1. The isolated stack returns a genuine visual for the enrolled objective:
   `POST /api/tutor/context` → 200, `POST /api/tutor/visual` → 200 with
   `visual_type: "concept_map"` and one cited node (`c1`).
2. A real browser paints that node: `[data-testid="visual-node"]` with
   `data-node-id="c1"`, a 514×106 box, inside `[data-testid="objective-visual"]`.
3. Clicking the node's own button opens `[data-testid="concept-detail-panel"]`,
   which contains the practice control.

The three causes of the false negative were in the *test harness*, not the app:

| Reported symptom | Actual cause |
| --- | --- |
| "context returns nothing usable" | The harness passed the **concept id `c1`** where an **outline objective id** (`m1o1`) is required. |
| "clicking a node does nothing" | The harness clicked the `<li>`. Its centre lands on the citation block, outside the 44 px node button, so no selection fired. |
| "/visual returns 422" | The probe omitted `title`, which the request model requires (`max_length=120`). |

Nothing in the frontend silently dropped a valid payload; there was no
discriminator mismatch, no runtime validator rejection, and no stale-state bug.

---

## 3. `_objective_evidence()` correction and its regression results

Phase 4.39's fallback was:

```python
concept_ids = getattr(objective, "concept_ids", []) or []
if not concept_ids and module:
    concept_ids = [c.id for c in module.concepts]
```

Audited against the model: an outline **objective** may carry its own
`concept_ids`; a **module** owns `concepts`. The fallback is only sound when the
module establishes one unambiguous objective, so it was made fail-closed.

New helper in `deeptutor/api/routers/tutor.py`:

```python
def _authoritative_concept_ids(module, objective) -> list[str]:
    """Objective-level concepts when declared; the module's concepts only when
    the module names exactly one objective. Anything else fails closed."""
```

`_objective_evidence()` and `_objective_concept_ids()` both use it, so
`/context`, `/visual` and practice element resolution share one rule. A module
with several objectives and no objective-level `concept_ids` now yields **no**
concepts (honest unavailable state) instead of attaching every module concept to
every objective.

Regression coverage: `deeptutor/learning/tests/test_tutor_objective_mapping.py`
(objective with explicit ids, single-objective module fallback, multi-objective
module fails closed, multiple modules, duplicate display names, repeated concept
ids across modules, missing module, empty module concepts, ambiguous
association, per-concept evidence, stable `CourseConceptRef` resolution, and
cross-course isolation). See §26 for the run.

---

## 4. Objective → module → concept mapping rules (as implemented)

- Identity is `CourseConceptRef = (course_id, course_module_id, course_concept_id)`.
- Stable ids only; display names are never identity.
- Evidence chunks attach through the knowledge point that the concept maps to.
- Ambiguity fails closed; no association is invented.

---

## 5. Actual backend VisualSpec contract (captured, sanitized)

```jsonc
// POST /api/tutor/context  → 200
{
  "course_id": "course_293cbe35d30049b6",
  "revision": 1,
  "objective": { "id": "m1o1", "module_id": "m1" },
  "concepts": [
    { "id": "c1", "module_id": "m1",
      "name": "Photosynthesis converts light energy into chemical energy in plants" }
  ]
}

// POST /api/tutor/visual  → 200
{
  "visual_type": "concept_map",
  "title": "…",                       // required by the request model
  "nodes": [
    { "id": "c1",
      "label": "Photosynthesis converts light energy into chemical energy in plants",
      "kind": "concept",
      "citation": { "chunk_id": "…", "document_title": "photosynthesis_<ts>.pdf",
                    "page": 1 } }
  ],
  "edges": [],
  "accessibility_text": "Concept map with 1 concepts and 0 relationships."
}
```

Classification: **correct and renderable**. Field names match the TypeScript
`VisualSpec` type (`visual_type`, `nodes[].id/label/kind/citation`); no
camelCase/snake_case mismatch exists. The fixture used by the renderer test is
derived from this genuine response, not invented.

---

## 6. First point where concepts were lost, and root cause

There was no data-loss point. Traced end to end:

`/context` → `/visual` → `lib/tutor-api.ts` → tutor page state →
`InteractiveComponent` → `InteractiveConceptMap` → `[data-testid="visual-node"]`.

At `InteractiveComponent` the dispatch was previously a fall-through chain that
sent **any** unrecognized `visual_type` to `InteractiveConceptMap`, where a
non-concept payload paints an empty list — a silent disappearance. That is a
genuine honesty defect (not the cause of the 4.39 false negative), and it was
the only renderer defect found.

**Root cause of the Phase 4.39 blocker: test-harness error (§2), not a frontend
rendering defect.**

---

## 7. Exact correction

`web/components/tutor/VisualRenderer.tsx`
- Explicit dispatch: `concept_map` / `hierarchy` / `timeline` →
  `InteractiveConceptMap`; `process_flow` → `InteractiveProcessFlow`;
  `comparison_matrix` → `InteractiveComparisonMatrix`.
- Any other `visual_type` renders a safe, explicit fallback
  (`data-testid="visual-unsupported"`) with an i18n'd message
  (`t("visual.unsupportedType", { defaultValue })`). No silent empty state.

Test affordances added (no behaviour change), needed because the controls are
translated per locale:
- `web/components/tutor/InteractiveConceptMap.tsx` → `data-testid="practice-concept"` on the practice button.
- `web/components/tutor/GuidedPracticePanel.tsx` → `data-testid="practice-submit"` on the submit button.

No concept data is hardcoded, no demo nodes were added, no eligibility rule was
weakened, and the VisualSpec remains the single source of nodes.

---

## 8. Modified files

Tracked (modified):
- `deeptutor/api/routers/tutor.py` — fail-closed `_authoritative_concept_ids()`.
- `web/components/tutor/VisualRenderer.tsx` — explicit dispatch + honest fallback.

New (untracked):
- `deeptutor/learning/tests/test_tutor_objective_mapping.py` — mapping regressions.
- `web/tests/tutor-visual-contract.spec.tsx` — renderer contract tests.
- `web/tests/e2e-live/source-to-course-adaptive.live.ts` — the S1–S14 journey.
- `web/components/tutor/InteractiveConceptMap.tsx`, `web/components/tutor/GuidedPracticePanel.tsx` — untracked from earlier phases in this worktree; this phase added only the two test ids.

---

## 9. Renderer unit and contract tests

`web/tests/tutor-visual-contract.spec.tsx` (7 tests, all passing) covers:
genuine-response fixture, `concept_map` dispatch, empty node list, unsupported
type fallback, node identity (`data-node-id`), node label rendering, and
selection callback wiring.

Sibling suites re-run green: `interactive-visual`, `guided-practice-panel`
(43 tests total across the three files).

---

## 10–12. Browser-visible nodes, identity, and PracticeItem ownership

Evidence run (learner `e2e_440_learner_z`, user id `u_15d463cc62d4452cb9d0d309f9978dbd`):

| Element | Value |
| --- | --- |
| Course | `course_293cbe35d30049b6` (published revision 1) |
| Learning path | `course-course_293cbe35d30049b6` |
| Module / objective | `m1` / `m1o1` |
| Course concept | `c1` |
| KnowledgePoint | `course_293cbe35d30049b6_m0_kp0` |
| PracticeItem | authored 201, `origin: "learner_authored"`, `status: "published"`, `objective_id` = the KnowledgePoint above |

Rendered node: `data-node-id="c1"`, label = the source-backed concept sentence,
citation = `photosynthesis_<ts>.pdf — p.1`. Node selection happened through a
real Playwright click on the node button; the detail panel then exposed
`practice-concept`.

Practice availability: the objective is `practicable: true`,
`availability: "ready"`, and `Start Practice` is reachable only after a node is
selected. The neighbouring objective (`…_m1_kp0`) reports the honest
`needs_question` state.

Screenshots: `desktop-1440-concept-map.png`, `mobile-390-en-concept-map.png`,
`desktop-1440-fa-IR-concept-map.png`, `desktop-1440-de-AT-concept-map.png`.

---

## 13–16. Guided Practice start through the UI, question identity, answer-key privacy

- Clicking `practice-concept` fired a real
  `POST /api/tutor/practice/start` → 200.
- Session objective = `course_293cbe35d30049b6_m0_kp0`; `path_id` = the enrolled path.
- `session.question.prompt` equals the persisted PracticeItem prompt.
- `origin: "learner_authored"`, `status: "awaiting_answer"`.
- Every option object exposes exactly `["body", "label"]`; the start payload
  contains neither `"correct"` nor `"expected_label"`. Answer keys stay server-side.
- The panel shows the same prompt and exactly 3 options; `practice-submit` is
  present but disabled until an option is chosen.

Screenshots: `desktop-1440-guided-practice.png`, `mobile-390-en-guided-practice.png`,
`desktop-1440-fa-IR-guided-practice.png`, `desktop-1440-de-AT-guided-practice.png`.

Pending-interaction rules were not modified and their suites re-ran green
(§26): same objective resumes, different objective conflicts, ambiguous fails
closed, missing question returns the honest unavailable state.

---

## 17–19. Explicit submission, canonical grading, mastery before/after

Submitted through the rendered radio group + `practice-submit` (real browser
input, no API substitution for the action; the response was only observed).

Before grading (persisted): `mastery_levels {}`, `quiz_attempts 0`,
`learning_evidence 0`, `repetition_states {}`.

Grading response (200):

```jsonc
{ "outcome": "correct", "replayed": false, "hints_used": 0,
  "learner_label": "C", "correct_label": "C",
  "next_step": "continue",
  "mastery": { "value": 0.5, "threshold": 1, "verified_mastered": false,
               "attempts": 1, "strength": "limited" },
  "review": { "next_review_at": 1794593755.41, "review_count": 1 } }
```

After grading (persisted): `mastery_levels {course_…_m0_kp0: 0.5}`,
`quiz_attempts 1`, `learning_evidence 1`, one `repetition_states` entry, one
`review_queue` entry.

The write path is `LearningService.grade_interaction()` and the value is
`compute_mastery()`'s output; no threshold was changed and no second store
exists. Duplicate submission returned 200 with `replayed: true` and did not add
a second attempt, evidence row, or review. The map projection reports
`{mastery: 0.5, status: "learning", adaptive_state: "learning"}` and the
learner-facing page shows "Attempts recorded: 1" before and after a reload.

Screenshot: `desktop-1440-mastery-after-grading.png`.

---

## 20. Post-grading adaptive next objective

Two different canonical surfaces exist and both were verified against their own
contract (learned the hard way — an earlier assertion wrongly assumed one):

1. **Path-scoped gate** — `GET /api/mastery-paths/progress/{pathId}/map` →
   `next` = `policy.next_objective(projection)`:

   ```jsonc
   { "knowledge_point_id": "course_293cbe35d30049b6_m0_kp0",
     "action": "assess", "gate": "qualitative", "status": "learning",
     "mastery": 0.5, "threshold": 1,
     "reason": "Objective is below its mastery gate; keep working it until it clears." }
   ```

   The graded objective is still the path's next step — derived from persisted
   mastery, not hardcoded.

2. **Practice route** — `GET /api/mastery-paths/practice/overview` →
   `recommended` = the same path and objective, `practicable: true`,
   `availability: "ready"`.

3. **Learner-facing page** — `/adaptive` (fed by `GET /api/adaptive/next`)
   rendered "Revisit step photosynthesis_<ts>.pdf · Photosynthesis converts light
   energy into chemical energy in plants", and the same reading survived a
   reload. For the acceptance learner the recommendation belonged to this path
   (`owned paths: ["course-course_293cbe35d30049b6"]`).

**Documented product behaviour:** `/api/adaptive/next` is a *learner-global*
recommendation that rotates across the paths a learner owns and is marked
`presented` when served. Earlier attempts to assert "the global recommendation
is this path" failed against learners that had accumulated several paths from
previous runs. The test now asserts the canonical path-scoped decision instead,
and separately asserts that the global recommendation names a path the learner
actually owns. This is recorded as a property of the existing policy, not a
defect and not something this phase changed.

Screenshot: `desktop-1440-adaptive-after-grading.png`.

---

## 21. Spaced repetition (existing `SpacedRepetitionScheduler`)

The scheduler did produce a real review from the real grading result:

```jsonc
{ "course_293cbe35d30049b6_m0_kp0": {
    "interval_index": 1, "consecutive_correct": 1, "consecutive_wrong": 0,
    "next_review_at": 1794593755.41, "difficulty": 0.352,
    "stability": 60.899, "retrievability": 1, "desired_retention": 0.9,
    "review_count": 1, "lapse_count": 0, "scheduled_after_failure": false } }
```

`review_queue` carries the same point with `priority: 3`,
`reason: "due in 6 days; retrievability 100%."`, `evidence_source: "mastery_path"`.
The next adaptive objective (§20) and the next review timing (§21) are distinct
values and are presented as such. No scheduler, table, or schedule was added by
hand; duplicate submission created no second schedule.

---

## 22. Reload persistence

- `/adaptive` read the graded attempt ("Attempts recorded: 1") on first load and
  after `page.reload()`.
- The path map, practice overview, adaptive recommendation and review queue all
  re-read the same persisted values after reload.
- The completed interaction was not recreated: a repeat submission replayed the
  stored result rather than re-grading.

---

## 23. Pending-interaction and duplicate-submission safety

Covered by existing suites (re-run green): `test_tutor_practice.py`,
`test_tutor_practice_conflict.py`, `test_tutor_practice_resolution.py`,
`test_assessment_submission_ordering.py`, `test_mastery_state_integrity.py`.
Behaviour confirmed in the journey: `replayed: true` on duplicate, no duplicate
attempt/evidence/review, and no re-grading after finalisation.

---

## 24. Two-learner isolation (no public registration)

Both accounts were provisioned through the existing test-only helper
(`deeptutor.services.auth.add_user`, `role="user"`, `preset="standard"`) inside
the isolated `DEEPTUTOR_HOME=.tmp-440-home`. Public registration stayed disabled.

| | Learner A | Learner B |
| --- | --- | --- |
| Username | `e2e_440_learner_z` | `e2e_440_learner_b` |
| Server id | `u_15d463cc62d4452cb9d0d309f9978dbd` | `u_9e4a5bd126ce484da8b41cd6bd5d5241` |
| Role | `user` | `user` |

Observed denials (independent BrowserContexts, independent cookies):

| Probe | Result |
| --- | --- |
| B reads A's course | 404 "Course not found." |
| B reads A's path map | 200 empty shell — `total: 0`, `modules: []` |
| B starts A's objective | 404 |
| B answers A's session | 404 "That practice session was not found." |
| B lists practice items | body contains neither A's item id nor its prompt |
| B's own surfaces | 200 (so denials are ownership, not blanket denial) |

No denial leaked private data, and after B's attempts A's `quiz_attempts`,
`mastery_levels` and `learning_evidence` were byte-identical to the snapshot
taken before. Signing A out left B authenticated as `e2e_440_learner_b`.

---

## 25. Responsive and locale acceptance (real screenshots, inspected)

| Scenario | Result |
| --- | --- |
| Desktop 1440 (en) | concept map, node selection, start practice, panel, answer + feedback, mastery, adaptive + SRS — all exercised |
| Mobile 390 (en) | node inside viewport (`x ≥ 0`, `x + w ≤ 391`), no horizontal overflow, practice panel and `practice-submit` within viewport, answer submitted, feedback rendered |
| Persian `fa-IR` | `<html lang="fa-IR" dir="rtl">`, RTL layout, node labels aligned, panel and submit inside the viewport, no raw `visual.*` keys |
| German `de-AT` | `<html lang="de-AT" dir="ltr">`, longer labels wrapped without breaking controls, panel and submit inside the viewport, no raw keys |

Evidence: `docs-for-user/e2e-evidence/phase-4-40/`

```
kb-created.png                     cf-sources.png
cf-created.png                     cf-review-before-extract.png
cf-after-structure.png             cf-after-lessons.png
published.png                      enrolled.png
desktop-1440-concept-map.png       desktop-1440-guided-practice.png
desktop-1440-mastery-after-grading.png
desktop-1440-adaptive-after-grading.png
mobile-390-en-concept-map.png      mobile-390-en-guided-practice.png
mobile-390-en-feedback.png
desktop-1440-fa-IR-concept-map.png desktop-1440-fa-IR-guided-practice.png
desktop-1440-de-AT-concept-map.png desktop-1440-de-AT-guided-practice.png
```

Two locale defects were fixed in the harness, not the product: the practice and
submit controls are translated, so English-text locators could never match in
`fa-IR`/`de-AT` (now addressed by test id), and the grading response URL carries
two path segments (`sessions/{pathId}/{sessionId}/answer`).

---

## 26. Commands and results

### Live journey (authoritative acceptance run)

```
cd web
E2E_LIVE_API=http://127.0.0.1:8331 E2E_LIVE_WEB=http://127.0.0.1:3331 \
E2E_AUTH_LEARNER=e2e_440_learner_z E2E_AUTH_LEARNER_B=e2e_440_learner_b \
E2E_AUTH_PASSWORD='TestPass123!' \
npx playwright test --project=live-e2e tests/e2e-live/source-to-course-adaptive.live.ts
```

Result: **14 passed, exit 0, 4.2 min**, one worker, fresh isolated data.
S1 3.5s · S2 16.0s · S3 18.4s · S4 34.4s · S5 53.3s · S6 24.2s · S7 18.3s ·
S8 8.9s · S9 5.0s · S10 8.7s · S11 17.9s · S12 14.4s · S13 8.7s · S14 22.4s.
(Test count 14 = stage count 14.)

### Backend (focused suites)

```
.venv/Scripts/python.exe -m pytest -q \
  deeptutor/learning/tests/test_tutor_objective_mapping.py test_tutor.py test_tutor_visual.py \
  test_grading.py test_policy.py test_practice.py test_practice_api.py test_practice_authoring.py \
  test_adaptive_recommendations.py test_mastery_state_integrity.py test_scheduler.py test_storage.py \
  test_assessment.py test_assessment_submission_ordering.py test_guided_mastery_updates.py \
  test_course_factory.py test_course_factory_evidence.py \
  tests/multi_user/test_tutor_practice.py test_tutor_practice_conflict.py \
  test_tutor_practice_resolution.py test_adaptive_practice.py
```

`516 passed, 1 warning in 74.57s`, exit 0.

### Frontend

| Command | Result |
| --- | --- |
| `npm run typecheck` | exit 0 |
| `npx eslint` on the 5 touched files | exit 0, no warnings |
| `npx vitest run tests/tutor-visual-contract.spec.tsx` | 7 passed |
| vitest `interactive-visual`, `guided-practice-panel`, `tutor-visual-contract` | 43 passed |
| `npm run build` | exit 0, routes prerendered incl. `/tutor`, `/adaptive` |

---

## 27. New versus inherited failures

**New, and fixed in this phase:** two ESLint errors from a local variable named
`module` and literal JSX text in the new fallback; a wrong S9 assertion
(objective sentence vs concept name); three S12 assertion errors caused by
assuming a learner-global recommendation is per-path; S14 locale/URL locator
defects (see §25).

**Inherited, unchanged, not addressed here:**
- `tests/multi_user/test_tutor_security.py -k resolve_evidence`: 6 failures on
  the untouched HEAD `tutor.py`, 4 with this phase's change — i.e. the failures
  pre-date this phase (fixture-level), and the change does not add any. Verified
  by running the suite with and without the edit; the router file was restored
  byte-identical afterwards and the change re-applied.
- Existing i18n parity/audit debt in other locales (not suppressed; this phase
  added no new literal UI text and no new warnings).
- Node 24 / Next.js test-harness limitation: not re-encountered in the suites
  run here, because the affected assertions are exercised through the live
  browser instead. Reported as **NOT VERIFIED** at the framework-harness level.

---

## 28. Remaining product gaps (not addressed, out of scope)

- `/learning/mastery/[pathId]` is feature-locked for this account ("Your account
  doesn't have an LLM model assigned yet"); the working learner-facing surfaces
  are `/adaptive` and the Visual Tutor. The gate decision itself is verified
  through the canonical API (§20).
- `/api/adaptive/next` rotates `presented` recommendations across a learner's
  paths (documented in §20). It is reasonable policy behaviour but makes
  "the" global recommendation unstable for learners with several paths.
- The Phase 4.39 report text should be read as superseded by §2 of this report.

---

## 29. Per-task verdicts

| Task | Verdict | Basis |
| --- | --- | --- |
| 0 Baseline + 4.39 audit | PASS | §1, §2 |
| 1 Objective→concept mapping | PASS | fail-closed helper + 41 new tests (§3) |
| 2 VisualSpec contract | PASS | §5, genuine-response fixture |
| 3 Renderer diagnosis | PASS | §6 — harness error; one honesty defect found |
| 4 Smallest fix | PASS | §7 |
| 5 Browser rendering | PASS | §10–12, screenshots |
| 6 Practice availability + Start | PASS | §12–13 |
| 7 Guided Practice via UI | PASS | §13 |
| 8 Explicit submission | PASS | §17 |
| 9 Canonical mastery | PASS | §19 |
| 10 Post-grading adaptive | PASS | §20 (path-scoped + page) |
| 11 SRS | PASS | §21 — real review scheduled |
| 12 Live E2E reuse | PASS | 14/14, exit 0 |
| 13 Two-learner isolation | PASS | §24 |
| 14 Unit/contract tests | PASS | §9, §26 |
| 15 Responsive + locales | PASS | §25 |
| 16 Regression gates | PASS | typecheck, lint, vitest, `npm run build`, 516 backend tests, 14/14 journey, 4/4 `authentication.live.ts`, 10/10 `tutor-practice.live.ts`; Node 24 harness NOT VERIFIED (§26.1) |
| 17 Scope control | PASS | §8 — two tracked edits only |

### Verification layers (kept distinct)

| Layer | State |
| --- | --- |
| Backend context response | verified |
| Backend VisualSpec | verified |
| Frontend node rendering | verified in browser |
| Node selection | verified with real clicks |
| Practice availability | verified |
| Guided Practice started via UI | verified |
| Answer submitted via UI | verified |
| Grading persisted | verified (store + reload) |
| Mastery updated | verified (0.5, policy-derived) |
| Adaptive result after grading | verified (path-scoped + page) |
| SRS result after grading | verified (scheduled, persisted) |
| Survived reload | verified |

---

## 30. Final Git / worktree status

- Branch: `feat/phase-4.19-visual-tutor-foundation`
- HEAD: `159ca107d29c826783a3c9a8a64b9862471c1bdf` (unchanged)
- Staged: **0**
- Committed / pushed: **nothing**
- Tracked files modified by this phase: 2 (`deeptutor/api/routers/tutor.py`,
  `web/components/tutor/VisualRenderer.tsx`)
- Test-harness files edited by this phase: 2
  (`tests/e2e_fixtures/tutor_multi_element_fixture.py` now has its seeded
  accounts accept the adult declaration through the product call;
  `web/tests/e2e-live/authentication.live.ts` no longer treats the logout
  redirect abort as a failure). Both live in untracked paths, so they are not
  part of the tracked-modified count.
- New files from this phase: 3 (`deeptutor/learning/tests/test_tutor_objective_mapping.py`,
  `web/tests/tutor-visual-contract.spec.tsx`,
  `web/tests/e2e-live/source-to-course-adaptive.live.ts`) plus this report
- Pre-existing modified/untracked work: preserved
- Runtime artifacts (isolated): `.tmp-440-home/`, `.tmp-440-*.log`,
  `web/.tmp-440-probe*.mjs` — left in place, nothing deleted

### §26.1 Remaining gate results

Both remaining suites were made to run to completion. Three harness/environment
defects blocked them, and each was repaired at its cause; no assertion was
weakened and no acceptance criterion was relaxed.

**`authentication.live.ts` — 4/4 passed, exit 0 (17.8 s).**

| Journey | Result |
| --- | --- |
| A: login stores and sends the cookie | PASS |
| B: invalid credentials error + retry | PASS |
| C: logout invalidates the session | PASS |
| D: two learners have independent sessions | PASS |

Two independent causes had to be removed:

1. **Missing fixture account.** Journey D signs in as `E2E_AUTH_ADMIN`, which
defaults to `e2e_434_admin`. That account did not exist in `.tmp-440-home`, so the
second `waitForURL` in D timed out. Provisioned through the product's own
`add_user(..., role="admin")`.
2. **Redirect race in C.** Redirecting an unauthenticated `/chat` to `/login`
aborts the in-flight document request, surfacing as
`page.goto: net::ERR_ABORTED` — an intermittent failure, not a session bug. The
journey now tolerates exactly that abort and still asserts a hard outcome: the
browser must land on `/login` and `/api/auth/status` must report
`authenticated: false`.

**`tutor-practice.live.ts` — 10/10 passed (43.5 s in the combined run).**

| Journey | Result |
| --- | --- |
| A: concept map → practice → correct answer server-confirmed | PASS |
| A2: incorrect answer shows the committed correct answer | PASS |
| B: process-flow step resolves the authoritative step | PASS |
| C: comparison entity resolves or fails closed | PASS |
| D: browsing/opening practice mutates no learning state | PASS |
| E: learner B cannot read or grade learner A's practice | PASS |
| F: duplicate and conflicting submissions keep one immutable result | PASS |
| 390 + fa-IR RTL practice journey | PASS |
| desktop de-AT practice journey | PASS |

Two causes had to be removed here as well:

1. **Split interpreter for the fixture.** The suite shells out to
`process.env.PYTHON` and the fixture imports `bcrypt`, which the project `.venv`
does not have, while system Python has `bcrypt` but not the test stack. Running
with `PYTHON=<.venv>/Scripts/python.exe` plus the system site-packages on
`PYTHONPATH` gives one interpreter with both, and the seed then succeeds with
non-empty retrieved evidence. A relative `DEEPTUTOR_HOME` also resolved against
the fixture's own `cwd` and quietly created a second home; the suite now gets an
absolute path.
2. **The adults-only gate (a real product behaviour).** This deployment runs
`DEEPTUTOR_PRODUCT_AUDIENCE=adults_only`, so `/api/adaptive/dashboard` correctly
returned `403 audienceAgeDeclarationRequired` for the fixture's accounts, which
had never accepted the declaration — the objective card could never render. The
fixture now records acceptance through the product's own
`audience_acceptance.record_acceptance` for each seeded account when the policy
in force is `adults_only`. This is the same statement a browser session makes,
not a bypass; the 403 was the product working as designed against an incomplete
fixture.

**`npm run build`** — exit 0. The production build compiled and prerendered every
route, including `/tutor` and `/adaptive`, and reported the middleware proxy
without errors:

```
├ ○ /tutor
└ ○ /whisper
ƒ  Proxy (Middleware)
BUILD_EXIT=0
```
