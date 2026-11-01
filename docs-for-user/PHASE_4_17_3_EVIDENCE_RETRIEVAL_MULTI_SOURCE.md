# Phase 4.17.3 — Persistent Evidence Retrieval, Multi-Source Grounding

**Status: PARTIAL.** Chunks are durably stored and verified, generation is driven
by retrieval instead of page sampling, and a course can combine several PDFs
without confusing their page numbers. Two things remain unproven: the new
evidence panel has never been rendered in a browser, and the full Vitest/Node
suites were not run. Multi-source is implemented and tested at the service and
API boundary but has no source-picker UI yet, so the only way to add a second
document today is the API.

| | |
|---|---|
| Start commit | `8e3a6806502f078bfac2e20b2e878eef3e815f0e` (`main` = `origin/main`, clean) |
| End commit | recorded by a follow-up documentation commit; a commit cannot contain its own id |
| Upstream | `v1.7.1` (`f7aed0744`); 42 ahead / 0 behind before this phase; nothing merged |
| Upstream push sentinel | `https://invalid.invalid/DO-NOT-PUSH.git` (unchanged) |

---

## 1. Verified starting point and end state

Checked before editing, not taken from the report:

* `main` = `origin/main` = `8e3a68065`, worktree clean, no untracked leftovers.
* `origin` = `https://hassanbht@github.com/hassanbht/SmartTutor.git`; `upstream`
  fetches GitHub and pushes to the sentinel above.
* `git fetch upstream --tags` → highest tag still `v1.7.1`; `upstream/main` is
  `f7aed0744`. No upstream release was integrated: there is nothing new, and the
  product's pin is deliberate.

## 2. Prerequisite assessment — Phase 4.17.2

Re-verified against the code, not the report:

| 4.17.2 claim | Verdict |
|---|---|
| Outline and lesson page selection fixed | Holds — generation was reading whole sections |
| Module count no longer decides page count | Holds — `module_count` only bounds modules |
| Batched reading past the 24-page ceiling | Holds — `sources.read_page_texts` |
| Page-level outcomes, resumable extraction | Holds — `DocumentManifest` persisted per batch |
| Bookmark/heading structure detection | Holds — `structure.detect` |
| Manual corrections survive reprocessing | Holds — detection returns early when sections exist |
| Deterministic, page-aware chunks | Holds — `chunks.build`, ids stable per digest/section/ordinal |
| **Chunks persisted** | **Did not hold.** `chunks.py` had no caller that stored anything. The module computed chunks and a test called it; no production path wrote them down. |
| **Generation used chunks** | **Did not hold.** `_outline_pages`/`_lesson_pages` sampled pages. |
| **Multi-source** | Deferred in 4.17.2; still page-number-keyed. |

So the honest state at the start of this phase was: chunks existed as a pure
function with tests, and generation never used them. That is what this phase
changes.

## 3. Gaps found, in the order they mattered

1. `chunks.py` was unreachable from any service path: no persistence, no reader,
   no retrieval, no consumer.
2. Generation requests carried `dict[int, str]` — a page number and its text,
   with no document identity, so two books could not be told apart.
3. `Evidence` had `kb_ref` and `document_key` but citations were resolved against
   "the" source (`_resolve_source_pin`), which assumed exactly one document.
4. Coverage reported two numbers; there was nothing between "page read" and
   "section cited" — no notion of whether a section was even searchable.
5. `structure_state` was advisory; nothing server-side refused an approval on an
   unreviewed structure.
6. `BookStructurePanel` had no browser evidence, and the vitest suite still had
   not been run.

## 4. Upstream check

`v1.7.1` remains the newest stable release. Nothing was merged; no upstream change
affects this workstream, which is product-side.

## 5. Files

**Added**

* `deeptutor/learning/course_factory/retrieval.py` — BM25 ranking, section-aware
  assembly, `EvidencePack`, chunk resolution.
* `web/components/course-factory/LessonEvidence.tsx` — per-lesson evidence panel.
* `deeptutor/learning/tests/test_course_factory_evidence.py` — 20 tests.

**Modified**

* `models.py` — `SourcePage`, `SourceIdentity`, `ChunkManifest`,
  `EvidencePackRecord`, `SourceChunk.text`, `CourseRevision.evidence_packs`,
  `CourseRevision.structure_revision`.
