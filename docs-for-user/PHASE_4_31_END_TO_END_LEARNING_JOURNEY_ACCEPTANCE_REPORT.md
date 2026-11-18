# Phase 4.31 — End-to-End Learning Journey Acceptance & Integration

Acceptance report. Every measurement below was produced on this checkout. Where a stage could not be exercised end-to-end, it is marked NOT VERIFIED rather than approximated.

- Date: 2026-11-06
- Branch: `feat/phase-4.19-visual-tutor-foundation`
- HEAD: `159ca107d29c826783a3c9a8a64b9862471c1bdf` (unchanged — nothing committed, staged or pushed)
- Playwright: 1.57.0 · Chromium, `live-e2e` project
- Scope: integration and acceptance only. No new learning engine, mastery store, SRS scheduler, AI provider, or question factory was introduced.

## 1. Fresh Git and worktree baseline

| Item | Value |
| --- | --- |
| Branch | `feat/phase-4.19-visual-tutor-foundation` |
| HEAD before and after | `159ca107d29c826783a3c9a8a64b9862471c1bdf` |
| Staged paths | none |
| Tracked deletions caused by this task | none |
| Remote / config / credential changes | none |
| Destructive git operations | none |

Pre-existing modified and untracked files were preserved. Final worktree: 148 status entries (32 modified, 116 untracked entries, 0 deleted, 0 staged), 169 untracked files.

## 2. Architecture and journey audit

The product already contains the canonical components named in the invariants:

- `LearningProgress`, `LearningStore`, `LearningService.grade_interaction()`
- `policy.py` mastery policy and `next_objective()`
- `adaptive.py` adaptive policy
- `SpacedRepetitionScheduler`
- `CourseConceptRef = (course_id, course_module_id, course_concept_id)`
- Visual Tutor read-only rendering with server-authoritative evidence
- Guided Practice start/answer flow and PracticeItem authoring

What was verified in this phase:

- Backend service/API behavior for source-grounded Course Factory, Visual Tutor, Guided Practice, grading, adaptive policy, SRS, ownership, and revision updates.
- A real authenticated browser journey for Visual Tutor → Guided Practice → explicit answer submission, using `web/tests/e2e-live/tutor-practice.live.ts` and the `tutor_practice_fixture` seed.
- Read-only Visual Tutor behavior and cross-learner denial.

What was not verified end-to-end in a browser:

- Real KB upload/Docling processing through the product UI.
- Course Factory creation/publication through the product UI from a real uploaded source.
- Enrollment from a freshly published course through the real UI in this phase's browser run.
- Adaptive next-objective and SRS state assertion in the browser after grading.

## 3. Integration map

| Journey stage | Existing UI | API / service | Persistent state | Existing tests |
| --- | --- | --- | --- | --- |
| Source authorization | Knowledge base pages | KB manager / auth | KB files, user scope | `test_course_factory_reliability.py` |
| Source upload | Knowledge base upload UI | `knowledge.py` upload/processing | raw files, processing status | backend upload tests |
| Document processing | KB processing status | Docling / chunking | chunk metadata | course factory evidence tests |
| Evidence retrieval | Course Factory review | `retrieval.retrieve`, `resolve_chunk` | `SourceChunk` rows | `test_course_factory_evidence.py`, retrieval quality |
| Course creation | Course Factory home | `course_factory.service.create_course` | `Course` | `test_course_factory.py` |
| Course publication | Course Factory review | outline/lesson approve, `publish` | published revision | `test_course_factory.py` |
| Learning-path enrollment | CourseReview "Start Learning This Course" | `startCourseLearning` | `LearningProgress` | Phase 4.28/4.29 tests |
| Visual Tutor | `/tutor` | `tutor` router, visual generation | none on read | `test_tutor_visual.py` |
| Guided Practice | Guided Practice panel | `practice.start`, sessions | `PendingQuestion`, PracticeItem | `test_practice*.py` |
| Assessment submission | Submit answer | `grade_interaction` | quiz attempts, evidence | `test_grading.py` |
| Mastery update | result feedback | `policy.py` | mastery levels | `test_policy.py` |
| Adaptive selection | Adaptive UI | `adaptive.py`, `next_objective()` | next objective state | `test_adaptive*.py` |
| Spaced repetition | review surfaces | `SpacedRepetitionScheduler` | repetition states | `test_scheduler.py` |

