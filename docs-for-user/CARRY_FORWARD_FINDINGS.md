# Carry-forward findings

Findings raised in earlier phases that are **not** fixed and must not be
silently dropped. Each entry says what is unverified or broken, what it costs,
and whether a later phase depends on it. An entry is removed only when a phase
closes it with evidence and says so here.

## From Phase 4.17.5 (final verification and data integrity)

| # | Finding | Notes |
|---|---|---|
| 38 | `lesson_empty` fails the whole lesson generation for a course when one page holds no sentence of 40+ characters; the course shows `failed`. | Revision returns to `outline_approved`, so a retry works. Needs a decision: finer splitting, or a per-module failure. |
| 39 | The course list card summarises with `course.sources[0]?.title`, so a multi-source course names only its first document. | Cosmetic; left alone to keep this diff to integrity work. |
| 40 | Creating a second KB through `POST /knowledge-bases` rewrote `kb_config.json`: the first KB stopped being listed while its files and chunks stayed on disk. | Observed in the 4.17.5 harness; reproduce through the UI before calling it a defect. |
| 46 | No screen-reader transcript exists for the Course Factory surfaces. | Structural and accessible-name evidence only. |
| 47 | 9 Node locale assertions and 26 audience-locale assertions fail on `main`; both i18n gates exit 1. | Pre-existing, numerically unchanged (de-AT 924 keys, fa-IR 922). |

Closed in 4.17.5: finding 32 (browser evidence for the 4.17.4 surfaces, 19
screenshots), findings 22/31 (the full Vitest and Node suites were executed:
1299/1299 Vitest tests, 1454 Node tests passing with the 9 pre-existing locale
failures above), and the Assessment ordering concern carried in the 4.17.4
record (the reported flake does not reproduce; the real tiebreak weakness was
fixed and covered by 11 deterministic tests).

## From Phase 4.17.4 (multi-source UX and retrieval hardening)

| # | Finding | Impact | Notes |
|---|---|---|---|
| 32 | No frontend surface added in 4.17.4 has been rendered in a browser: the multi-select picker, the source panel, the add/remove flow and the document-labelled citations are verified by typecheck, ESLint and a production build only. | A layout or focus defect in the new panel would not be caught by any check that ran. | Playwright cannot run: no browser binary is installed and downloading one is forbidden. Drive the panel once in a browser before release. |
| 33 | Removing a source detaches it from the course but leaves its stored chunks and page text in the database. | The store keeps text for a document the course no longer teaches from. | Deliberate: history and other courses may cite it, and deletion belongs to the knowledge base. `remove_source` never touches the PDF. |
| 34 | Detaching a document from an approved or published revision is refused (`revision_locked`); there is no re-draft flow. | Changing the sources of an approved course means starting a new course. | Protects citations a learner may already be working through. A "detach and re-draft" flow is a product decision for a later phase. |
| 35 | Retrieval quality is measured on a seven-query synthetic corpus in three scripts (English, German, Persian). | The metrics (Recall@5, Precision@5, MRR, nDCG@3 all 1.0) do not predict behaviour on a real 600-page textbook. | The corpus is built from facts that appear exactly once, so a hit is unambiguous. A real-book corpus needs documents this phase may not use. |
| 36 | German compounding is a documented miss: `Datenbanknormalisierung` retrieves nothing. | A German learner searching a compound word gets no evidence. | Recorded as a passing test that asserts the miss, not as a fix. Decompounding or a semantic index is a separate decision. |
| 37 | Coverage numbers can now read lower than before, because a section with no matching term is reported as empty instead of being padded with an unrelated chunk. | Existing UI copy that implies "complete" coverage may overstate what is shown. | This is the intended correction: the earlier number was inflated. Re-read any "complete" copy against the four coverage numbers. |

## From Phase 4.17.3 (persistent evidence retrieval)

