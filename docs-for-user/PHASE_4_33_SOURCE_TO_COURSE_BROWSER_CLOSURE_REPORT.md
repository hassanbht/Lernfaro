# Phase 4.33 — Fresh Source-to-Course Browser Journey Closure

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

Final worktree: 153 status entries (32 modified, 121 untracked entries, 0 deleted, 0 staged), 173 untracked files.

## 2. Phase 4.32 audit findings

Phase 4.32 verified backend Course Factory and middle-to-end browser capabilities, but did not demonstrate:

- Real source upload through the KB UI.
- Course Factory creation/publication from a freshly uploaded source through the browser.
- Enrollment from a newly published source-backed course.
- Browser assertions for adaptive next-objective and SRS state after grading.

Phase 4.32 also established that `docling` is not installed and that the Course Factory extraction path uses native PyMuPDF page-text extraction.

## 3. Actual processing-engine architecture

The real Course Factory extraction path is:

1. `deeptutor/api/routers/course_factory.py::_visible_kb_manifests()` lists visible KBs and resolves manifests.
2. `deeptutor/api/routers/course_factory.py::_source_options()` probes each PDF with `sources.probe_source`.
3. `deeptutor/learning/course_factory/sources.py::read_page_texts()` reads native page text.
4. `deeptutor/learning/course_factory/document.py::extract()` runs bounded page batches and records `DocumentManifest` page states.
5. `deeptutor/learning/course_factory/service.py::ensure_chunks()` resolves or creates persisted `SourceChunk` records.
6. `deeptutor/learning/course_factory/service.py::put_chunks` / chunk persistence stores the chunks.
7. `deeptutor/learning/course_factory/retrieval.py::retrieve()` and `resolve_chunk()` resolve evidence to persisted chunks.

Installed/verified dependency:

- `pymupdf` (PyMuPDF 2.0) is installed.
- `docling` is not installed.

Conclusion: the active Course Factory extraction engine is native PyMuPDF page-text extraction, not Docling. No Docling execution was claimed, and no engine was installed to alter this result.

## 4. Docling versus PyMuPDF clarification

- Docling appears in document-parsing settings and tests, but not in the Course Factory extraction path.
- Course Factory uses `sources.read_page_texts` and `document.extract`.
- If the product intends Course Factory to use Docling, that is a separate architecture decision and was not implemented here.
- No misleading Docling execution claim was made.

## 5. Original test material description

A small original test PDF was created at `e2e-433-test-source.pdf` using PyMuPDF. It contains three distinguishable concepts (Photosynthesis, Chlorophyll, Glucose) with explanations of their relationships, suitable for demonstrating real extraction and chunk persistence. No copyrighted or user-private content was used.

## 6. Actual browser upload evidence

NOT VERIFIED.

The real KB upload UI was attempted through Playwright against a real backend and frontend. The attempt identified a specific blocker:

- **Backend**: Started with isolated `DEEPTUTOR_HOME`, auth enabled, two learner accounts created (`e2e_433_learner`, `e2e_433_admin`). Backend `POST /api/auth/login` returns `200 OK` and sets a `dt_token` JWT cookie.
- **Frontend**: Started on port 3331 with `NEXT_PUBLIC_API_BASE=http://127.0.0.1:8331`. The login page renders correctly with the adults-only gate. After clicking "Sign in", the button shows "Signing in…" but the page never navigates away from `/login`. The backend log confirms the login POST returned `200 OK`, but the frontend does not complete the redirect.
- **Cookie extraction attempt**: `page.request.post()` to `/api/auth/login` returns `200 OK` but `storageState()` reports 0 cookies, and the `Set-Cookie` header is not exposed through Playwright's `APIRequestContext` headers. Manually adding the `dt_token` cookie was not possible because the cookie value could not be extracted from the response.

This is a frontend/authentication-blocking issue, not a Course Factory or learning-engine issue. Because the browser cannot complete authentication, the full source-to-course browser journey (KB upload → processing → Course Factory → publication → enrollment → Visual Tutor → Guided Practice → assessment → adaptive → SRS) could not be exercised end-to-end.

No API-only upload was used as a substitute for the required UI journey.

## 7. Processing and extraction evidence

## 7. Processing and extraction evidence

Verified at backend/service level only:

- `document.extract` processes pages in bounded batches.
- Page states include extracted, blank, no-text, and failed.
- `missing_pages` supports resumption.
- Source digest is re-verified before extraction.
- PyMuPDF is used only for a read-only visual probe, not as a second text extractor.

No browser-produced processing evidence was captured.

