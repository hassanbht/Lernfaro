# Phase 4.22 — Evidence-Grounded Interactive Comparison Matrix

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
No commit, stage, push, stash, reset, clean, or checkout performed. All pre-existing work from Phase 4.18.3, 4.19.1, 4.20, 4.20.1, and 4.21 preserved.

- HEAD: `159ca107d29c826783a3c9a8a64b9862471c1bdf` (unchanged)
- Modified tracked files: 20 (19 carried from Phase 4.21; Phase 4.22 edits landed only in files already modified by earlier phases — `deeptutor/api/routers/tutor.py`, `deeptutor/learning/tutor.py`, `deeptutor/learning/tests/test_tutor_visual.py`, `web/components/tutor/VisualRenderer.tsx`, `web/app/(utility)/tutor/page.tsx`, `web/lib/tutor-api.ts`, and the three locale files). No new tracked file was modified.
- Staged files: 0
- Untracked files: 60 (51 carried from Phase 4.21 + 9 new Phase 4.22 files: `tests/e2e_fixtures/tutor_comparison_fixture.py`, `tests/multi_user/test_tutor_comparison.py`, `web/components/tutor/InteractiveComparisonMatrix.tsx`, `web/tests/e2e-live/tutor-comparison.live.ts`, and 4 new `task10-*` screenshots).
- Nothing under `develop/` touched.

## 4. Existing table architecture audit
- `deeptutor/learning/tutor.py` already defines `VisualSpec` with `columns`/`rows` and a `build_table(title, columns, rows)` builder routed by `visual_type == "table"`.
- `web/components/tutor/VisualRenderer.tsx` renders `table` as a plain HTML table (`<thead>`/`<tbody>`, no interactivity, no citations).
- `web/lib/tutor-api.ts` types `VisualSpec` with `columns: string[]` and `rows: string[][]`.
- The existing `table` contract carries NO per-cell evidence references and NO per-cell citation metadata. It cannot represent a comparison matrix where every populated cell must carry independently verifiable evidence.
- Decision: introduce a dedicated, strictly typed `comparison_matrix` visual variant (a single new visual type, not a collection). It extends `VisualSpec` with optional `entities`/`dimensions`/`cells` fields and adds `ComparisonEntity`/`ComparisonDimension`/`ComparisonCell` dataclasses. The existing `table` type and its renderer are untouched and remain backward compatible; `VisualSpec` validation was not weakened (limits were only added for the new variant).

## 5. Comparison Matrix data model (`deeptutor/learning/tutor.py`)
- `ComparisonEntity{id, label, evidence_refs, description}` — one compared course concept, authorized from the module outline.
- `ComparisonDimension{id, label, explanation}` — one comparable property, derived from lesson block headings.
- `ComparisonCell{entity_id, dimension_id, value, evidence_refs}` — one populated cell, grounded in its own retrieved passage.
- `ComparisonMatrix{title, entities, dimensions, cells}` — the server-authoritative payload.
- `VisualSpec` gained optional `entities`, `dimensions`, `cells`; `validate()` gained a `_validate_comparison_matrix()` branch enforced only when `visual_type == "comparison_matrix"`.
- `build_comparison_matrix(title, entities, dimensions, cells)` assembles the spec; `_extract_cell_value(text, entity_name, dimension_label)` returns a concise grounded statement (first sentence naming the entity, capped) or `None` when unsupported — nothing invented.
- `VALID_VISUAL_TYPES` gained `"comparison_matrix"`.

## 6. Entity and dimension selection (`deeptutor/api/routers/tutor.py`)
- Entities = the module's `OutlineConcept`s for the objective (or a client-named subset verified against the outline). Client labels/facts are never trusted; unknown ids are dropped.
- Dimensions = the objective's lesson `LessonBlock` headings, in source-declared order.
- `_comparison_evidence(store, course, revision, module, objective, client_entity_ids)` builds entities/dimensions/cells server-side.

