# Phase 4.23 — Visual Grounding Quality, Evidence Evaluation & Comparison Reliability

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
No commit, stage, push, stash, reset, clean, or checkout performed. All pre-existing work from Phase 4.18.3 through Phase 4.22 preserved.

- HEAD: `159ca107d29c826783a3c9a8a64b9862471c1bdf` (unchanged)
- Modified tracked files: 20 (unchanged count from Phase 4.22; Phase 4.23 edits landed only in files already modified by earlier phases — `deeptutor/learning/tutor.py`, `deeptutor/api/routers/tutor.py`, `deeptutor/learning/tests/test_tutor_visual.py`, `web/components/tutor/InteractiveComparisonMatrix.tsx`, `web/components/tutor/VisualRenderer.tsx`, `web/app/(utility)/tutor/page.tsx`, `web/lib/tutor-api.ts`, and the three locale files). No new tracked file was modified.
- Staged files: 0
- Untracked files: 66 (61 carried from Phase 4.22 + 5 new Phase 4.23 files: `tests/e2e_fixtures/tutor_grounding_fixture.py`, `tests/multi_user/test_tutor_grounding.py`, `tests/multi_user/test_tutor_grounding_benchmark.py`, `web/tests/e2e-live/tutor-grounding.live.ts`, and this report). No untracked file was deleted.
- Nothing under `develop/` touched.

## 4. Phase 4.21 / 4.22 baseline
- Phase 4.21 (Concept Map + Process Flow) and Phase 4.22 (Comparison Matrix) are COMPLETE and remain the baseline.
- Phase 4.22 introduced `_extract_cell_value()`, which selected the first sentence containing the entity name. Phase 4.23 audits and replaces that unsafe heuristic.
- Phase 4.18.3 remains separately PARTIAL (file-backed SQLite concurrency); Phase 4.23 is read-only and does not change its status.

## 5. Evaluation dataset design and limits
New deterministic fixture `tests/e2e_fixtures/tutor_grounding_fixture.py` (mirrored in `tests/multi_user/test_tutor_grounding.py` for fast unit/integration runs):

- Course `e2e-ground-course`, published, two pinned sources (`Energy Sources` digest `d*64`, `Cell Chemistry` digest `e*64`), two sections both named `s-energy` but different digests (Scenario G: same section id + same page number across documents).
- Entities: Photosynthesis, Cellular Respiration, Combustion.
- Dimensions (lesson blocks): Light requirement, Energy product, Location, Chemical formula, Historical origin.
- Persisted through `CourseStore` + `put_chunks` (production retrieval reads SQLite); nothing mocked; no prebuilt VisualSpec injected.

Required scenarios covered:

| Scenario | Fixture realization | Expected |
|---|---|---|
| A - clearly supported | "Photosynthesis requires light.", "Photosynthesis stores energy as glucose." | Supported cells + citations |
| B - entity mentioned, property absent | Combustion named ("rapid oxidation reaction") but no location/energy/formula stated | All Combustion cells missing |
| C - multiple mentions | Two identical "Photosynthesis requires light." passages | Deduplicated to one supported cell, never a false conflict |
| D - negation | "Cellular respiration does not need light." | Negation preserved verbatim |
| E - conflicting sources | Mitochondria (doc A) vs cytoplasm (doc B) for Respiration × Location | Explicit conflict, both identities preserved |
| F - weak lexical match | "The chemical process is complex." for Chemical formula | Missing cell (no entity + no formula) |
| G - repeated identifiers | Doc A page 3 and Doc B page 3, same section `s-energy`, different digest/chunk | Citations stay document-scoped |
| H - ordered vs empty | Ordered lesson blocks → Process Flow steps; lesson-less module `m2` → honestly empty | Sequence preserved; no lesson → empty flow |

Dataset limits: synthetic, deterministic, small; metrics describe this fixture only and do not claim general book performance.

## 6. Comparison extraction audit (`deeptutor/learning/tutor.py`, `deeptutor/api/routers/tutor.py`)
Audited `_extract_cell_value()` and `_comparison_evidence()`.

**Problem confirmed:** the old `_extract_cell_value()` returned the first sentence merely containing the entity name (falling back to the first sentence), so a sentence that names the entity but states nothing about the dimension could be emitted as a comparison value, and an unrelated entity sentence could be substituted.