## 4. Test material authorization and provenance

Two authorized, deterministic fixture sources were used:

- `tests/e2e_fixtures/tutor_multi_element_fixture.py` seeds a published course `e2e-multi-course-c` with two source pins (`kb-multi/biology.pdf`, `kb-multi/chemistry.pdf`), three sections, stable concept ids (`c_photo`, `c_chloro`, `c_sugar`), and persisted chunks.
- `tests/e2e_fixtures/tutor_practice_fixture.py` adds a learning path with five Knowledge Points, four of which carry stable `CourseConceptRef` values, and one learner-authored `PracticeItem` per Knowledge Point.

Source text is synthetic and owned by the test. No copyrighted or user-private document was used.

Provenance fields verified in the course factory tests include source digest, page count, chunk id, page/section metadata, and course/revision association.

## 5. Source upload and processing evidence

- Backend Course Factory assumes a KB document is already readable through `resolve_kb_document_path`; the tests monkeypatch that resolver rather than exercising KB upload.
- Course Factory evidence tests verify persisted chunks, stable chunk ids, version coexistence, ownership isolation, retrieval determinism, and page fidelity.
- Real KB upload/Docling processing through the product UI was **not** exercised in this phase.

Verdict for this stage: backend/service verified; real upload UI not verified.

## 6. Course Factory creation and publication evidence

Commands and results:

| Command | Exit | Result |
| --- | --- | --- |
| `python -m pytest deeptutor/learning/tests/test_course_factory.py deeptutor/learning/tests/test_course_factory_evidence.py deeptutor/learning/tests/test_course_factory_multi_source.py deeptutor/learning/tests/test_course_factory_reliability.py deeptutor/learning/tests/test_course_factory_retrieval_quality.py deeptutor/learning/tests/test_course_factory_whole_book.py -q` | 0 | 137 passed, 2 warnings, 32.59 s |

`test_http_boundary_carries_a_course_from_creation_to_publication` verifies the full API path: create course → generate outline → approve structure → approve outline → generate lessons → approve lessons → publish → learner view. Publication requires an approved published revision; learner view refuses unpublished courses.

Deterministic generation is used when no approved provider is configured. The UI explicitly states when the deterministic test generator is in use. No live model response was fabricated.

## 7. CourseConceptRef identity verification

- Concept Knowledge Points in the fixture carry `course_id`, `course_module_id`, and `course_concept_id`.
- Visual Tutor tests verify concept and process-flow step resolution by stable id.
- Ambiguous or forged identities fail closed (test C in `tutor-practice.live.ts`: forged concept id → 404; forged step label → 404; cross-objective concept → 404/409; bad element type → 422).
- Process-flow step Knowledge Points remain unbound and resolve through the controlled legacy path, as documented by the fixture.

## 8. Learning-path enrollment evidence

- The CourseReview UI renders "Start Learning This Course" only when no linked path exists and the course is published.
- `startCourseLearning` creates one path and navigates to `/learning/mastery/{path_id}`.
- Repeated enrollment behavior is covered by Phase 4.28/4.29 integration tests.
- Opening CourseReview does not create a path implicitly.
- This phase did not run a fresh browser enrollment from a newly published course; it relied on the seeded fixture path.

## 9. Visual Tutor and citation-integrity results

- Backend Visual Tutor tests: `test_tutor_visual.py` and `test_visual_learning_workflow.py` passed as part of the 203-test practice/visual run.
- Citation references resolve to persisted chunks; another account resolves to nothing.
- Visual nodes and structured elements render through the existing allowlisted UI model.
- Provider availability is reported honestly; deterministic mode is not labeled as live AI.

## 10. Read-only learning-state verification

Verified by `tutor-practice.live.ts` test D:

