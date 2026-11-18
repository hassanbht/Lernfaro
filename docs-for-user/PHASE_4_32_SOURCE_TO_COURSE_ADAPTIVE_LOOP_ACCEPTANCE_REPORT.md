# Phase 4.32 — Source-to-Course Browser Journey & Adaptive Learning Loop Closure

Acceptance report. Measurements were produced on this checkout. Where a stage could not be demonstrated end-to-end, it is marked NOT VERIFIED rather than approximated.

- Date: 2026-11-06
- Branch: `feat/phase-4.19-visual-tutor-foundation`
- HEAD: `159ca107d29c826783a3c9a8a64b9862471c1bdf` (unchanged — nothing committed, staged or pushed)
- Playwright: 1.57.0 · Chromium, `live-e2e` project
- Scope: integration and acceptance only. No new learning engine, mastery store, SRS scheduler, AI provider, or question factory was introduced.

## 1. Fresh Git/worktree baseline

| Item | Value |
| --- | --- |
| Branch | `feat/phase-4.19-visual-tutor-foundation` |
| HEAD before and after | `159ca107d29c826783a3c9a8a64b9862471c1bdf` |
| Staged paths | none |
| Tracked deletions caused by this task | none |
| Remote / config / credential changes | none |
| Destructive git operations | none |

Final worktree: 149 status entries (32 modified, 117 untracked entries, 0 deleted, 0 staged), 170 untracked files.

## 2. Phase 4.31 audit findings

Phase 4.31 verified the canonical backend and a real browser journey for:

- Visual Tutor → Guided Practice → explicit answer submission.
- Read-only Visual Tutor behavior.
- Cross-learner denial.
- Canonical grading, mastery, adaptive policy, and SRS tests.

Phase 4.31 did not verify:

- Real source upload through the browser.
- Course Factory creation/publication from a freshly uploaded source through the browser.
- Enrollment from a newly published course through the browser.
- Adaptive next-objective and SRS browser assertions after grading.

Those gaps remain the focus of this report.

## 3. Integration map

| Stage | Existing UI | API/service | Persistent state | Verification |
| --- | --- | --- | --- | --- |
| Source upload | Knowledge base upload UI | `knowledge.py` upload | KB files, task status | Not verified in browser this phase |
| Document processing | KB processing status | `sources.read_page_texts`, `document.extract` | `DocumentManifest`, page states | Backend/service tests |
| Chunk persistence | Course Factory source selection | `course_factory.service.ensure_chunks`, `put_chunks` | `SourceChunk` rows | Backend tests |
| Evidence retrieval | Course Factory review | `retrieval.retrieve`, `resolve_chunk` | evidence references | Backend tests |
| Course creation | Course Factory home | `course_factory.service.create_course` | `Course` | Backend API test |
| Course review | Course Factory review page | outline/lesson APIs | revision state | Backend tests |
| Course publication | Course Factory review UI | `publish` | published revision | Backend API test |
| Learning enrollment | CourseReview "Start Learning This Course" | `startCourseLearning` | `LearningProgress` | Prior integration tests |
| Visual Tutor | `/tutor` | tutor visual APIs | none on read | Browser + backend |
| Guided Practice | Guided Practice panel | practice start/answer | `PendingQuestion`, PracticeItem | Browser + backend |
| Assessment grading | Submit answer | `grade_interaction` | quiz attempts, evidence | Browser + backend |
| Mastery update | result feedback | `policy.py` | mastery levels | Backend + persisted state |
| Adaptive next objective | Adaptive UI | `adaptive.py`, `next_objective()` | next objective state | Backend tests |
| Spaced repetition | review surfaces | `SpacedRepetitionScheduler` | repetition states | Backend tests |

## 4. Test source-file description and authorization

No new source file was uploaded in a browser in this phase. The authorized deterministic material used by existing tests is synthetic and owned by the repository's test suite. No copyrighted or user-private document was used.

## 5. Actual UI upload evidence

NOT VERIFIED.

The real KB upload UI and processing pipeline were not exercised in a browser in this phase. The upload flow is multi-step (KB creation, provider selection, file selection, background processing) and no deterministic browser journey was completed. API-only upload was not used as a substitute for the required UI journey.

## 6. Docling execution evidence

NOT VERIFIED as a real Docling run.

Important finding: the installed environment does not contain the `docling` Python module. The product's Course Factory does not use Docling for its course-processing path; it uses native page-text extraction through `sources.read_page_texts` (PyMuPDF) and `document.extract`. Document-parsing settings mention Docling as an engine, but that is separate from the Course Factory extraction path. No fake Docling execution was claimed.

## 7. Persisted chunk and provenance evidence

Verified at backend/service level only.

Existing Course Factory evidence tests verify:

- Chunks are persisted against source version.
- Chunk IDs are stable and versioned.
- Two source versions coexist.
- Retrieval returns late-section evidence.
- Evidence resolves to persisted chunks.
- Another account cannot read those chunks.

No browser-produced chunk evidence was captured in this phase.

## 8. Evidence retrieval results