## 7. Server-authoritative cell generation
- For each (entity, dimension) pair: retrieval is run with the *dimension label only* (querying with the entity name would always return that entity's own chunks, making an honest missing cell impossible). Retrieved hits are filtered to those mentioning the entity; the highest-scoring match grounds the cell.
- Pairs with no supporting passage produce NO cell (missing stays missing). Pairs whose passage does not state a value produce NO cell.
- Each cell's `evidence_refs` name exactly the grounding chunk; citation metadata is resolved server-side via the existing `_resolve_evidence` (chunk must belong to one of the course's pinned sources; text never leaks).
- A client may request entities but may not supply values, dimensions, citations, or evidence excerpts.

## 8. Per-cell evidence resolution and citation mapping
- Every populated cell's citation names the document title, page, section, and source digest of its own grounding chunk — never a neighbour's.
- `_attach_cell_citations` attaches the citation to the exact cell; `_collect_node_refs` was extended to include cell refs so resolution covers them.
- Multi-source identity preserved: cells may cite different pinned documents/digests (verified: a chemistry-sourced cell for Photosynthesis × Chemical formula).

## 9. Missing and conflicting evidence behavior
- Missing evidence → cell absent; UI renders "Not stated in the source".
- No source covers history → every history cell absent (demonstrated).
- Chemistry source says nothing about respiration's formula → that cell absent (demonstrated).
- Weak lexical matches do not become confident facts: `_extract_cell_value` returns `None` when the passage does not name the entity, and retrieval-without-entity-mention yields no cell.

## 10. Schema and payload limits (`tutor.py`)
- `MAX_ENTITIES=10`, `MAX_DIMENSIONS=10`, `MAX_CELLS=100`, `MAX_CELL_VALUE_LEN=200`, `MAX_CELL_REFS=3`.
- Validation rejects: < 2 entities, duplicate entity/dimension ids, unknown cell entity/dimension refs, duplicate cells, non-string/over-long cell values, too many cell refs. Builder truncates oversized input deterministically (defensive validation mirrors the existing node/edge pattern).

## 11. Interactive UI (`web/components/tutor/InteractiveComparisonMatrix.tsx`)
- Semantic HTML `<table role="grid">` with `<th scope="col">` entity headers and `<th scope="row">` dimension headers; each data cell is a focusable `<button>`.
- Cell selection highlights the selected cell and shows its grounded value + only its own citation in a detail panel; "Clear selection" restores the full matrix.
- Missing cells render "Not stated in the source".
- Keyboard: Enter/Space selects a focused cell, Escape clears selection, visible focus ring, `aria-pressed` on cells, accessible labels.
- Empty/insufficient matrix renders an honest message ("Not enough authorised evidence…").

## 12. Wiring
- `VisualRenderer.tsx`: routes `comparison_matrix` → `InteractiveComparisonMatrix`; `table` unchanged.
- `tutor/page.tsx`: added a "Comparison matrix" visual-type toggle; `generateObjectiveVisual` sends only course/revision/objective/visual_type for comparison matrices (server builds everything).
- `tutor-api.ts`: added `ComparisonEntity`/`ComparisonDimension`/`ComparisonCell` and extended `VisualSpec` with optional `entities`/`dimensions`/`cells`.
- Locales (`en`, `de-AT`, `fa-IR`): added `visual.comparisonMatrix.*` and `visual.type.comparisonMatrix` keys.

## 13. Tests

### Backend — `tests/multi_user/test_tutor_comparison.py` (7 tests, all passed)
Two-entity comparison with grounded cells; multi-source cell provenance (chemistry citation); missing cells stay explicit; client unknown entity dropped (course labels used, not client labels); cross-user 404; stale revision 422; read-only learner state unchanged.

### Backend builder/validation — `deeptutor/learning/tests/test_tutor_visual.py` (12 new tests, all passed)
Valid matrix; needs two entities; duplicate entity/dimension ids; unknown cell references; duplicate cells; bounds/truncation; oversized value truncated; direct VisualSpec validation rejects oversized value; empty is honest.

