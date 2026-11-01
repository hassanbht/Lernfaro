# Phase 4.17.4 — Multi-Source Course Factory UX, Retrieval Quality, Provenance Hardening

**Status: PARTIAL.** A course can now be built from up to four PDFs in the UI,
each source can be listed with its own page outcomes, and a document can be
detached from a draft. Retrieval no longer invents evidence to fill a section,
and its quality is measured over a controlled multilingual corpus instead of
asserted. Three things remain unproven: no frontend surface has been rendered in
a browser, the Vitest/Node suites were not run, and retrieval is still lexical.

| | |
|---|---|
| Start commit | `41abe7193` (`main` = `origin/main`, clean) |
| End commit | recorded by a follow-up documentation commit; a commit cannot contain its own id |
| Upstream | `v1.7.1` (`f7aed0744`); 44 ahead / 0 behind before this phase; nothing merged |
| Upstream push sentinel | `https://invalid.invalid/DO-NOT-PUSH.git` (unchanged) |

---

## 1. Verified starting point and end state

Checked before editing, not taken from the previous report:

* `main` = `origin/main` = `41abe7193`, worktree clean, no untracked leftovers.
* `origin` = `https://hassanbht@github.com/hassanbht/SmartTutor.git`; `upstream`
  fetches GitHub and pushes to the sentinel above.
* `git fetch upstream --tags` → highest tag still `v1.7.1`; `upstream/main` is
  `f7aed0744`, 44 commits behind `main`. No upstream release was integrated:
  there is nothing new, and the product's pin is deliberate.

End state: 11 files changed (+632/−74) plus two new test modules (573 lines),
all frontend gates green, 134 backend tests green, and a documented set of
things this phase does not do.

## 2. Prerequisite assessment — Phase 4.17.3

Re-verified against the code, not the report:

| 4.17.3 claim | Verdict |
|---|---|
| Chunks stored against the source version and verified by count | Holds — `store.put_chunks`/`chunks_for_source`, count-verified on write |
| Retrieval is section-scoped and interleaved | Holds — `retrieval.retrieve` builds per-section packs |
| Evidence packs recorded on the revision | Holds — `evidence_packs` with per-pack `sources` |
| Requests carry `kb_ref` + `document_key` + `page` | Holds — `SourcePage` everywhere |
| Structure gates at approve/publish only | Holds — `structure_review` blocks those two transitions |
| **Multi-source is usable** | **Did not hold.** `SourcePanel` rendered `course.sources[0]`. There was no picker and no way to remove a document, so the second PDF was reachable only with `curl`. |
| **Every section gets evidence** | **Did not hold.** Retrieval padded a section with its highest-scoring chunk even at score 0, so a section that matched nothing was still handed a passage. Coverage read as complete while some of it was unrelated. |

So the honest state at the start of this phase was: the backend could store and
retrieve for several documents, the UI could use only the first, and the
retrieval pack was padded to look complete. Both are what this phase changes.

## 3. Gaps found, in the order they mattered

1. Padding: `chunks_for_section` fell back to an unfiltered best-scoring chunk, so
   an irrelevant passage could become the "evidence" for a section.
2. `create_course` took one document; adding a second was a separate call that
   could fail after the course already existed.
3. There was no removal path at all: a wrongly pinned document was permanent.
4. `SourcePanel` showed one title, one page count and one digest — no per-document
   page outcomes, even though the manifest already had them.
5. A citation chip read `page 7` with no document, which is ambiguous the moment
   two books are combined.
6. Retrieval quality had never been measured against a known answer.

## 4. What "multi-source" means here: the course is the unit

A `Course` holds one to four `SourcePin`s. Its sections, chunks, outline and
citations all carry `(kb_ref, document_key, source_digest)`, so two books that
both have a page 7 are distinct objects rather than a collision. The library —
`KnowledgeBase` documents and their stored chunks — is shared, unaffected and
never owned by a course. A course is one *reading* of documents the account can
already open.