| # | Finding | Impact | Notes |
|---|---|---|---|
| 25 | Re-chunking is whole-document: a structure change re-reads and rebuilds that source version's chunk set once. | A large book pays one full read after a structural edit. | Idempotent, resumable and verified by count; incremental re-chunking is an optimisation, not a correctness gap. |
| 26 | Retrieval is BM25 lexical matching, not semantic search. | A paraphrase, or a synonym the book never uses, will not retrieve the right passage. | Deliberate: no embedding provider is approved and no model may be downloaded. See the phase record §9. |
| 27 | Multi-source works at the service and API boundary but has no UI: `SourcePanel` renders only the first document and there is no picker to add a second. | Combining two PDFs currently means calling the API directly. | **Closed in 4.17.4.** `CourseFactoryPage` selects up to four documents at creation, and `SourcePanel` lists every source with its own page outcomes, adds one and removes one under an inline confirm. The surface itself has no browser evidence (finding 32). |
| 28 | Chunk text is stored verbatim in SQLite, so the chunk store is as sensitive as the source PDF. | Anyone who can read the workspace file can read source text. | Inherits existing workspace file permissions; no additional encryption is claimed. |
| 29 | Generation is deliberately allowed while the structure still needs review; only approval and publication are gated. | A user can generate an outline before confirming section boundaries. | Documented decision (phase record §19): the draft is what the reviewer judges. Gating generation too is a small change if wanted. |
| 30 | Chunks of a section that is later excluded stay stored. | Storage grows with excluded material, and its text remains on disk. | Intentional: historical revisions may cite it. Retrieval and generation never use an excluded section. |
| 31 | The vitest, node and Playwright suites are still unrun (carried finding 22), and the new evidence panel has no browser or screen-reader evidence. | A frontend regression outside typecheck/build would not be caught. | Run `npm run test:unit` before release and drive the panel once in a browser. |

## From Phase 4.17.2 (whole-book processing and sectioning)

| # | Finding | Impact | Notes |
|---|---|---|---|
| 17 | Generation is still single-source. Sections, chunks and citations carry `kb_ref` + `document_key` + digest, so two documents cannot be confused in storage, but `OutlineRequest.pages`/`LessonRequest.pages` are keyed by page number alone. | A course cannot yet be built from two PDFs, and two books that both have a page 7 would be indistinguishable to a generator. | **Closed in 4.17.3.** Generation requests now carry `SourcePage` values (`kb_ref`, `document_key`, `page`), citations resolve per document, and two books that both have a page 7 are distinguishable end to end (tested). Still open: a UI for adding the second document (finding 27). |
| 18 | The new `BookStructurePanel` has no browser or screen-reader evidence, and its 30 new German/Persian strings have never been rendered. | Range inputs in a narrow column, or long German labels, could break a layout that typechecks fine. | Typecheck, ESLint and the production build pass; that is not a visual check. |
| 19 | Chunks are computed, deterministic and provenance-complete, but not persisted or used as retrieval units by generation. | Long books still send representative pages, not retrieved chunks, so quality is page-sampled rather than search-driven. | **Closed in 4.17.3.** Chunks are stored against the source version, verified by count, retrieved per section and recorded on the revision as an evidence pack. Retrieval is lexical, not semantic (finding 26). |
| 20 | The heading heuristic for structure detection has only been exercised on synthetic books; only the bookmark path has realistic evidence. | On a real textbook without an outline, sections may be coarse or per-page. | Low confidence is reported as `low` and the structure is editable, so the failure mode is reviewable rather than silent. |
| 21 | `structure_state` is advisory: generation proceeds on a detected structure, and only gaps/overlaps and unprocessed pages block approval. | A user can generate before explicitly approving the structure. | A product decision, not a technical limit; making approval mandatory is a small change if wanted. |
| 22 | The full vitest suite was not run in this phase (it takes ~13 minutes here and exceeded the command window), and no dedicated web test exists for the Course Factory surfaces. | Frontend regressions outside typecheck/build would not be caught. | Run `npm run test:unit` before release; add component tests for the panel. |
| 23 | `de-AT` (924 keys) and `fa-IR` (922 keys) gaps are unchanged; parity and audit still exit 1. | Two locale gates stay red for reasons older than this phase. | Measured against `35ab3ef7a`: the new strings added no new gaps. |
| 24 | Whole-book extraction is synchronous within a request chain (bounded batches, persisted each call), not a background worker. | A 600-page book needs many client calls; it resumes correctly but is not unattended. | Deliberate: no new job queue. A worker would be a separate, reviewed change. |

## From Phase 4.16.7 (learning journey completion & Windows reliability)