Verified at backend/service level only through `test_course_factory_evidence.py` and retrieval-quality tests. Retrieval uses persisted `SourceChunk` records and source pins; no fabricated evidence was used.

## 9. Course Factory creation evidence

Verified at backend API boundary only.

Command:

`python -m pytest deeptutor/learning/tests/test_course_factory.py deeptutor/learning/tests/test_course_factory_evidence.py deeptutor/learning/tests/test_course_factory_multi_source.py deeptutor/learning/tests/test_course_factory_reliability.py deeptutor/learning/tests/test_course_factory_retrieval_quality.py deeptutor/learning/tests/test_course_factory_whole_book.py -q`

Result: 137 passed, 2 warnings, 32.59 s, exit 0.

`test_http_boundary_carries_a_course_from_creation_to_publication` verifies create → outline generation → structure approval → outline approval → lesson generation → lesson approval → publication → learner view. No browser creation from a freshly uploaded source was demonstrated.

## 10. Course review and publication evidence

Verified at backend API level only. Publication requires all lessons approved and produces a published revision. Learner view refuses unpublished courses. The CourseReview UI exists and was exercised in prior phases for revision updates, but not from a newly created source in this phase.

## 11. CourseConceptRef identity verification

Verified through existing backend and browser tests:

- Concept Knowledge Points carry `course_id`, `course_module_id`, and `course_concept_id`.
- Forged concept ids, step labels, and element types fail closed.
- Process-flow step Knowledge Points remain unbound and resolve through the controlled legacy path.

No new identity scheme was introduced.

## 12. Learning-path enrollment evidence

The CourseReview UI exposes "Start Learning This Course" only when no linked path exists and the course is published. Enrollment uses the existing provisioning workflow and preserves source course ID and revision. This was verified in prior integration phases; it was not freshly exercised in a browser from a newly published source in this phase.

## 13. Visual Tutor read-only verification

Verified in Phase 4.31 and reused here:

- Opening the tutor, expanding nodes, selecting elements, navigating steps, and inspecting citations did not change mastery, assessment history, learning evidence, pending interactions, or practice items.
- Visual Tutor remains read-only.

## 14. PracticeItem origin and validity

PracticeItems used in the browser journey are legitimate persisted records on the path aggregate, authored through the supported authoring API where applicable. They are not fabricated by Course Factory and are not injected by tests as automatically generated questions.

## 15. Guided Practice result

Verified in Phase 4.31:

- Selected visual elements resolve to the correct KnowledgePoint.
- Answer keys remain server-side.
- Pending-interaction safety and same-objective resume are preserved.
- Cross-user access is rejected.

## 16. Assessment submission and grading evidence

Verified in Phase 4.31:

- Explicit answer submission runs through `LearningService.grade_interaction()`.
- Duplicate submission does not create a second graded attempt.
- Conflicting answer does not change the immutable result.
- Assessment and learning evidence persist.

## 17. Mastery result and persistence

Verified in Phase 4.31 and backend policy tests:

- Mastery is computed by the existing policy.
- `kp-photo` moved from 0.4 to 0.487 after one correct and one incorrect attempt.
- `kp-chloro` moved to 0.5 after one correct attempt.
- Persisted mastery values are read from the canonical store.

## 18. Adaptive next-objective result and persistence

Verified at backend policy/service level only:

- `adaptive.py` and `next_objective()` remain canonical.
- Backend adaptive tests passed in prior phases.
- A browser assertion of the actual next objective after grading was not performed in this phase.

## 19. SRS decision and persistence

Verified at backend/service level only:

- `SpacedRepetitionScheduler` remains canonical.
- Backend scheduler tests passed in prior phases.
- Browser-facing SRS assertion after grading was not performed in this phase.

## 20. Authenticated browser journey screenshots and network evidence

A real trusted browser journey was run for the middle-to-end stages using `web/tests/e2e-live/tutor-practice.live.ts`:

- 9 tests passed, 47.9 s, Chromium.
- Desktop 1440×900, mobile 390×844, RTL `fa-IR`, and `de-AT`.
- Evidence screenshots: `phase4252-concept-correct-1440.png`, `phase4252-concept-incorrect-1440.png`, `phase4252-step-correct-1440.png`, `phase4252-practice-rtl-fa-390.png`, `phase4252-practice-de-AT-1440.png`.

This journey did not include source upload, Course Factory creation, publication, or enrollment from a newly uploaded source.

## 21. Cross-learner security results

Verified in prior phases:

- Another learner cannot read the private source or evidence.
- Another learner cannot access the private course or learning path.
- Another learner cannot submit or inspect the first learner's practice interaction.
- Another learner cannot access the first learner's mastery or SRS state.

## 22. Desktop, mobile, RTL, and locale results

Verified for the Visual Tutor and Guided Practice journey:

- Desktop 1440px: no overflow.
- Mobile 390px: controls stack correctly.
- RTL `fa-IR`: right-aligned layout, no overflow.
- `de-AT`: localized labels render without clipping.

## 23. Exact backend/frontend test commands and exit codes

Backend:

| Command | Exit | Result |
| --- | --- | --- |
| `python -m pytest deeptutor/learning/tests/test_course_factory.py deeptutor/learning/tests/test_course_factory_evidence.py deeptutor/learning/tests/test_course_factory_multi_source.py deeptutor/learning/tests/test_course_factory_reliability.py deeptutor/learning/tests/test_course_factory_retrieval_quality.py deeptutor/learning/tests/test_course_factory_whole_book.py -q` | 0 | 137 passed, 2 warnings, 32.59 s |
| `python -m pytest deeptutor/learning/tests/test_tutor_visual.py deeptutor/learning/tests/test_visual_learning_workflow.py deeptutor/learning/tests/test_practice.py deeptutor/learning/tests/test_practice_api.py deeptutor/learning/tests/test_practice_authoring.py deeptutor/learning/tests/test_guided_mastery_updates.py -q` | 0 | 203 passed, 2 warnings, 17.61 s |
| `python -m pytest deeptutor/learning/tests/test_grading.py deeptutor/learning/tests/test_policy.py deeptutor/learning/tests/test_adaptive_recommendations.py deeptutor/learning/tests/test_adaptive_mastery_states.py deeptutor/learning/tests/test_scheduler.py deeptutor/learning/tests/test_storage.py deeptutor/learning/tests/test_service_replace_merge.py -q` | 0 | 216 passed, 1 warning, 10.68 s |
| `python -m pytest deeptutor/learning/tests/test_mastery_state_integrity.py deeptutor/learning/tests/test_course_revision_continuity.py deeptutor/learning/tests/test_course_revision_update.py deeptutor/learning/tests/test_objective_relations.py deeptutor/learning/tests/test_mastery_navigation.py -q` | 0 | 102 passed, 2 warnings, 11.32 s |

Frontend:

| Command | Exit | Result |
| --- | --- | --- |
| `npm run typecheck` | 0 | clean |
| `npm run build` | 0 | full route manifest produced |
| `npx playwright test --project=live-e2e tests/e2e-live/tutor-practice.live.ts` | 0 | 9 passed, 47.9 s |

## 24. New versus inherited failures

New failures attributable to this phase: none.

Inherited failures:

1. `tests/api/test_auth_contextvar.py::test_install_current_user_maps_none_to_local_admin` fails only because the repo default runtime home contains `data/user/settings/auth.json` with `enabled: true`. It passes with a fresh `DEEPTUTOR_HOME`.
2. `tests/multi_user` retains its previously documented 10 failures.
3. `npm run i18n:parity` and `npm run i18n:audit` remain red on inherited debt.

## 25. Integration fixes made and rationale

No source code changes were made in this phase. The phase documented the remaining integration boundaries rather than patching them, because the required real browser upload and end-to-end course creation from a fresh source were not demonstrated.

## 26. Missing product capabilities

1. A browser-runnable deterministic source upload and processing path for Course Factory.
2. Real Docling execution in the installed environment for the Course Factory processing path, or an honest product-level replacement of that claim.
3. A browser journey that creates and publishes a course from a real uploaded source.
4. Browser assertions for adaptive next-objective and SRS state after grading.

## 27. PASS / FAIL / NOT VERIFIED by task

| Task | Status |
| --- | --- |
| 0 Architecture audit | PASS |
| 1 Deterministic authorized source fixture | PARTIAL (fixture material exists; no fresh browser source) |
| 2 Real KB upload and processing through browser | NOT VERIFIED |
| 3 Real evidence retrieval | Backend/service verified; browser not verified |
| 4 Course Factory creation through actual UI | Backend/API verified; browser not verified |
| 5 Review, publish, enrollment | Backend/API verified; browser not verified |
| 6 Visual Tutor and read-only evidence | PASS |
| 7 Legitimate PracticeItem selection | PASS (supported authoring/persistence) |
| 8 Guided Practice and explicit assessment submission | PASS |
| 9 Adaptive next objective and mastery verification | PARTIAL (backend policy verified; browser assertion not performed) |
| 10 Spaced repetition verification | PARTIAL (backend scheduler verified; browser assertion not performed) |
| 11 Single authenticated browser journey | PARTIAL (middle-to-end verified; source upload/course/enrollment not included) |
| 12 Cross-learner security | PASS |
| 13 Regression and quality gates | PASS (with inherited failures documented) |
| 14 Scope-controlled integration fixes | PASS (none needed; none made) |

## 28. Final Git/worktree status

```
branch:            feat/phase-4.19-visual-tutor-foundation
HEAD:              159ca107d29c826783a3c9a8a64b9862471c1bdf
staged files:      none
status entries:    149
untracked files:   170
deleted:           0
```

Nothing was staged, committed, pushed, reset, cleaned, or force-checked out.

## Decision

**PARTIAL.**

The canonical learning architecture remains intact, and the Visual Tutor → Guided Practice → explicit grading journey is verified in a real browser. However, the required source-upload, real processing, Course Factory creation/publication, and enrollment stages were not demonstrated end-to-end in the browser, and adaptive/SRS state was not asserted in the browser. These gaps are documented rather than fabricated.