That distinction decides everything in §§5–8: the course is mutable, the library
is not, and no course operation may reach into the library.

## 5. Why creation is atomic

`create_course(store, kb_ref, document_key, sources=[...])` pins all documents in
one store mutation. The alternative — create, then `POST /sources` per extra
document — leaves a partially built course behind when the second pin fails
(unreadable document, missing manifest, digest mismatch).

The test that holds this is `test_a_document_the_account_cannot_read_creates_no_course`:
after a refused second pin, `store.list_courses() == []`. Note the ordering
inside the mutation: every candidate is resolved and its digest computed *before*
anything is written, so failure is a no-op rather than a rollback.

## 6. The source limit, and why the server owns it

`MAX_SOURCES = 4` in the service; the request model caps the extras at three
(`Field(max_length=3)`, plus the primary document); the UI mirrors the number
only to disable checkboxes. Four documents is a working bound, not a law: each
source costs a full extraction pass, and a pack that names five books is no
longer a pack a reviewer can check by hand.

The same document twice is one source (`test_the_same_document_twice_is_one_source`),
and adding an existing source is idempotent
(`test_adding_a_source_again_is_idempotent`) — a double click must not produce a
duplicate pin or a second copy of every section.

## 7. Removal is not deletion

`remove_source` detaches a document from the course. It does **not** delete the
PDF, its page text or its stored chunks. Verified by
`test_removing_a_source_keeps_the_pdf_and_its_chunks`: the file still exists on
disk and `chunks_for_source` returns the identical chunk ids before and after.

What removal does change, all in one mutation:

* the pin is dropped from `course.sources`;
* that document's sections and manifest entry are dropped;
* `structure_revision` is bumped, because the book's shape changed;
* the current revision's outline modules are cleared — a module may not outlive
  the document it was built from — and its `status_reason` becomes
  `source_removed`;
* evidence and evidence packs are **kept**, because a reviewer already saw those
  citations and history is not rewritten;
* lessons from the affected outline are marked `superseded` with reason
  `source_removed` rather than deleted.

Two refusals are deliberate: `last_source` (a course with no documents is not a
course) and `revision_locked` (below).

## 8. Why removal is draft-scoped

An approved or published revision is an artifact a learner may already be
working through. Letting a source disappear underneath it would invalidate every
citation the lesson shows without any reviewer action, so `remove_source`
refuses with `revision_locked` when the current revision is approved or
published (`test_an_approved_or_published_revision_keeps_its_sources`).

The consequence is honest but blunt: to change the documents of an approved
course, the owner must start a new course. A "detach and re-draft" flow is a
product decision for a later phase, not something this phase fakes.

## 9. Backend surface

| Layer | Change |
|---|---|
| `service.create_course` | `sources=[{kb_ref, document_key}]`, resolved and pinned atomically before any write |
| `service.remove_source` | New; draft-scoped, keeps library and history (§7) |
| `service.allowed_actions` | `remove_source` offered only when more than one source exists |
| `CreateCourseRequest` | new `sources` field, `max_length=3` |
| `DELETE /courses/{id}/sources/{document_key}` | New; returns the updated course |
| `POST /courses/{id}/sources` | Unchanged in behaviour; still refuses a fifth document |

Every read stays owner-scoped. `test_another_account_cannot_remove_a_source`
exercises the second-store case and gets `CourseNotFound`, not a silent success.

## 10. Frontend: choosing documents at creation

`CourseFactoryPage` replaces the single-select with a checkbox list
(`SourceOption[]`), showing `{{count}} of {{max}} selected`, disabling further
boxes at the limit, and passing `sources:` to `onCreate`. The primary document
stays first, so the server-side shape is unchanged for the one-document case.
Non-ready documents remain selectable with the existing note that they are read
page by page until their index is ready; the picker does not hide them.

## 11. Frontend: the source panel