| # | Finding | Impact | Status in 4.17 |
|---|---|---|---|
| 1 | The approved-AI-draft → practice-session chain has never been driven as one journey. Draft approval and the Practice lifecycle each have separate evidence. | An integration defect between them would go unnoticed. | **Still open.** Course Factory does not use question drafts, so it neither depends on nor closes this. |
| 2 | Dito selected-text hand-off is unverified in the packaged browser. | A notebook-to-practice path may be broken in the UI. | **Still open.** Not touched. |
| 3 | Draft Review RTL is unverified (Persian). | Persian learners may see a broken layout on that surface. | **Still open.** Course Factory also has no browser verification (§14 of the 4.17 record). |
| 4 | The Playwright browser journey skips when Chromium is absent; no browser binary is downloaded by policy. | Automated browser evidence is opt-in and currently absent. | **Still open.** 4.17 added no browser test. |
| 5 | The reported Windows Calendar 500 was not reproduced with the backend available; a 500 was reproduced only when the Next proxy's backend was deliberately stopped (`ECONNREFUSED`). No timezone fix was justified. | The proxy reports an upstream outage as a bare 500 instead of 502/503. | **Still open.** Deliberately unchanged: it affects every proxied route and is its own decision. |
| 6 | Full Vitest, Node, pytest and Production Build results were not established by 4.16.7. | Unknown regressions outside the suites that were run. | **Still open.** 4.17 ran only the suites listed in its §13; `vitest` and `npm run build` were not run. |

## From Phase 4.17.1 (Course Factory UX, source readiness, revision reliability)

| # | Finding | Impact | Notes |
|---|---|---|---|
| 12 | No automated browser test covers the Course Factory surfaces. The journey was driven manually; Playwright's synthetic click reached the button but produced no request on several actions, so those used DOM clicks. | A future regression in the UI would not be caught automatically, and the manual evidence cannot be replayed in CI. | Needs either an installed browser binary or a decision to allow one download; the click interception itself needs a separate look at the dev overlay. |
| 13 | The `preparing` source state was never observed live — the test upload became `ready` immediately — so the polling path is covered only by unit tests. | A timing bug in bounded polling could hide behind passing tests. | Reproduce with a large or slow upload once such a fixture exists. |
| 14 | German (`de`, `de-AT`) Course Factory copy is added but the layout was never rendered in a browser; only Persian RTL was checked. | Long German labels may overflow where Persian did not. | Visual check of `de-AT` on the review and lesson screens is still owed. |
| 15 | `npm run test:node` was not run in 4.17.1, and the vitest run reported 36 `Worker forks emitted error` entries with no failing test. | Node-side suites and the worker-fork errors are unverified. | Compare against a baseline run before treating the fork errors as environmental. |
| 16 | Superseded lesson drafts accumulate in a revision until explicitly discarded or the revision closes; there is no automatic cap. | A heavily revised course can grow without bound. | Deliberate (nothing is deleted implicitly); a future cap must be an explicit owner action. |

## From Phase 4.17 (AI Course Factory)

| # | Finding | Impact | Notes |
|---|---|---|---|
| 7 | Course Factory UI (list, review, approval, Persian RTL) has no browser evidence. | A rendering or interaction defect on the new surfaces would be invisible to the test suite. | **Partly closed in 4.17.1.** The full journey and Persian RTL were driven in the packaged browser (§4–5 of that record). No automated browser test exists, and Playwright's synthetic clicks were swallowed on some buttons, so part of it used DOM clicks. |
| 8 | A knowledge-base upload indexes without an embedding model only as a *failure* (`No active embedding model is configured`). Course Factory reads native page text, so it works, but `/api/course-factory/sources` can be transiently empty right after an upload while the KB entry is still registering. | A learner who selects a course source immediately after uploading may not see the document yet. | **Closed in 4.17.1.** `/sources` now reports `ready`/`preparing`/`unreadable` with reason codes plus a separate index state, and `/sources/pending` drives bounded polling, so a document that is not usable yet is listed rather than dropped. The indexing failure itself is unchanged and still reported truthfully. |
| 9 | `npm run i18n:check` exits 1 on `main` (parity and audit both). | The locale gate is red independently of any change. | **Still open, re-measured in 4.17.1** against a clean worktree at `821a782b`: de-AT 924 keys missing (82.3%), fa-IR 922 missing (50.3%). After 4.17.1 the same keys are missing but coverage rose to 82.6% / 51.0%, and the audit reports no course-factory finding. Re-measured in 4.17.2 at `35ab3ef7a`: de-AT 924 keys missing (86.3%), fa-IR 922 (86.4%), de/zh/en 100%; the 30 new strings introduced no new gaps, and both gates still exit 1. |
| 10 | Course generation is PDF-only and one source per course. | Long or multi-format sources produce a partial course. | **Page limit closed in 4.17.2**: every page is read in bounded batches, structure is detected from bookmarks/headings, modules map to sections and lessons read their own chapter; see `PHASE_4_17_2_WHOLE_BOOK_PROCESSING.md`. Still open: one source per course (finding 17) and non-PDF formats. |
| 11 | No live generation provider is approved for Course Factory; only `deterministic-test-fake` exists. | There is no real model to evaluate for quality. | Requires the owner decisions listed in the 4.17 record §10. Unchanged by 4.17.1. |