* `chunks.py` — `CHUNKER_VERSION`, versioned ids, chunk text.
* `store.py` — `chunks` and `chunk_manifests` tables plus read/write/count APIs.
* `service.py` — chunk persistence, retrieval-driven outline and lessons,
  multi-source identity, four coverage dimensions, review gates,
  `add_source`, `persist_chunks`, `lesson_evidence`.
* `generator.py` — requests carry `tuple[SourcePage, ...]`; fenced prompts name
  each page's document; the test generator cites `(document, page, quote)`.
* `api/routers/course_factory.py` — `/chunks`, `/sources`, `/lessons/{id}/evidence`.
* `web/lib/course-factory-api.ts`, `CourseReview.tsx`, 5 locale catalogs.
* The three older test files: structure approval is now explicit before an
  outline approval, which is the behaviour change, not a test relaxation.

## 6. Persistent chunk storage

Same database, same conventions as `deeptutor.learning.storage`: a workspace
SQLite file (`course_factory.sqlite3`), WAL, one transaction per write. No second
storage engine, no cache, no background worker.

```sql
chunks(
  chunk_id PRIMARY KEY, owner_scope, kb_ref, document_key, source_digest,
  section_id, ordinal, chunker_version, extraction_fingerprint,
  structure_revision, pages_json, spans_json, chars, text, created_at,
  UNIQUE(kb_ref, document_key, source_digest, section_id, ordinal, chunker_version)
)
chunk_manifests(
  kb_ref, document_key, source_digest, chunker_version, owner_scope,
  extraction_fingerprint, structure_revision, expected_chunks,
  persisted_chunks, complete, updated_at,
  PRIMARY KEY(kb_ref, document_key, source_digest, chunker_version)
)
```

`owner_scope` is the resolved workspace path, and every read filters on it, so a
chunk query cannot reach another account's rows even if a chunk id is guessed.
The workspace path is also what makes isolation structural rather than a check
someone can forget.

## 7. Chunk identity and uniqueness

`chk_<sha256(digest:document_key:section:ordinal:vVERSION)[:12]>_<ordinal:04d>`

* **Source version** is the SHA-256 of the PDF file, computed at pin time.
* **Document key** is in the hash because two documents can hold identical bytes;
  identity must not merge them.
* **Chunker version** is in both the hash and the unique constraint: a rule
  change writes a new set beside the old one, so revisions that cite the old ids
  keep resolving.
* **Extraction fingerprint** is a hash over every page's `(page, state, chars)`,
  so a re-extraction that changed any outcome is visible on the row.

Idempotency is the primary key plus `INSERT OR IGNORE`: repeating a job delivery
writes nothing. Correctness is the count check: the manifest is only marked
complete when the persisted count matches the expected count for that version.

## 8. Page-level provenance

A chunk stores one `PageSpan(page, start, end)` per contributing page, so the
third page of a four-page chunk is addressable. `EvidenceHit.page_slices()`
reconstructs `(document, page, text)` from those spans, and that is what the
generator receives — which is why a quote taken from the middle of a chunk still
verifies against the page it came from rather than against the chunk's first page.

No chunk stores only a starting page; that was the failure mode this design
exists to avoid.

## 9. Retrieval algorithm and its limits

BM25 over the section-scoped chunk corpus: `k1 = 1.2`, `b = 0.75`, IDF from the
chunks in scope, tokens lowercased and stopword-filtered (English and German),
minimum length 2, no stemming.

What it is: **lexical matching**. It cannot find a synonym the source never
wrote, it has no notion of pedagogy, and it is not tuned against an evaluation
set — because this product has no course-relevance evaluation set, and claiming
otherwise would be a false statement about quality.

What it is not: a network call, an embedding, a model download, or a claim of
semantic search. Ranking is deterministic for the same inputs, which is what
makes a resumed generation reproduce the same evidence.

## 10. Retrieval scope and the starvation problem

Scope is `(owner, pinned source version, selected sections)`. Excluded sections
are removed before retrieval, never ranked and filtered afterwards.

The important property is the assembly order:

1. rank chunks **within each section**;
2. take each section's best hit, then each section's second, and so on
   (round-robin), up to the pack budget;
3. then apply the character budget, dropping the lowest-ranked surplus.

A single global top-K would have returned the strongest early chapters and
silently omitted later ones — page sampling under a new name. Round-robin means
every section that has chunks puts evidence forward before any section
contributes a second. A section with **no** chunks is not hidden: it appears in
`sections_without_evidence` and in coverage, which is how the UI can say "this
chapter has no searchable text" instead of quietly skipping it.

Ties are broken by `(score, ordinal)`; pages are then sorted by document order
and page number before being handed to the generator, so a book is read in book
order and a bounded selection can still reach each document's last page.

## 11. Evidence packs

`retrieval.EvidencePack` is the unit a generation request receives:

| Field | Meaning |
|---|---|
| `query` | what was asked of the retriever |
| `hits` | chunk id, document, digest, section, pages, spans, score |
| `pages` | `(document, page, text)` slices, source-ordered |
| `sections_considered` / `sections_with_evidence` / `sections_without_evidence` | scope and its gaps |
| `sources` | `(kb_ref, document_key, digest, title)` |
| `reduced`, `omitted_chunks` | a budget cut, recorded rather than hidden |

`pack.record()` produces the durable `EvidencePackRecord` stored on the revision:
chunk ids, section ids, source identities, character and page counts, and whether
the pack was reduced. It stores **no text** — the text stays in the chunk store
against the source version, so the record cannot drift from the evidence.

`MAX_PACK_CHARS = 60_000` and `MAX_PACK_CHUNKS = 36`. When the budget cuts a pack
the omission count is recorded and shown; nothing is dropped silently.

## 12. Outline generation integration

`generate_outline` now does: verify digest → ensure extraction → detect structure
if absent → **ensure chunks** → retrieve over all selected sections → generate →
validate citations → record the pack.

Removed production paths (not kept as fallbacks):

* `service._outline_pages` — sampled representative pages;
* `service._section_pages` — the sampler underneath it;
* `service._lesson_pages` / `MAX_PAGES_PER_SECTION_PICK`.

`_spread` survives only inside the deterministic test generator, where it spreads
the *evidence already selected* rather than choosing source content.

Module count is `min(len(selected sections), 12)`: a course-structure limit, never
a source limit.

## 13. Lesson generation integration

Per module: resolve its sections (`section_ids`, falling back to its cited pages),
build a query from title + purpose + objectives + concept names, retrieve within
those sections only, and generate from the resulting pack.

A lesson for chapter 9 can no longer be written from chapter 1 because chapter 1
is not in its scope. A lesson with no evidence refuses with `retrieval_empty`
rather than generating from nothing.

## 14. Removal of page-sampling fallbacks

| Path | Before | Now |
|---|---|---|
| Outline input | 24 evenly sampled pages | retrieved chunks of every selected section |
| Lesson input | ≤8 pages of its chapter | retrieved chunks of its sections |
| Multi-source | impossible | per document, per page, per digest |
| Fallback when no chunks | sampled pages | `retrieval_empty` refusal |

The UI's page previews are untouched: a preview may sample; generation may not.

## 15. Composite source identity

`(owner_scope, kb_ref, document_key, source_digest, page)` — never a bare page
number, never a filename alone. `SourcePage` carries `document_key`; `Evidence`
carries `kb_ref` + `document_key`; `SourceChunk` and `BookSection` carry all
three; `EvidencePackRecord.sources` lists the identities a pack drew on.

A generator that cites a document the course does not hold gets its citation
stored with `problem = "unknown_document"` and unverified, so the reviewer sees
the proposal and the approval gate refuses it.

## 16. Multiple-source behaviour

`create_course` opens with one document; `add_source` adds up to four
(`MAX_SOURCES`). Each keeps its own pin, digest, page count, manifest, structure
revision, section ids and chunks. Sections from both documents are selected
together, retrieval groups them by document and page, and a module's
`section_ids` may span documents.

Generation verifies **every** pinned digest before running, so a change to either
document stops the whole generation rather than half-succeeding.

## 17. Citation resolution