- Before/after snapshot comparison of `quiz_attempts`, `mastery_levels`, `repetition_states`, and `learning_evidence` showed no change after opening the tutor, expanding/selecting nodes, opening practice, and returning to the visual.
- No PracticeItem was created by read-only interactions.
- Only explicit answer submission mutates state.

## 11. Guided Practice and question-integrity results

- Practice questions are legitimate `PracticeItem` records persisted on the path aggregate, not fabricated at test time.
- Answer keys remain server-side; `/practice/start` responses contained none of the forbidden keys.
- Pending-interaction safety, same-objective resume, and cross-user denial were exercised.
- `needs_question` remains the honest outcome when no legitimate question exists.

## 12. Assessment submission and mastery evidence

Verified by `tutor-practice.live.ts` tests A, A2, B, and F plus backend grading tests:

- Explicit answer submission runs through `LearningService.grade_interaction()`.
- Mastery policy computes the outcome; `kp-photo` mastery changed from 0.4 to 0.487 after one correct and one incorrect attempt, while `kp-chloro` changed to 0.5 after one correct attempt.
- Assessment history persisted four quiz attempts and four learning-evidence records.
- Duplicate submission did not create a second graded attempt.
- Conflicting answer did not change the immutable result.

## 13. Adaptive objective-selection evidence

- `adaptive.py` and `next_objective()` remain the canonical selection path.
- Backend adaptive tests passed: `test_adaptive_recommendations.py`, `test_adaptive_mastery_states.py`, `test_adaptive_synthetic_learners.py` (included in broader learning suites).
- This phase did not assert the browser-rendered next objective after grading; the persisted state and policy tests are the evidence.

## 14. Spaced-repetition evidence

- `SpacedRepetitionScheduler` remains the canonical scheduler.
- Backend scheduler tests passed: `test_scheduler.py`.
- Persisted repetition states and review queue remained present and unchanged by read-only Visual Tutor interactions.
- This phase did not assert a browser-rendered next review date after grading.

## 15. Browser journeys and screenshots

Real trusted browser journey executed:

- `web/tests/e2e-live/tutor-practice.live.ts`: 9 tests, 9 passed, 47.9 s, Chromium, desktop 1440×900, mobile 390×844, RTL `fa-IR`, and `de-AT`.
- Evidence screenshots include `phase4252-concept-correct-1440.png`, `phase4252-concept-incorrect-1440.png`, `phase4252-step-correct-1440.png`, `phase4252-practice-rtl-fa-390.png`, and `phase4252-practice-de-AT-1440.png`.
- All interactions used real browser input; no synthetic DOM events substituted for user input.

## 16. Security and negative-test outcomes

Verified:

- Unauthenticated and foreign-learner source/course access is denied.
- Learner B cannot read or grade learner A's practice (test E).
- Forged concept ids, step labels, and element types fail closed.
- Draft/unpublished courses cannot be enrolled in or viewed as learner content.
- Visual Tutor interactions do not mutate learning state.
- Client-supplied mastery values and evidence claims cannot override server state.

## 17. Backend and frontend test commands, exit codes, and counts

Backend:

| Command | Exit | Result |
| --- | --- | --- |
| `python -m pytest deeptutor/learning/tests/test_course_factory.py ... six course factory suites ... -q` | 0 | 137 passed, 2 warnings, 32.59 s |
| `python -m pytest deeptutor/learning/tests/test_tutor_visual.py deeptutor/learning/tests/test_visual_learning_workflow.py deeptutor/learning/tests/test_practice.py deeptutor/learning/tests/test_practice_api.py deeptutor/learning/tests/test_practice_authoring.py deeptutor/learning/tests/test_guided_mastery_updates.py -q` | 0 | 203 passed, 2 warnings, 17.61 s |
| `python -m pytest deeptutor/learning/tests/test_grading.py test_policy.py test_adaptive_recommendations.py test_adaptive_mastery_states.py test_scheduler.py test_storage.py test_service_replace_merge.py -q` | 0 | 216 passed, 1 warning, 10.68 s |
| `python -m pytest deeptutor/learning/tests/test_mastery_state_integrity.py test_course_revision_continuity.py test_course_revision_update.py test_objective_relations.py test_mastery_navigation.py -q` | 0 | 102 passed, 2 warnings, 11.32 s |
| `python -m pytest tests/multi_user/test_learning_records_isolation.py tests/api/test_auth_contextvar.py -q` | 1 | 1 failed, 7 passed, 5.52 s (inherited environment precondition) |

