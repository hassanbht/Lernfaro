# Phase 4.21 — Evidence-Grounded Multi-Element Visual Generation

## 1. Starting and ending HEAD
- Starting HEAD: `159ca107d29c826783a3c9a8a64b9862471c1bdf`
- Ending HEAD: `159ca107d29c826783a3c9a8a64b9862471c1bdf` (unchanged, nothing committed)

## 2. Branch, remote, and worktree state
- Branch: `feat/phase-4.19-visual-tutor-foundation` (matches expected; unchanged)
- Origin: `git@github-personal:hassanbht/SmartTutor.git` (fetch + push, unchanged)
- Upstream fetch: `https://github.com/HKUDS/DeepTutor.git`
- Upstream push sentinel: `https://invalid.invalid/DO-NOT-PUSH.git` (unchanged)
- No branch, remote, or credential change. Nothing under `develop/` touched.

## 3. Working-tree inventory and preservation
No commit, stage, push, stash, reset, clean, or checkout performed. All pre-existing work from Phase 4.18.3, 4.19.1, 4.20, and 4.20.1 preserved.

- HEAD: `159ca107d29c826783a3c9a8a64b9862471c1bdf` (unchanged)
- Modified tracked files: 20 (19 pre-existing + `deeptutor/learning/tests/test_tutor_visual.py` for new builder unit tests)
- Deleted tracked files: none
- Staged files: 0
- Untracked files: 51 (43 pre-existing + 8 new: `tests/multi_user/test_tutor_multi_element.py`, `tests/e2e_fixtures/tutor_multi_element_fixture.py`, `web/tests/e2e-live/tutor-multi-element.live.ts`, and 5 new `task9-*` screenshots)
- Nothing under `develop/` touched.

## 4. Phase 4.20.1 acceptance baseline (verified present)
Confirmed before new implementation:
- `InteractiveConceptMap.tsx`, `InteractiveProcessFlow.tsx`, `VisualRenderer.tsx` wired together; `VisualRenderer` dispatches `process_flow` → `InteractiveProcessFlow`, `table` → table, else → `InteractiveConceptMap`.
- Citation contract correct: `InteractiveProcessFlow` reads citations from `visual.nodes[active]?.citation` (backend contract); no `step_citations` field in the frontend type.
- Citations stay attached to their original node/step; nothing fabricated; interactions transient/read-only.
- Existing live suite `web/tests/e2e-live/tutor-live.live.ts` (18 tests) intact.

Note on historical test counts: Phase 4.20 reported `interactive-visual.spec.tsx` as 11 passed; Phase 4.20.1 reported the same file plus adjacent adaptive/visualize tests as 33 passed. Both are accurate for their respective scopes. Phase 4.21 re-runs `interactive-visual.spec.tsx` + adjacent: **33 passed, 0 failed**.

## 5. Concept extraction approach
Server-authoritative. For an objective request, `/api/tutor/visual` no longer trusts client-supplied concepts. It builds the concept map from the course outline:

- Concepts come from the objective's module outline (`module.concepts`, `OutlineConcept`), each resolved through the existing BM25 retrieval path (`_objective_evidence`) over the course's pinned sources and the objective's sections. A concept with no matching passage keeps an empty evidence list.
- Each concept node gets: stable id, human-readable label, kind, evidence refs, and — only when retrieval resolves it — server-resolved citation metadata (document title, page, section, digest). No speculative descriptions/attributes.
- Existing bounded limits apply: `MAX_NODES = 60`, `MAX_LABEL_LEN = 120`, `MAX_CONCEPT_REFS = 3`.

## 6. Relationship evidence policy
Edges come ONLY from accepted, source-grounded prerequisite suggestions in `revision.outline.prerequisites` (`PrerequisiteSuggestion`):

- Included only when `status == "accepted"` AND `basis in ("source_sequence", "owner_edited")`.
- Explicitly excluded: `status == "suggested"` or `status == "rejected"`, and `basis == "model_suggestion"` (the model states these are "Never presented as an established fact").
- Edges referencing concepts that are not nodes are dropped by the builder.
- Where no defensible relationship exists, the map returns nodes with no edges (honest, never fabricated).
- Relationship provenance is carried in `edge.relation` (the basis) and `edge.label` (the rationale).

## 7. Process step extraction approach
Server-authoritative. Process steps come from the objective's lesson (`Lesson`) blocks, in source-declared block order:

- The builder (`build_process_flow_from_steps`) takes per-step `{label, evidence_refs}` specs from `lesson.blocks`, preserving `LessonBlock.order`.
- Each step: stable id (`step_i`), grounded title (block heading), evidence refs (block evidence_ids), kind "step".
- `next` edges link consecutive steps in source order.
- `steps` array preserves original order for the renderer's "Step X of Y".
- If the objective has no lesson (no ordered material), the process flow is honestly empty (`steps: [], nodes: [], edges: []`) — no invented order.
- Multi-source supported: steps may cite chunks from different pinned documents (each step's citation resolves independently).

## 8. Evidence provenance
- All chunks persisted via `CourseStore.put_chunks` (the same store production retrieval reads).
- `_resolve_evidence` resolves each chunk ref against the course's own pinned sources; refs from another course/forged ids are absent, never fabricated.
- Chunk text never leaves the server; citations carry only document title, page, section, digest.
- `_admissible_refs` enforces objective-scoped eligibility when an objective is in scope (client refs outside retrieval's evidence set are dropped).

## 9. Citation-to-node/edge/step mapping
- Concept map: each node's citation = first resolvable citation from that node's own evidence refs (`_attach_citations`). Citation stays on its original node; rendered inside the node (`visual-citation`, `data-chunk-id`) and in the detail panel.
- Process flow: each step node's citation = its own evidence refs; rendered in `process-step-detail` for the active step only.
- Edges carry `relation`/`label` provenance but do not get separate chunk citations (edges are structural relationships, not claims).
- No citation fabricated for a node/step without evidence (empty objective → zero citations).

## 10. Multi-source behavior
The acceptance fixture uses two pinned sources (`biology.pdf` / `chemistry.pdf`, distinct digests). The process flow's third step cites a chunk from the second document, and its citation correctly resolves to that document's title/digest. Document-scoped identity (kb_ref, document_key, source_digest), page, and section are preserved per element; no cross-course or cross-owner leakage (learner B gets 404 on learner A's course).

## 11. Boundedness and insufficient-evidence behavior
- Limits: `MAX_NODES=60`, `MAX_EDGES=120`, `MAX_LABEL_LEN=120`, `MAX_TEXT_LEN=500`, `MAX_CONCEPT_REFS=3`.
- Deterministic selection when source exceeds limits (builder slices, preserves identity).
- Insufficient concept evidence → nodes with empty evidence_refs and no citation, explicit "no supporting citations" rendering.
- Insufficient process evidence (no lesson) → honest empty process flow (`steps: []`), "No process steps" message, Next/Previous disabled, no step selection.
- Bounded visuals are not represented as complete source representations.

## 12. Backend tests
`tests/multi_user/test_tutor_multi_element.py` (NEW, 5 tests, all passed):
- concept map: three server-grounded nodes + two accepted edges, per-node citations, forged client concept rejected, unsupported (rejected/model-suggestion) edges omitted.
- process flow: three ordered steps, multi-source citations (step 3 cites second document), order preserved as step_0→step_1→step_2.
- process flow without a lesson → honestly empty.
- read-only learner state unchanged after concept-map + process-flow calls.

`tests/multi_user/test_tutor_security.py` (44 passed): one existing test (`test_visual_drops_real_chunk_from_another_section`) updated to reflect the new server-authoritative model (client concepts no longer authoritative; server builds from outline/retrieval); security intent preserved (foreign/XSS/path-traversal refs never cite).

`deeptutor/learning/tests/test_tutor_visual.py`: added 5 builder unit tests for `build_process_flow_from_steps` (order/evidence, empty, single step, invalid label, concept-map edge grounding).

`deeptutor/learning/tests/test_tutor.py` and `test_tutor_visual.py` existing suites: pass.

Regression: `tests/multi_user/test_tutor_security.py` (44), `tests/multi_user/test_tutor_evidence_integration.py`, `deeptutor/learning/tests/test_tutor_visual.py`, `deeptutor/learning/tests/test_tutor.py`, `tests/multi_user/test_adaptive_concurrency.py` — 80 passed. Full `deeptutor/learning/tests/` — 1237 passed.

## 13. Frontend tests
`npx vitest run tests/interactive-visual.spec.tsx tests/adaptive-display.test.ts tests/adaptive-practice-display.test.ts tests/visualize`: **33 passed, 0 failed** (covers multi-node rendering, edge highlighting, per-node citations, step navigation, citations, keyboard, accessibility, no citation transfer). The existing `InteractiveConceptMap`/`InteractiveProcessFlow` components handle larger backend-generated payloads without change (they iterate over nodes/steps).

## 14. Real Playwright E2E results
New suite `web/tests/e2e-live/tutor-multi-element.live.ts` (NEW, 11 tests, all passed) against real authenticated backend + frontend:

| Test | Result |
|---|---|
| concept map: three server-grounded nodes and two edges (API) | passed |
| process flow: three ordered steps, multi-source citations (API) | passed |
| process flow without a lesson is honestly empty (API) | passed |
| desktop 1440: concept map — three nodes, edges, selection, citations | passed |
| desktop 1440: process flow — three ordered steps, navigation, citations | passed |
| mobile 390: process flow renders without clipping | passed |
| Persian RTL: multi-element concept map | passed |
| Austrian German: multi-element process flow | passed |
| keyboard: multi-element concept map enter/escape | passed |
| keyboard: multi-element process flow arrow navigation | passed |
| reading a multi-element visual leaves learner state untouched | passed |

Original suite `web/tests/e2e-live/tutor-live.live.ts` (re-verified after router change): **18 passed, 0 failed, exit 0**. Three process-flow tests updated to assert the new honest empty state for `o1` (no lesson); the forged/ineligible evidence test updated to the server-authoritative model.

Combined live E2E: **29 passed, 0 failed, 0 skipped** across both suites. Both run against `AUTH_ENABLED=true`, real backend (`8130`) + real frontend (`3000`), opt-in via `E2E_LIVE_API`/`E2E_LIVE_WEB` (skip, never silently pass, when unset).

Screenshots captured in `docs-for-user/e2e-evidence/`:
- task9-concept-map-multi-desktop-1440.png
- task9-concept-map-multi-rtl-fa-1440.png
- task9-process-flow-multi-desktop-1440.png
- task9-process-flow-multi-mobile-390.png
- task9-process-flow-multi-de-AT-1440.png

## 15. Desktop / mobile / RTL / German results
- Desktop 1440: concept map (3 nodes, 2 edges, selection/highlighting) and process flow (3 ordered steps, next/prev, boundaries) render correctly.
- Mobile 390: process flow renders with no horizontal overflow (`scrollWidth - innerWidth <= 1`).
- Persian RTL (`fa-IR`, `dir="rtl"`): concept map renders; document title stays in source script; no overflow; logical step order not reversed.
- German (`de-AT`): LTR, process flow renders; citation title/page/section visible; no overflow.
- Keyboard: concept map Enter selects / Escape clears; process flow ArrowRight/ArrowLeft navigate; Escape clears; focus visible.

## 16. Read-only learning-state verification
Verified at API level (`test_visual_calls_leave_authoritative_learner_state_untouched`) and browser level (snapshot before/after):
- `LearningProgress` mastery_levels unchanged (`{kp1: 0.42}`).
- Quiz attempts, repetition state, review queue unchanged.
- Course versions, sections, chunk counts unchanged.
- No backend write requests from visual interactions; all interaction state is local React state. No new progress/mastery writes, no interaction-history store.

## 17. TypeScript, ESLint, build results
- `npx tsc --noEmit` (web): exit 0.
- `npx eslint .` (web): exit 0, 0 errors, 57 warnings (all pre-existing in unrelated files; 0 errors/warnings in Phase 4.21 changed files).
- `npm run build` (Next 16.2.3 production): exit 0; `/tutor` and `/adaptive` prerendered.
- Python: `deeptutor/learning/tutor.py` and `deeptutor/api/routers/tutor.py` compile cleanly.

## 18. Phase 4.18.3 concurrency status
Remains PARTIAL (genuine file-backed SQLite concurrency coverage unresolved), documented separately. Phase 4.21 is read-only and introduces no write-side learning behavior; it does not change Phase 4.18.3's status.

## 19. Remaining limitations
- `o1` (the Phase 4.20.1 fixture objective) has no ordered lesson, so its process flow is honestly empty. Multi-step navigation is proven through the new multi-element fixture (course `e2e-multi-course-c`, objective `o_multi_flow`) rather than by simulating steps from `o1`.
- `npm run i18n:check` (parity + audit across all locales) not re-run; only `en`, `de-AT`, `fa-IR` were touched earlier (4.20.1) and remain valid JSON. Phase 4.21 introduces no new user-visible text.
- Live E2E is opt-in and requires a seeded runtime home + running backend/frontend.
- No Playwright trace recorded; artefacts are screenshots + exit codes.

## 20. No external AI/provider calls
None introduced. Deterministic builders only; no OpenAI/Anthropic/Gemini/embeddings/OCR/ASR/TTS/avatar; no new external HTTP calls. `/context` and `/visual` still report `provider_available: false`.

## 21. No new visual types
No new visual type identifiers added. Only `concept_map` and `process_flow` generation improved, reusing the existing `VisualSpec` contract and interactive renderers.

## 22. No persistent learner-state writes
None introduced. All visual interaction state is local React state.

## 23. Phase 4.21 status
**COMPLETE**.

All Definition-of-Do criteria satisfied:
- Authorized course content produces multiple Concept Map nodes where supported (browser-tested).
- Multiple edges grounded in accepted, source-grounded prerequisite relationships (backend + browser-tested).
- Unsupported relationships not fabricated (rejected/model-suggested omitted; backend + browser-tested).
- Authorized course content produces multiple ordered Process Flow steps where supported (browser-tested).
- Unsupported process order not invented (empty when no lesson; backend + browser-tested).
- Citations correct per node and process step (multi-source, per-element; browser-visible).
- Multi-source evidence identity preserved (distinct documents/digests/pages/sections).
- Duplicate page/section identifiers handled (identity keyed by document+digest, not page alone).
- Boundedness and insufficient-evidence behavior tested.
- Actual backend retrieval + builder path exercised (no frontend fixtures, no mocked `/visual`).
- Authenticated browser E2E proves three-or-more nodes and steps (29/29 live tests pass).
- Desktop, mobile, Persian RTL, German verified.
- Learner progress/mastery unchanged (read-only proven).
- Existing security regression tests pass (44 + 80 + 1237).
- TypeScript passes (exit 0); ESLint 0 new errors; production build passes (exit 0).
- Documentation contains actual execution evidence (this report + screenshots).
- All existing uncommitted work preserved.

Existing uncommitted work remains: 20 modified tracked, 51 untracked, 0 staged; HEAD unchanged at `159ca107d`.