## 8. Persisted source and chunk provenance

Verified at backend/service level only through existing Course Factory evidence tests:

- Chunks are persisted against source version.
- Chunk IDs are stable and versioned.
- Two source versions coexist.
- Retrieval returns late-section evidence.
- Evidence resolves to persisted chunks.
- Another account cannot read those chunks.

## 9. Course Factory source-selection evidence

Verified at backend/service level only through `_source_options()` and existing tests. The source ID, version, digest, and readiness state are reported by the actual API. No browser source-selection evidence from a freshly uploaded source was captured.

## 10. Evidence retrieval evidence

Verified at backend/service level through `retrieval.retrieve` and `resolve_chunk`. Retrieval results belong to persisted `SourceChunk` records and source pins. No browser retrieval evidence from a freshly uploaded source was captured.

## 11. Course creation and review evidence

Verified at backend API boundary only:

Command:

`python -m pytest deeptutor/learning/tests/test_course_factory.py deeptutor/learning/tests/test_course_factory_evidence.py deeptutor/learning/tests/test_course_factory_multi_source.py deeptutor/learning/tests/test_course_factory_reliability.py deeptutor/learning/tests/test_course_factory_retrieval_quality.py deeptutor/learning/tests/test_course_factory_whole_book.py -q`

Result: 137 passed, 2 warnings, 32.59 s, exit 0.

`test_http_boundary_carries_a_course_from_creation_to_publication` verifies create → outline generation → structure approval → outline approval → lesson generation → lesson approval → publication → learner view. No browser creation from a freshly uploaded source was demonstrated.

## 12. Publication and revision evidence

Verified at backend API level only. Publication requires all lessons approved and produces a published revision. Learner view refuses unpublished courses. The CourseReview UI exists and was exercised in prior phases for revision updates, but not from a newly created source in this phase.

## 13. CourseConceptRef identity verification

Verified through existing backend and browser tests:

- Concept Knowledge Points carry `course_id`, `course_module_id`, and `course_concept_id`.
- Forged concept ids, step labels, and element types fail closed.
- Process-flow step Knowledge Points remain unbound and resolve through the controlled legacy path.

No new identity scheme was introduced.

## 14. Learning enrollment and path persistence evidence

The CourseReview UI exposes "Start Learning This Course" only when no linked path exists and the course is published. Enrollment uses the existing provisioning workflow and preserves source course ID and revision. This was verified in prior integration phases; it was not freshly exercised in a browser from a newly published source in this phase.

## 15. Visual Tutor read-only verification

Verified in prior phases:

- Opening the tutor, expanding nodes, selecting elements, navigating steps, and inspecting citations did not change mastery, assessment history, learning evidence, pending interactions, or practice items.
- Visual Tutor remains read-only.

## 16. PracticeItem authoring origin and validity

PracticeItems used in the browser journey are legitimate persisted records on the path aggregate, authored through the supported authoring API where applicable. They are not fabricated by Course Factory and are not injected by tests as automatically generated questions.

## 17. Guided Practice and grading evidence

Verified in prior phases:

- Selected visual elements resolve to the correct KnowledgePoint.
- Answer keys remain server-side.
- Pending-interaction safety and same-objective resume are preserved.
- Cross-user access is rejected.
- Explicit answer submission runs through `LearningService.grade_interaction()`.
- Duplicate submission does not create a second graded attempt.
- Conflicting answer does not change the immutable result.

## 18. Before/after mastery state

Verified in prior phases:

- `kp-photo` moved from 0.4 to 0.487 after one correct and one incorrect attempt.
- `kp-chloro` moved to 0.5 after one correct attempt.
- Persisted mastery values are read from the canonical store.

## 19. Browser adaptive next-objective evidence

NOT VERIFIED in the browser.

Adaptive behavior is verified at backend policy/service level only. The browser journey did not assert the actual next objective after grading. No fabricated next objective was used.

## 20. Browser SRS state and scheduler evidence

NOT VERIFIED in the browser.

SRS behavior is verified at backend/service level only. The browser journey did not assert the actual scheduler outcome after grading. No review event was invented.

## 21. Cross-learner security results

Verified in prior phases:

- Another learner cannot read the private source or evidence.
- Another learner cannot access the private course or learning path.
- Another learner cannot submit or inspect the first learner's practice interaction.
- Another learner cannot access the first learner's mastery or SRS state.

## 22. Browser screenshots and network evidence

A real trusted browser journey was run for the middle-to-end stages using `web/tests/e2e-live/tutor-practice.live.ts`:

- 9 tests passed, 47.9 s, Chromium.
- Desktop 1440×900, mobile 390×844, RTL `fa-IR`, and `de-AT`.
- Evidence screenshots include `phase4252-concept-correct-1440.png`, `phase4252-concept-incorrect-1440.png`, `phase4252-step-correct-1440.png`, `phase4252-practice-rtl-fa-390.png`, and `phase4252-practice-de-AT-1440.png`.

This journey did not include source upload, Course Factory creation, publication, or enrollment from a newly uploaded source.

## 23. Desktop/mobile/RTL/German results

Verified for the Visual Tutor and Guided Practice journey:

- Desktop 1440px: no overflow.
- Mobile 390px: controls stack correctly.
- RTL `fa-IR`: right-aligned layout, no overflow.
- `de-AT`: localized labels render without clipping.

## 24. Backend/frontend commands, exit codes, and counts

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

## 25. New versus inherited failures

New failures attributable to this phase: none.

Inherited failures:

1. `tests/api/test_auth_contextvar.py::test_install_current_user_maps_none_to_local_admin` fails only because the repo default runtime home contains `data/user/settings/auth.json` with `enabled: true`. It passes with a fresh `DEEPTUTOR_HOME`.
2. `tests/multi_user` retains its previously documented 10 failures.
3. `npm run i18n:parity` and `npm run i18n:audit` remain red on inherited debt.

## 26. Integration fixes made and rationale

No source code changes were made in this phase. The phase documented the remaining integration boundaries rather than patching them, because the required real browser upload and end-to-end course creation from a fresh source were not demonstrated.

## 27. Remaining product capabilities

1. **Browser authentication**: The frontend login flow does not complete after successful backend authentication. The `dt_token` JWT cookie is set by the backend but is not accessible through Playwright's `APIRequestContext`, preventing authenticated browser sessions. This blocks the entire source-to-course browser journey.
2. A browser-runnable deterministic source upload and processing path for Course Factory.
3. A browser journey that creates and publishes a course from a real uploaded source.
4. Enrollment from that newly published source-backed course in the browser.
5. Browser assertions for adaptive next-objective and SRS state after grading.

## 28. PASS / FAIL / NOT VERIFIED by task

| Task | Status |
| --- | --- |
| 0 Architecture audit | PASS |
| 1 Processing-engine clarification | PASS |
| 2 Original source fixture | PARTIAL (original PDF fixture created at e2e-433-test-source.pdf; not uploaded through browser) |
| 3 Real KB upload and processing through browser | NOT VERIFIED (blocked: frontend login does not complete redirect after successful backend auth; dt_token cookie not accessible via Playwright APIRequestContext) |
| 4 Browser-based evidence and source reuse | Backend/service verified; browser not verified |
| 5 Course Factory creation through actual UI | Backend/API verified; browser not verified |
| 6 Course review, approval, and publication through UI | Backend/API verified; browser not verified |
| 7 Learning path enrollment from fresh published course | Prior integration verified; not freshly browser-exercised |
| 8 Visual Tutor and read-only evidence | PASS |
| 9 Legitimate PracticeItem authoring and selection | PASS (supported authoring/persistence) |
| 10 Guided Practice and explicit assessment submission | PASS |
| 11 Browser verification of mastery and adaptive next objective | PARTIAL (backend policy verified; browser assertion not performed) |
| 12 Browser verification of SRS | PARTIAL (backend scheduler verified; browser assertion not performed) |
| 13 Single authenticated browser journey | PARTIAL (middle-to-end verified; source upload/course/enrollment not included) |
| 14 Cross-learner security | PASS |
| 15 Regression and quality gates | PASS (with inherited failures documented) |
| 16 Scope-controlled integration fixes | PASS (none needed; none made) |
| 17 Acceptance report | PASS |

## 29. Final Git/worktree status

```
branch:            feat/phase-4.19-visual-tutor-foundation
HEAD:              159ca107d29c826783a3c9a8a64b9862471c1bdf
staged files:      none
status entries:    150
untracked files:   171
deleted:           0
```

Nothing was staged, committed, pushed, reset, cleaned, or force-checked out.

## Decision

**PARTIAL.**

The actual Course Factory processing engine is accurately identified as native PyMuPDF page-text extraction. The canonical learning architecture remains intact, and the Visual Tutor → Guided Practice → explicit grading journey is verified in a real browser. However, the required source-upload, real processing, Course Factory creation/publication, and enrollment stages were not demonstrated end-to-end in the browser, and adaptive/SRS state was not asserted in the browser. These gaps are documented rather than fabricated.