`SourcePanel` now lists every source with its title, page count, pinned digest
prefix and that document's own readable/unreadable counts from the manifest —
which is the only place a per-document outcome was already known and unused.

Add: the picker loads on the owner's click, not on mount, so opening a course
does not read the whole knowledge-base inventory. Only `ready` documents the
course does not already hold are offered.

Remove: an inline confirm (`role="group"` labelled *Remove document*) states
what removal does — *"Removing it keeps the PDF in your knowledge base and
clears any outline built from it."* — before calling `removeCourseSource`. The
control is hidden entirely when removal is not permitted, so the UI does not
offer an action the service will refuse.

## 12. Citation identity: title for humans, digest for machines

A citation chip previously read `page 7`. With one document that is ambiguous in
principle; with four it is ambiguous in practice. Every chip now carries the
document title, and the evidence panel shows it above the quote.

The title is a label, not an identity. Two uploads may share a filename, and a
title may be edited. What makes a citation checkable is the pinned
`source_digest`, which is shown next to each source and verified again at
generation. The phase does not claim titles are unique, and nothing keys off
them.

## 13. The padding bug, and the relevance floor

`retrieval` scored a section's chunks, then — if the section had nothing above
the old floor — used its best chunk anyway. That produced an evidence pack in
which every section had evidence, whether or not the query had anything to do
with it, and a reviewer had no way to tell the difference.

Now `MIN_HIT_SCORE = 0.0` and rows are filtered strictly above it, so a chunk is
evidence only if it shares at least one query term with the section. A section
with nothing is recorded in `pack.sections_without_evidence` instead of being
padded. `test_section_fairness_does_not_pad_a_pack_with_irrelevant_evidence`
asserts both halves: exactly one hit, and all six other sections reported as
empty.

The cost is that coverage can now look worse than before. That is the point: the
previous number was inflated by irrelevant text.

## 14. Heading boost

A section's own heading is evidence of its topic. `TITLE_BOOST = 0.35` adds a
bounded bonus for heading tokens that appear in the query, which lets a query
that only matches a chapter title find its section
(`test_a_heading_only_term_still_finds_its_section`), while a body hit still
outranks a heading hit for the same term. The bonus is additive and small by
design: it reorders near-ties and cannot manufacture a match on its own, because
the token must be present.

## 15. Persian and Arabic orthographic folding

Persian text is written several ways for the same word: with or without a
zero-width non-joiner, with ARABIC YEH or FARSI YEH, with or without tatweel and
diacritics. A learner typing `پایگاه` (Arabic yeh) and a book printing `پایگاه`
(Persian yeh) mean the same thing, and lexical matching treated them as different
words — a real failure for a product with a Persian locale.

`fold()` applies NFKC, maps ZWNJ to a space, maps ARABIC YEH/KAF to their Persian
forms, removes tatweel and soft hyphen, and strips diacritics. It is applied to
the **token stream only**. Stored text is never rewritten, which the test asserts
directly (`"‌" in CORPUS[...]` after a successful match), so display, quotes and
page offsets are untouched by a retrieval concern.

## 16. How retrieval quality was defined before it was measured

Saying "retrieval is better" is not a claim; a metric over a corpus with a known
answer is. `test_course_factory_retrieval_quality.py` builds seven sections across
three documents in three scripts (English, German, Persian), each containing a
fact that appears exactly once. Seven golden queries name those facts.

Retrieval is scored with Recall@5, Precision@5, MRR and nDCG@3, computed in the
test from the pack's own hit order. Nothing is benchmarked against a vendor or
another product; the comparison is the phase's change against the corpus's
ground truth.

## 17. Measured results

Over all seven golden queries:

| Metric | Result | What it would catch |
|---|---|---|
| Recall@5 | 1.0 | a query whose section is never retrieved |
| Precision@5 | 1.0 | padding — hits other than the one right section |
| MRR | 1.0 | right section retrieved but ranked below a wrong one |
| nDCG@3 | 1.0 | ordering damage inside the top three |