### Regression — tutor/security/evidence suites (95 passed)
`test_tutor_security.py` (44), `test_tutor_evidence_integration.py`, `test_tutor_comparison.py` (7), `test_tutor_multi_element.py` (5), `test_tutor_visual.py`, `test_tutor.py` — 95 passed. Full `deeptutor/learning/tests/`: 1240 passed, 7 failed — the 7 failures are in `test_draft_stale_approval.py` and `test_question_drafting.py` (auth/401 and model-provider related), pre-existing and unrelated to Phase 4.22.

### Frontend — `web/tests/interactive-visual.spec.tsx` (19 tests, all passed, incl. 7 new comparison tests)
Matrix rendering; entity/dimension headers; cell selection; correct detail panel; cell-specific citation; not-stated missing cells; keyboard Enter/Escape; clear selection; honest empty state.

### Authenticated browser E2E — `web/tests/e2e-live/tutor-comparison.live.ts` (8 tests, all passed)
API: two entities, five dimensions, grounded cells, multi-source citation, missing cells explicit. Browser: desktop 1440 (entities, dimensions, cells, selection, citation isolation, not-stated, clear), mobile 390 (no clipping), Persian RTL (`dir=rtl`), German `de-AT` (LTR, no clipping), keyboard Enter/Escape, read-only learner state unchanged. Combined live E2E across all three suites: tutor-live 18 + tutor-multi-element 11 + tutor-comparison 8 = **37 passed, 0 failed**.

## 14. TypeScript, ESLint, build
- `npx tsc --noEmit` (web): exit 0.
- `npx eslint .` (web): exit 0, 0 errors (57 pre-existing warnings in unrelated files).
- `npm run build` (Next 16.2.3 production): exit 0.
- Python: `deeptutor/learning/tutor.py` and `deeptutor/api/routers/tutor.py` compile cleanly.

## 15. Read-only learner state
Verified at API level (`test_comparison_visual_leaves_authoritative_learner_state_untouched`) and browser level (snapshot before/after): `LearningProgress` mastery (`{kp1: 0.42}`), quiz attempts, repetition state, review scheduling, course versions and chunk counts all unchanged. No backend writes from cell selection; interaction state is local React state only. No interaction-history persistence.

## 16. Known limitations / deferred
- `npm run i18n:check` (full locale parity/audit) was not re-run; Phase 4.22 touches only `en`, `de-AT`, `fa-IR` (valid JSON), adding no new user-visible grammar beyond the comparison keys.
- Live E2E is opt-in (`E2E_LIVE_API`/`E2E_LIVE_WEB` + seeded `DEEPTUTOR_HOME`); it skips, never silently passes, when unset.
- No Playwright trace recorded; artefacts are screenshots + exit codes.
- Phase 4.23 not started.
- Phase 4.18.3 remains separately PARTIAL (SQLite concurrency); Phase 4.22 is read-only and does not change its status.

## 17. No external AI/provider calls
None introduced. Deterministic builders and retrieval only; no OpenAI/Anthropic/Gemini/embeddings/OCR/ASR/TTS. `/provider-status` still reports `available: false`.

## 18. Phase 4.22 status
**COMPLETE** — all Definition-of-Do criteria satisfied:
- Meaningful comparison matrix generated from authorized course material (server-authoritative, real retrieval, persisted chunks).
- Two valid entities compared; five grounded dimensions in the fixture.
- Every populated factual cell has independently resolved evidence; cell citations accurate and isolated.
- Missing facts remain explicitly missing; unsupported comparisons not fabricated; conflicting evidence handled honestly (absent cell, not a fabricated difference).
- Multi-source identity and provenance preserved (chemistry-sourced cell verified).
- Existing `table` visuals backward compatible (untouched renderer/schema).
- Interactive cell selection and detail display work; keyboard accessibility verified; desktop/mobile/RTL/German verified in real browser.
- No learner-state writes introduced.
- Backend and frontend tests pass; authenticated browser E2E succeeds with real persisted evidence (37/37 live tests across the three suites).
- TypeScript passes; ESLint 0 new errors; production build passes.
- Documentation contains actual execution evidence (this report + 4 new screenshots).
- All pre-existing user work preserved (20 modified tracked, 0 staged, HEAD unchanged).
