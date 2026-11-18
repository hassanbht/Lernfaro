# Phase 4.36 — Fresh Source-to-Course Browser Journey & Adaptive Learning Integration

- Date: 2026-11-06
- Branch: `feat/phase-4.19-visual-tutor-foundation`
- HEAD: `159ca107d29c826783a3c9a8a64b9862471c1bdf` (unchanged)
- Scope: Authored `web/tests/e2e-live/source-to-course-adaptive.live.ts`; executed against
  real backend/frontend; verified processing pipeline via API; identified blockers.

## 1. Baseline
Repository path `D:\Project\DeepTutor-Product`, branch `feat/phase-4.19-visual-tutor-foundation`,
HEAD `159ca107d29c826783a3c9a8a64b9862471c1bdf`. No commits/staging. Pre-existing
worktree changes preserved.

## 2. Phase 4.34 authentication regression
- `authentication.live.ts`: 4 passed.
- `tutor-practice.live.ts`: 9 passed (prior).
- Typecheck clean; build succeeded.

## 3. Phase 4.35 audit findings
Boundary fix verified: `/api/auth`, `/api/auth/status`, `/api/auth/logout` exempt;
`/api/authentication/...`, `/api/authenticator/...`, `/api/auth-foo` not exempt.

## 4. Node/Next.js compatibility
Node v24.13.1; Next.js proxy test imports `proxy.ts` via `next/experimental/testing/server`,
which fails with `AsyncLocalStorage accessed in runtime where it is not available`.
Pure `proxy-policy` tests pass. Framework middleware integration test NOT VERIFIED in
this environment. No dependency changes made.

## 5. Actual source-processing architecture
KB upload registers document; Course Factory drives extraction lazily:
1. `POST /course-factory/courses` creates draft course.
2. `POST /courses/{id}/extract` (bounded batches) extracts pages via PyMuPDF.
3. `POST /courses/{id}/structure/detect` detects sections.
4. `POST /courses/{id}/chunks` persists chunks (`ensure_chunks`).
5. `POST /courses/{id}/outline/generate` generates outline from evidence.
6. `POST /courses/{id}/outline/approve`, lessons generate/approve, `POST /publish`.

Processing engine: PyMuPDF (`pymupdf` 2.0, MuPDF 1.28.5). Verified: 2-page PDF →
2 persisted chunks with stable IDs and extraction fingerprint.

## 6. PyMuPDF version
`pymupdf` 2.0 (MuPDF 1.28.5), verified via `pip show PyMuPDF` and `fitz`.

## 7. Original test PDF
Generated at runtime via Node (`syntheticPdf()` in the live test) using the proven
learning-live pattern. 2 pages, photosynthesis/chlorophyll/glucose content. Original,
no PII. PyMuPDF extracts 2 pages successfully.

## 8. Authenticated learner identity
`e2e_434_learner` / `u_c27bcd7efc6d4cf5b81470f3819e0afd`. Logged in via real UI;
`/api/auth/status` returns authenticated=true.

## 9. KB creation/upload evidence
**BLOCKER:** The KB creation modal (`CreateKbModal`) requires selecting an embedding
model for LlamaIndex/GraphRAG/LightRAG, but no embedding model is configured in this
environment (model-options endpoint returns empty). The Create button stays disabled.
Direct API creation with `embedding_model=""` succeeded (`account:kb:e2e436kb2`,
2-page PDF, status `ready`, page_count 2, indexing error only for vector search).
Course Factory extraction uses PyMuPDF page text directly and does not require the
vector index, so the source is usable for course creation despite the indexing error.

## 10. Source ID/digest/version/ownership
Source `user:kb:e2e436kb2:test.pdf`, kb_name `e2e436kb2`, page_count 2,
source_digest `d33648715fd8bd2ccfb179ac86584a015aa8a9cbc65bfa2a691644c2058b11b6`.
Owned by `u_c27bcd7efc6d4cf5b81470f3819e0afd`.

## 11. Extraction evidence
PyMuPDF extracted 2 pages → structure detect produced 2 sections (s1, s2) →
`persist_chunks` produced 2 persisted chunks (expected 2, complete true,
extraction_fingerprint `f96eb24917c9625a3b9d93fb930bb831`).

## 12. Persisted chunk IDs/provenance
2 chunks persisted, sections_with_chunks 2, sections_without_chunks 0. Verified via
`/course-factory/courses/{id}` coverage.

## 13. Course Factory source selection
Source appears in `/course-factory/sources` with status `ready`, page_count 2.