Determinism is asserted separately: the same query twice returns identical
`(chunk_id, score)` pairs, so the numbers above are not a lucky ordering.

Scope, stated plainly: this is a seven-query synthetic corpus. It proves the
mechanism finds what it should on controlled text and refuses to pad. It does not
predict behaviour on a real 600-page textbook, and it says nothing about teaching
quality.

## 18. A documented miss: German compounding

`Datenbanknormalisierung` does not retrieve the section titled
`Datenbankmodelle` whose body mentions `Datenbank` and `Normalisierung`
separately. German compounds are single tokens; without decompounding or a
semantic index the parts are different words.

This is written as a **passing** test that asserts the miss, not as a fix. The
distinction matters: a failing test would block the suite on a known limitation,
and a "fix" (prefix matching, stemming) would change retrieval for every language
to paper over one. The limitation is recorded, the pack reports
`sections_without_evidence`, and the user is told nothing was found rather than
shown an unrelated passage.

## 19. The honesty boundary: lexical retrieval is not semantic

Retrieval remains BM25-style lexical matching with a heading bonus and script
folding. A paraphrase, a synonym the book never uses, or a compound it splits
will not be retrieved. No embedding model, vector store, OCR or translation
service was added, downloaded or configured, and none is approved.

Nothing in this phase may be described as semantic search, and the UI does not
use that word.

## 20. Provenance and ownership results

* Every chunk read filters on `owner_scope`; a second store sees zero chunks.
* `remove_source` on another account's course raises `CourseNotFound` (tested).
* A creation naming a document the account cannot read raises
  `CourseFactoryNotFound` **and creates nothing** (tested).
* Generation re-verifies each pinned digest before running; a changed document
  fails the job with `source_changed` and leaves no partial content.
* Citations naming an unknown document stay unverified and cannot be approved.
* Audience unchanged (`adults_only`); no new endpoint exposes source text to a
  learner who could not already open the document.
* Source text remains data: fenced per page, canary-checked, never able to select
  a tool, path or provider.

## 21. Storage and revocation: what is covered, and what is not

Covered: detaching a source revokes it from the course's citations without
touching the library (tested); the manifest and sections for a removed document
are dropped (tested); outlines built from it stop existing (tested); superseded
lessons are marked, not silently deleted (tested); an approved or published
revision cannot lose a source (tested).

Not covered, and not claimed: the removed document's chunks and page text remain
in the store (§7, carry-forward 33); there is no "delete this PDF" flow in the
Course Factory, because deletion belongs to the knowledge base, not to a course;
and there is no re-encryption or per-course chunk isolation beyond the store's
existing file permissions.

## 22. Test inventory and exact counts

| Run | Result |
|---|---|
| `test_course_factory_multi_source.py` | 14 tests |
| `test_course_factory_retrieval_quality.py` | 11 tests |
| The two new files together | **25 passed** (5.59 s) |
| `deeptutor/learning/tests` filtered to `course_factory or multi_source or retrieval_quality` | **134 passed**, 1007 deselected (45.06 s) |

134 = 109 pre-existing course-factory tests + 25 new. The pre-existing tests were
not edited except where a test asserted the old single-source shape; the
relevance floor did not break them, because outline retrieval on guidance-free
sections falls back to section titles and therefore always has a term in common.

No test was weakened, skipped or marked xfail in this phase.

## 23. Frontend verification

| Gate | Result |
|---|---|
| `npm run typecheck` | pass (one real error found and fixed: a title placeholder still indexing a single selection) |
| `npx eslint components/course-factory lib/course-factory-api.ts` | pass, no warnings |
| `npm run build` | pass (`BUILD_EXIT=0`, 54 static pages) |

These are compile-and-build gates. They do not show the panel rendering — see
§26.

## 24. Localization

19 new strings were added to all five catalogs (`en`, `de`, `de-AT`, `fa-IR`,
`zh`); every catalog received the same key set, so no new parity gap was
introduced. Persian and German copy was written as product copy, not
transliterated English, and the Persian strings keep the ZWNJ convention the
rest of the locale uses.