**Replacement (deterministic, evidence-aware):**
- `_dimension_keywords()` builds content tokens from the dimension heading only (generic body words such as "process" are excluded, so they cannot turn an unrelated sentence into a value).
- `_extract_candidate_values()` returns every sentence that (1) names the entity and (2) shares at least one content token with the dimension heading. Negation is preserved verbatim; sentence order is deterministic.
- `_extract_cell_value()` is now a thin wrapper returning the first candidate or `None`.

A cell is populated only when a qualifying sentence exists; otherwise the cell stays missing (absent).

## 7. Dimension eligibility rules (`_comparison_evidence`)
A lesson heading becomes a comparison dimension only when at least one entity has a supported or conflicting value for it. Headings with no supporting evidence for any entity are dropped rather than padded into the matrix to reach a count.

- In the fixture, "Historical origin" has no evidence → dimension dropped; four evidenced dimensions remain (Light requirement, Energy product, Location, Chemical formula), satisfying "at least three grounded dimensions."
- Real sources are not forced into three dimensions when they support fewer.

## 8. Cell support policy (`_comparison_evidence`)
For each (entity, dimension) pair: retrieval is dimension-first (querying with the entity name would always return that entity's own chunks, making honest missing cells impossible); hits are filtered to those mentioning the entity; all qualifying candidate values are collected (bounded to six hits, deterministic).

- 0 candidates → cell absent (missing).
- 1 distinct value → `status: "supported"` cell with that value and its evidence ref.
- ≥2 distinct values → `status: "conflict"` cell listing each value with its own evidence refs; the first hit is never silently preferred.

Missing evidence is never interpreted as false/no/absent/not-applicable; the UI renders "Not stated in the source."

## 9. Conflict detection policy
Where two authorized passages explicitly support contradictory values for the same entity and dimension:

- Both values are preserved with their own evidence refs and citations.
- Neither value is selected as universally true (no first-hit or higher-score preference).
- The cell is reported as `status: "conflict"` with a `values` array; source identities and citations remain independently resolvable.
- No conflict is invented merely because two sentences use different words (deduplication by exact value; see Scenario C).

Tests cover: direct numeric-style conflict (mitochondria vs cytoplasm), positive vs negation, different values from two documents, duplicate page numbers across conflicting documents, and complementary (non-contradictory) repeated statements not flagged as conflict.

## 10. Per-cell citation integrity
Every populated cell's citation is resolved server-side via `_resolve_evidence` against the course's own pinned sources:

1. The cited chunk was retrieved for this request (it is the hit whose text yielded the value).
2. The chunk belongs to the authorized course (resolved against `course.sources` pins).
3. The chunk belongs to the correct course revision (the revision defining the objective).
4. The chunk belongs to the correct pinned source/version (document_key + source_digest verified).
5. The passage supports the specific cell value (value extracted from that exact chunk's text).
6. Source identity is document-scoped (kb_ref/document_key/source_digest, not page alone).
7. Citation metadata (title, page, section, digest) matches the actual source record.

For conflict cells, each conflicting value carries its own citation; no citation is shared across cells. Missing cells carry no fabricated citation. Full chunk text never leaves the server.

## 11. Concept Map grounding audit (`deeptutor/api/routers/tutor.py`, `deeptutor/learning/tutor.py`)
Preserved Phase 4.21 source-authoritative policy, verified by new tests:

- Concepts originate from the authorized module outline (`module.concepts`), resolved through objective-scoped BM25 retrieval; a concept with no matching passage keeps an empty evidence list.
- Concept citations resolve to actual persisted chunks; chunk text never leaks.
- Edges come only from `PrerequisiteSuggestion` entries with `status == "accepted"` AND `basis in ("source_sequence", "owner_edited")`.
- `model_suggestion` basis and `suggested` status are explicitly excluded — never presented as established facts.
- Edges with invalid endpoints are dropped by the builder.
- Provenance is carried in `edge.relation` (basis) and `edge.label` (rationale); `source_sequence` and `owner_edited` remain distinguishable.

## 12. Process Flow grounding audit
Preserved Phase 4.21 source-order policy, verified by new tests:

- Process steps originate from ordered lesson blocks; step order is the source-declared position in `lesson.blocks` (`LessonBlock` has no separate `order` field — list position is the sequence, documented accurately).
- Step IDs are stable (`step_0`, `step_1`, …); `next` edges link consecutive steps in source order.
- Evidence (`block.evidence_ids`) stays attached to its individual step; step citations resolve independently (multi-source supported).
- An unordered or lesson-less objective produces the honest empty state (`steps: []`, `nodes: []`, `edges: []`); display order is not interpreted as historical/causal proof.

## 13. BM25 retrieval benchmark and metrics
New benchmark `tests/multi_user/test_tutor_grounding_benchmark.py` runs the real retrieval + extraction path on the grounding fixture and reports:

- Precision at the selected retrieval limit: 18 relevant / 20 retrieved = **0.90**.
- Coverage (recall proxy): every expected supporting chunk appears among the retrieved hits (`coverage_ok: true`).
- Citation resolution success: **100%** of populated-cell evidence refs resolve.
- Unsupported-cell rate: every explicitly unsupported entity×dimension pair remains missing.
- Missing-evidence correctness: all five expected-missing pairs return `missing`.
- Conflict-detection behavior: the Respiration × Location conflict is detected with both identities.

Honest scoping: these metrics describe the synthetic fixture only and do not prove general performance across all books. Retrieval remains lexical BM25 (not semantic), documented as such.

## 14. Missing-evidence behavior
- Missing cells are absent from `cells`; the frontend renders "Not stated in the source."
- Distinct from a proven negative: negation (Scenario D) is preserved verbatim as a supported value (`"Cellular respiration does not need light."`), not flipped to positive.
- No cell is fabricated from general model knowledge; no unsupported cell receives a citation.

## 15. Frontend honest evidence presentation (`web/components/tutor/InteractiveComparisonMatrix.tsx`)
Conflict state rendered distinctly from verified / missing / proven-negative:

- Conflict cell renders "Conflicting evidence" (distinct styling, amber border).
- Selecting a conflict cell shows each conflicting value with its own document-scoped citation; conflicting values never appear as a single definitive answer.
- Missing cells render "Not stated in the source"; verified cells render their value + single citation.
- Keyboard accessibility preserved: Enter/Space selects, Escape clears, visible focus ring, `aria-pressed`, accessible labels; cell-to-citation association maintained.
- Responsive layout, Persian RTL (`dir="rtl"`), German `de-AT`, and existing `table` compatibility unchanged.

New locale keys (`en`, `de-AT`, `fa-IR`): `visual.comparisonMatrix.conflictCell`, `.conflictAria`, `.conflictingValues`. All locale files remain valid JSON.

## 16. Backend and frontend test results

### Backend — new tests
- `tests/multi_user/test_tutor_grounding.py` (14 integration tests): all passed. Covers scenarios A–G for comparison, Process Flow ordered-vs-empty (Scenario H), Concept Map authorization + edge rejection (model_suggestion/suggested excluded), client-is-never-trusted, cross-user 404, stale revision 422, read-only learner state.
- `deeptutor/learning/tests/test_tutor_visual.py` (9 new extraction/validation unit tests): all passed. Covers negation preservation, entity-mention-alone rejection, dimension keywords heading-only, dedup, unsupported → None, conflict-cell validation.
- `tests/multi_user/test_tutor_grounding_benchmark.py` (5 benchmark tests): all passed (Section 13).

### Regression
- Tutor/security/evidence/comparison/multi-element/grounding suites: **122 passed**.
- Full `deeptutor/learning/tests/`: **1248 passed, 7 failed** — all 7 are pre-existing and unrelated to Phase 4.23 (see Section 20).
- Frontend: `tests/interactive-visual.spec.tsx` **21 passed** (incl. 7 new comparison/conflict tests); adjacent adaptive/visualize tests pass.

### Timed out / not run / warnings
- No test timed out. `npm run i18n:check` full locale parity not re-run (deferred, Section 21). Live E2E is opt-in (skips, never silently passes, when `E2E_LIVE_API`/`E2E_LIVE_WEB` unset).

## 17. Authenticated live E2E results
Run against a real authenticated backend (`8130`) + real frontend (`3000`), with the grounding course persisted through `CourseStore`:

| Suite | Passed | Failed | Skipped |
|---|---|---|---|
| tutor-live | 18 | 0 | 0 |
| tutor-multi-element | 11 | 0 | 0 |
| tutor-comparison | 8 | 0 | 0 |
| tutor-grounding (new) | 2 | 0 | 0 |
| **Combined visual-tutor** | **39** | **0** | **0** |

The 8 skipped in the full `tests/e2e-live/` run are the pre-existing `learning-live.live.ts` tests (skipped by design, unrelated to Phase 4.23). Combined live E2E across the visual-tutor suites: **39 passed, 0 failed.**

Verified: API negation preserved / conflict explicit / missing missing; browser desktop 1440 conflict cell + both citations; cross-user 404; read-only learner state unchanged. (Mobile 390 / Persian RTL / German covered by the existing comparison suite which re-passes; grounding focuses on the new conflict/negation/missing behaviour.)

## 18. Read-only learner-state verification
- `test_comparison_grounding_leaves_learner_state_untouched` (snapshot before/after): `LearningProgress` mastery, quiz attempts, repetition states, review queue, course versions, and chunk counts all unchanged.
- No backend writes from comparison generation or conflict inspection; interaction state is local React state only. No interaction-history persistence, no separate mastery/progress store.

## 19. TypeScript, ESLint, production build
- `npx tsc --noEmit` (web): exit 0.
- `npx eslint .` (web): exit 0, 0 errors (57 pre-existing warnings in unrelated files; 0 in Phase 4.23 files).
- `npm run build` (Next 16.2.3 production): exit 0.
- Python: `deeptutor/learning/tutor.py` and `deeptutor/api/routers/tutor.py` compile cleanly.

## 20. The seven prior Learning test failures — verified disposition
All 7 failures reproduce at the current baseline and are **pre-existing, unrelated to Phase 4.23**, and not fixed here (out of scope; preservation policy):

| Test | Failure cause | Disposition |
|---|---|---|
| `test_draft_stale_approval.py` ×4 | `MissingIdentityError`: "No authenticated identity is bound to this operation; refusing to act as an administrator" | Authentication context / test-fixture issue |
| `test_question_drafting.py::test_startup_and_status_never_call_a_model` | `401 Unauthorized` on `/api/mastery-paths/practice/drafting/status`, then `KeyError: 'enabled'` | Authentication configuration |
| `test_api_endpoints.py` ×2 (topic websocket) | `WebSocketDisconnect` on `/ws/mastery-paths` | Unrelated environment dependency (websocket testclient) |

None touch visual-tutor code paths; none are genuine regressions from Phase 4.23. Real external AI providers were not enabled and production authentication was not weakened, per policy.

## 21. Known limitations
- `npm run i18n:check` full locale parity/audit not re-run; Phase 4.23 touches only `en`, `de-AT`, `fa-IR` (valid JSON). Other locales fall back to keys/defaultValue.
- Retrieval remains lexical BM25; metrics describe the synthetic grounding fixture only.
- Live E2E is opt-in; requires seeded `DEEPTUTOR_HOME` + running backend/frontend; skips when unset.
- No Playwright trace recorded; artefacts are screenshots + exit codes.
- Conflict detection is deterministic/lexical; semantically equivalent but lexically different values are not merged (by design, to avoid inventing conflicts or false equivalence).

## 22. No external AI/provider integration
Confirmed: none introduced. Deterministic builders and lexical retrieval only; no OpenAI/Anthropic/Gemini/embeddings/OCR/ASR/TTS; no new external HTTP calls. `/provider-status` still reports `available: false`.

## 23. Phase 4.18.3 status
Remains separately PARTIAL (genuine file-backed SQLite concurrency coverage unresolved), documented independently. Phase 4.23 is read-only and introduces no persistent learning-state writes; it does not change Phase 4.18.3's status.

## Phase 4.23 status: COMPLETE
All Definition-of-Do criteria satisfied:
- Reproducible evidence evaluation dataset exists (fixture, scenarios A–H).
- Comparison values are not extracted solely because a sentence contains an entity name (dimension-keyword co-occurrence required).
- Dimension eligibility is checked (evidence-free headings dropped).
- Every populated cell has evidence supporting its exact value (citation resolves to the exact grounding passage).
- Missing facts remain explicitly missing; negation preserved, never reversed.
- Conflicting sources handled honestly (explicit conflict state, both identities preserved).
- Citation-to-cell mapping accurate (document-scoped, per-value for conflicts).
- Concept Map provenance correct; Process Flow ordering source-grounded.
- BM25 benchmark metrics reproducible and honestly scoped.
- Existing visual types backward compatible (`table` untouched; Concept Map/Process Flow unchanged).
- Read-only learner state verified.
- Backend and frontend regression tests pass; authenticated browser E2E passes (39/39 visual-tutor live tests).
- TypeScript passes; ESLint 0 new errors; production build passes.
- The seven prior test failures have an evidence-based disposition (all pre-existing, unrelated).
- Documentation contains actual execution evidence (this report).
- All previous uncommitted work preserved (HEAD unchanged, 0 staged).

No new visual types, no external AI providers, no persistent learner-state writes, Phase 4.24 not started, nothing committed/staged/pushed.