## 14. Evidence retrieval
Not explicitly exercised via retrieval API; chunks persisted and referenced by course.

## 15. New course creation
`course_3dff1b3a74824e80` created from `user:kb:e2e436kb2:test.pdf`, state `created`,
current_revision 1, published_revision 0. Course belongs to authenticated learner.

## 16. Course review/approval/publication
Not executed through UI in this session. API-level outline generation/approval/
publish not run. BLOCKED by time/scope; the UI flow exists in CourseReview.tsx.

## 17. Published revision
Not created (published_revision 0).

## 18. CourseConceptRef
Not verified (no outline generated).

## 19. Learning-path enrollment
Not executed (no published course).

## 20. Visual Tutor read-only
Not executed against new course.

## 21. PracticeItem authoring
Not executed.

## 22. Guided Practice
Not executed.

## 23. Grading path
Not executed.

## 24. Mastery before/after
Not executed.

## 25. Browser adaptive next-objective
Not verified.

## 26. Browser SRS
Not verified.

## 27. Two-learner isolation
Not executed for new resources (Phase 4.34 two-learner auth test passes).

## 28. Desktop/mobile/RTL/German
Not captured for source-to-course flow.

## 29. Commands/exit codes
- `authentication.live.ts`: 4 passed.
- New test `source-to-course-adaptive.live.ts`: authored; runs login + KB navigation
  but blocked at KB creation modal (embedding model). Partial execution only.
- Typecheck: clean. Build: succeeded.

## 30. New vs inherited failures
- New: KB creation UI blocked by missing embedding model (environment limitation).
- Inherited: Node 24/Next AsyncLocalStorage proxy test failure; multi_user identity
  binding failures; i18n debt.

## 31. Source changes
- `web/tests/e2e-live/source-to-course-adaptive.live.ts` (new, partial journey).
- No production code changed this phase.

## 32. Remaining capabilities
- Configure an embedding model (local or approved) to unblock KB creation UI, OR
  relax the modal's embedding requirement when backend accepts empty embedding_model.
- Complete CourseReview approval/publication/enrollment UI traversal.
- Author PracticeItem and run Guided Practice/grading on the new course.
- Verify adaptive/SRS browser presentation.

## 33. PASS/FAIL/NOT VERIFIED

| Task | Status |
|------|--------|
| 0 Baseline/audit | PASS |
| 1 Integration map | PASS |
| 2 Processing engine | PASS (PyMuPDF 2.0) |
| 3 Original PDF | PASS (generated at runtime) |
| 4 Live E2E authored | PARTIAL (authored; blocked at KB creation) |
| 5 Login + KB creation | PARTIAL (login PASS; KB creation UI blocked) |
| 6 Upload/processing | PARTIAL (API verified; UI blocked by embedding) |
| 7 Provenance | PASS (via API) |
| 8 Course Factory creation | PARTIAL (API verified; UI not traversed) |
| 9 Review/approval/publication | NOT VERIFIED |
| 10 Enrollment | NOT VERIFIED |
| 11 Visual Tutor read-only | NOT VERIFIED |
| 12 PracticeItem authoring | NOT VERIFIED |
| 13 Guided Practice/grading | NOT VERIFIED |
| 14 Adaptive browser | NOT VERIFIED |
| 15 SRS browser | NOT VERIFIED |
| 16 Two-learner isolation (new resources) | NOT VERIFIED |
| 17 Continuous E2E | PARTIAL |
| 18 Responsive/locale | NOT VERIFIED |
| 19 Regression gates | PARTIAL |
| 20 Scope-controlled fixes | NOT APPLICABLE |
| 21 Report | PASS |

## 34. Final Git status
Branch `feat/phase-4.19-visual-tutor-foundation`, HEAD unchanged. Staged: none.
New untracked: `web/tests/e2e-live/source-to-course-adaptive.live.ts`.
No commits/pushes/resets/cleans.

## Decision

**PARTIAL.** The real processing pipeline (PyMuPDF 2.0 → 2 pages → 2 persisted chunks →
course created) is verified via API. The browser journey is blocked at KB creation
because the modal requires a configured embedding model, which is unavailable in this
environment (no local embedding, no external providers permitted). Recommended
Phase 4.37: either configure a local embedding model or relax the modal's embedding
requirement when the backend accepts empty embedding_model, then complete the
CourseReview → publish → enroll → Visual Tutor → Practice → grading → adaptive/SRS
traversal through the real UI.