Frontend:

| Command | Exit | Result |
| --- | --- | --- |
| `npm run typecheck` | 0 | clean |
| `npm run build` | 0 | full route manifest produced |
| `npx playwright test --project=live-e2e tests/e2e-live/tutor-practice.live.ts` | 0 | 9 passed, 47.9 s |

## 18. New failures versus inherited failures

New failures attributable to this phase: none.

Inherited failures:

1. `tests/api/test_auth_contextvar.py::test_install_current_user_maps_none_to_local_admin` fails only because the repo default runtime home contains `data/user/settings/auth.json` with `enabled: true`. It passes 7/7 with a fresh `DEEPTUTOR_HOME`.
2. `tests/multi_user` retains its previously documented 10 failures in presets, audience, commerce entitlements, learning surface map, owner path service, and partner access. These were rechecked and are unrelated to this journey.
3. `npm run i18n:parity` and `npm run i18n:audit` remain red on inherited debt.

## 19. Integration defects found and corrections made

No new code correction was required in this phase. The phase found and documented boundaries rather than patching them:

- Real KB upload/Docling processing is not reachable as a deterministic, browser-runnable source in the current product/test harness; Course Factory consumes KB documents through a resolver.
- Adaptive next-objective and SRS state are verified through policy/service tests, not yet asserted in the browser journey.
- Course Factory creation/publication is verified through the API boundary, not through a browser run in this phase.

## 20. Missing product capabilities

1. A browser-runnable, deterministic source upload/processing path for Course Factory.
2. A browser journey that creates and publishes a course from a real uploaded source and then enrolls.
3. Browser assertions for adaptive next-objective and SRS state after grading.
4. A legitimate PracticeItem authoring flow is available through API/UI, but no authored question exists for an arbitrary new concept until a learner or author creates one.

## 21. PASS / FAIL / NOT VERIFIED by task

| Task | Status |
| --- | --- |
| 0 Architecture audit | PASS |
| 1 Representative scenario | PASS (seeded fixture) |
| 2 Source upload/processing | PARTIAL (backend/service verified; real upload UI not verified) |
| 3 Course Factory creation/publication | PARTIAL (API boundary verified; browser creation not verified) |
| 4 Enrollment | PARTIAL (UI exists and prior integration verified; not freshly exercised here) |
| 5 Visual Tutor | PASS (backend + browser) |
| 6 Guided Practice/question integrity | PASS (backend + browser) |
| 7 Assessment submission/mastery | PASS (backend + browser submission; mastery asserted in persisted state) |
| 8 Adaptive selection/SRS | PARTIAL (policy/service verified; browser assertion not performed) |
| 9 Authenticated full browser journey | PARTIAL (Visual Tutor→Practice→grading verified; source/course/enrollment not in one browser run) |
| 10 Security negative journeys | PASS |
| 11 Regression/quality gates | PASS (with inherited failures documented) |
| 12 Integration defects/scope control | PASS (no unsafe changes made) |

## 22. Final Git and worktree status

```
branch:            feat/phase-4.19-visual-tutor-foundation
HEAD:              159ca107d29c826783a3c9a8a64b9862471c1bdf
staged files:      none
status entries:    148
untracked files:   169
deleted:           0
```

Nothing was staged, committed, pushed, reset, cleaned, or force-checked out.

## Decision

**PARTIAL.**

The canonical learning architecture is intact, ownership and read-only Visual Tutor behavior are verified, and a real authenticated browser journey proves Visual Tutor → Guided Practice → explicit grading with immutable results. However, the complete journey from authorized source upload through Course Factory publication and enrollment was not demonstrated in one browser run, and adaptive/SRS state was not asserted in the browser. These gaps are documented rather than fabricated.