`lesson_evidence(store, course, lesson_id)` returns, per citation: block id,
evidence id, document key, source title, page, quote, verification verdict and
problem, section id, and the ids of the stored chunks whose page list contains
that page. It resolves only within the caller's store, so an evidence id from
another account resolves to `chunk_ids: []`.

## 18. Coverage: four dimensions, never merged

| Dimension | Question | Reported as |
|---|---|---|
| `processing` | does every page have a terminal outcome? | per document: extracted/blank/no_text/failed/pending, unreadable page numbers |
| `chunks` | is every selected section represented by stored chunks? | per source: expected vs persisted, complete, sections without chunks |
| `retrieval` | can each selected section supply evidence at all? | selected / searchable / without chunks, ratio |
| `educational` | does the outline draw on each selected section? | represented vs not, per section, from verified citations |

`representation` lists every considered section with `represented` /
`not_represented` and whether it has chunks at all. Extracting a page never
increments educational coverage.

## 19. Structure-review policy

**Enforced on the server** at `approve_outline` and `publish`, not in the UI:
`structure_review_required` when `structure_state == "needs_review"`.

Generation is deliberately **not** gated. A draft outline is the artefact a
reviewer needs in order to judge whether detected boundaries are right; requiring
approval before any outline exists would ask them to review page ranges in the
abstract. What is protected is the thing that matters — nothing unreviewed can be
approved or published.

Ordering matters and was fixed during this phase: the source digest is verified
*before* the review gate, so a changed document reports `source_changed` (and the
revision is marked stale) rather than hiding behind a missing approval.

A revision records the `structure_revision` it was approved against, and
publication refuses with `structure_changed` if the structure moved on afterwards.

## 20. UX changes

* `LessonEvidence` (new): per lesson, in source order — source title, page,
  section, stored chunk count, the quote, and the verification verdict. Collapsed
  by default and fetched on open, so a twelve-lesson review page does not read the
  chunk store twelve times.
* Citations show their document. A `Page 7` chip in a two-document course is now
  accompanied by the source it belongs to.
* Coverage figures in `BookStructurePanel` come from the extended payload.
* `LessonEvidence` states: loading, load failure, no pack, no citations, no
  supporting chunk, verified, unverified with its problem code.

Not done: a source picker for adding the second PDF (API only), and any UI for
browsing chunks directly.

## 21. Browser verification

**None.** No browser was driven for this phase and no screenshot exists. What is
verified about the UI: it typechecks, it lints, it builds, and the payload it
reads is asserted by 20 backend tests at the service boundary. That is not visual
verification and is not described as such.

Blocker: no browser binary is installed for automation here, and downloading one
is forbidden by this phase's own constraints.

## 22. Persian RTL and German localization

+10 strings in all five catalogs (`en`, `de`, `de-AT`, `fa-IR`, `zh`), translated
rather than copied. The panel uses logical properties (`ms-`) and normal flow, so
RTL mirrors without a second stylesheet. **Not rendered** in either language.

## 23. Accessibility

The panel is a native `<details>`/`<summary>` — keyboard-operable and announced
without extra ARIA; the loading state is `role="status"`, the failure state is
`role="alert"`, quotes are `<q>`, and the chunk count is text rather than colour.
Heading order follows the lesson card. **Not verified with a screen reader.**

## 24. Tests: commands and counts

```
.venv-e2e/Scripts/python.exe -m pytest \
  deeptutor/learning/tests/test_course_factory.py \
  deeptutor/learning/tests/test_course_factory_reliability.py \
  deeptutor/learning/tests/test_course_factory_whole_book.py \
  deeptutor/learning/tests/test_course_factory_evidence.py -q
→ 109 passed, 1 warning in 27.43s
```

42 (4.17) + 23 (4.17.1) + 24 (4.17.2) + 20 (new) = **109 passed, 0 failed,
0 skipped**.

The new file covers: persistence and count verification; idempotent re-persist;
stable versioned ids; two chunker versions coexisting; cross-account chunk
isolation; late-section retrieval; no section starved by a global ranking;
excluded sections never retrieved; deterministic retrieval; page slices keeping
their page; the outline recording its chunks; evidence reaching the book's last
page; lesson citations resolving to chunks; another account resolving to nothing;
a late lesson staying inside its own sections; two documents with identical page
numbers staying distinct; every evidence row naming a real document; four
coverage dimensions; approval refused while the structure needs review, then
allowed after approval; approval refused with an incomplete chunk checkpoint.