`npm run i18n:parity` and `i18n:audit` still exit 1 for reasons older than this
phase (`de-AT` and `fa-IR` key gaps carried from 4.17.2, plus an unrelated `zh`
placeholder mismatch). That state is unchanged, not fixed, and is recorded as
carry-forward 23.

## 25. Accessibility

The panel keeps semantic structure: a labelled `<section>`, `<h2>` for the
heading, a real `<button>` per action, a native `<select>` with a `<label>`, and
an inline confirm exposed as `role="group"` with an accessible name. Disabled
controls use the `disabled` attribute (not a class), so they are removed from the
tab order and announced as unavailable. Status text (`Loading…`) is a
`role="status"` live region so a screen reader hears the picker open.

Not verified: focus order after removal, RTL layout in Persian, and whether the
inline confirm is understandable when read without its visual context. All three
need a browser and a screen reader (§26).

## 26. Evidence classification

* **Automated, executed here:** 134 backend tests, typecheck, ESLint, production
  build, i18n parity run.
* **Not executed:** Vitest unit suites (≈13 minutes here, beyond the command
  window), Node test suites, Playwright (no browser binary is installed and
  downloading one is forbidden by policy).
* **Not obtained:** any screenshot, any screen-reader transcript, any manual
  walkthrough of the add/remove flow in a real browser.

So the flows in §§10–12 are verified as code and types, not as rendered
behaviour. The first task of the next phase should be to drive this panel once
in a browser.

## 27. Provider and production limitations

No real provider, API key, external AI service, embedding service, OCR model,
browser binary, ASR, TTS or avatar provider was used, read or configured. No test
makes a network call. `deterministic-test-fake` remains refused in production
twice over.

Retrieval, chunking, persistence, pinning and removal are provider-independent
and may be called production-ready. **Generation quality may not**: the
deterministic generator proves the pipeline, not the pedagogy.

## 28. Outstanding gaps

1. No browser, screen-reader or visual evidence for the multi-source surfaces.
2. Vitest/Node suites unrun (carry-forward 22/31).
3. Retrieval is lexical; synonyms, paraphrase and compounds are out of reach
   (§18, §19).
4. The retrieval evaluation is seven synthetic queries. A real-book corpus would
   be a better measure and would need documents this phase may not use.
5. Detaching a source requires re-drafting from scratch once a revision is
   approved (§8).
6. A removed document's chunks and page text stay in the store (§7).
7. Coverage numbers can now read lower than before, because padding is gone. Any
   UI copy that implies "complete" needs to be re-read against the four coverage
   numbers.

## 29. Deferred work, and one known flake

* **Adaptive Learning 2.0 / Phase 4.18 functionality:** not started, not
  scaffolded, not designed here.
* **Assessment rewrite:** out of scope. `test_assessment.py::test_old_submission_retry_cannot_overwrite_newer_answer`
  fails intermittently and reproduces at `35ab3ef7a`; it is **not** ignored here
  and must be fixed as a prerequisite of Phase 4.18. This phase did not touch
  Assessment and did not quarantine the test.
* **Incremental re-chunking** (carry-forward 25) and **semantic retrieval**
  (carry-forward 26) remain open by decision, not by oversight.

## 30. Commit, merge, push, remote verification

| Branch | `feat/phase-4.17.4-multi-source-ux`, fast-forwarded into `main` |
|---|---|
| Push | `origin` only; `main` = `origin/main` verified afterwards |
| Upstream push sentinel | `https://invalid.invalid/DO-NOT-PUSH.git`, unchanged |
| End commit | `39efed31e999871dbdb801f743cae9aa76e6d67f` (recorded here by a follow-up documentation commit, because a commit cannot contain its own id) |

Nothing under `develop/` was read, staged or modified; no force-push, reset,
clean, stash or broad checkout was used; every staged path was named explicitly.