## 25. Full Vitest and Node suites

**Not run.** The vitest suite takes roughly 13 minutes on this machine and
exceeded the command window in the previous phase; `npm run test:node` was not run
either. Neither is evidence of passing. Both remain open (finding 22 in
`CARRY_FORWARD_FINDINGS.md`).

## 26. Typecheck, lint, build, i18n

| Check | Result |
|---|---|
| `npm run typecheck` | exit 0 |
| `npx eslint` (changed files) | exit 0 after one real fix (a fetch in an effect) |
| `npm run build` | exit 0 |
| `npm run i18n:parity` | exit 1 — pre-existing, see below |
| `npm run i18n:audit` | exit 1 — pre-existing |
| full vitest / node / Playwright | NOT RUN |

The i18n gates were already red before this phase. The 10 new strings were added
to all five catalogs, so no new gaps were introduced; the pre-existing `de-AT` and
`fa-IR` gaps are unchanged in kind.

## 27. Existing failures versus introduced failures

* `test_assessment.py::test_old_submission_retry_cannot_overwrite_newer_answer`
  — pre-existing and flaky; reproduced in a clean worktree at `35ab3ef7a` during
  4.17.2 and **not** touched here. Not counted as a pass.
* No new test failure was introduced. The 29 failures that appeared when the
  review gate landed were the older tests approving an outline on an unreviewed
  structure: the tests now record the approval explicitly, and two others were
  rewritten because the sampler they called no longer exists.
* One genuine regression was found and fixed by the tests: ordering a pack by
  ranking meant the book's last page was no longer last, so a bounded spread could
  not reach it. Packs are now source-ordered.

## 28. Security and ownership results

* Every chunk read filters on `owner_scope`; a second store returns zero chunks
  and empty lists (tested).
* `lesson_evidence` resolves only inside the caller's store; another account's
  store yields empty `chunk_ids` (tested).
* Generation re-verifies every pinned digest before running, so a changed source
  fails the job with `source_changed` and leaves no partial content (tested).
* Citations naming an unknown document are stored unverified and cannot be
  approved.
* Source text remains data: it is fenced per page, the policy canary is still
  checked, and page text never selects a tool, path or provider.
* Audience unchanged (`adults_only`); no new surface of any kind.
* Provider gate unchanged: `deterministic-test-fake` is refused in production
  twice over.

## 29. Provider and production limitations

Retrieval is provider-independent and works with no credential. **No semantic
generation was verified**, because no approved provider exists: the deterministic
test generator proves the pipeline, not the pedagogy. The retrieval and evidence
layer may be called production-ready; the generation quality may not.

## 30. Outstanding gaps

1. Chunks are stored but not re-chunked incrementally: a changed structure
   re-reads the affected document once. Bounded and resumable, but not cheap.
2. Retrieval is lexical only; synonyms and paraphrase are out of reach until a
   local index is approved.
3. Multi-source has no UI: adding a second PDF means calling the API, and
   `SourcePanel` still shows only the first document.
4. Full vitest/node suites unrun; no browser or screen-reader evidence.
5. `structure_state` still allows generation on an unreviewed structure by
   design; only approval and publication are gated.
6. Chunk text is stored verbatim in SQLite. That is required for retrieval, and it
   means the store is as sensitive as the source document — it inherits the
   workspace's file permissions and nothing more.

## 31. Provider confirmation

No real provider, API key, external AI service, embedding service, OCR model,
browser binary, ASR, TTS or avatar provider was used, read or configured. No
network call is made by retrieval, chunking, persistence or generation in tests.

## 32. Commit, merge, push, remote verification

| End commit | `32145f310317f142dabeac1d50c9fa62c4341854` |
| Branch | `feat/phase-4.17.3-evidence-retrieval`, fast-forwarded into `main` |
| Push | `origin` only; `main` = `origin/main` verified afterwards |
| Upstream push sentinel | `https://invalid.invalid/DO-NOT-PUSH.git`, unchanged |

The end-commit hash is recorded by a follow-up documentation commit, because a
commit cannot contain its own id.
