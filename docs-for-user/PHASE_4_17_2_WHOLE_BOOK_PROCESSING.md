# Phase 4.17.2 — Whole-Book Processing, Sectioning and Provenance

**Status: PARTIAL.** Single-source whole-book processing is implemented, tested
and verified against synthetic books of 3–60 pages. Multi-source generation is
deliberately deferred, the new review panel was typechecked, linted and built but
not driven in a browser, and no production generation provider was used or
claimed.

| | |
|---|---|
| Start commit | `35ab3ef7a424b36a9ca7c0fd005927d9c66ec469` (`main` = `origin/main`, worktree clean apart from the two candidate files) |
| End commit | recorded by a follow-up documentation commit, because a commit cannot contain its own id |
| Upstream | `v1.7.1` = `f7aed0744`; 39 ahead / 0 behind before this phase; nothing merged |
| Upstream push sentinel | `https://invalid.invalid/DO-NOT-PUSH.git` (unchanged) |

---

## 1. Verified starting point

Verified independently, not taken from the handoff:

* `main` = `origin/main` = `35ab3ef7a`, clean except two untracked candidates.
* `origin` = `https://hassanbht@github.com/hassanbht/SmartTutor.git`; `upstream`
  fetches `https://github.com/HKUDS/DeepTutor.git` and pushes nowhere.
* `git fetch upstream --tags` → highest tag still `v1.7.1` (`f7aed0744`), i.e. the
  same stable release the previous phase reviewed. No new upstream release was
  integrated: there is nothing new to integrate, and the product's own pin stays
  deliberate.
* The two candidate files existed exactly as reported.

## 2. Phase 4.17.1 prerequisite assessment

Re-verified against the code rather than the report:

| Claim | Verdict |
|---|---|
| Readiness distinguishes `ready` / `preparing` / unreadable, with reason codes | Holds — `sources.probe_source` + `SourceReadiness` |
| Index state is separate from native-text readiness | Holds — `indexing` is a separate field and is never upgraded |
| A failed embedding run does not hide a readable PDF | Holds — readiness reads page text, not the index |
| Ownership, digest and provenance are re-checked before use | Holds — `resolve_kb_document_path` on every read, `ensure_unchanged` before generation/approval |
| Outline revisions preserve lesson drafts | Holds — `_active_lessons`, `superseded` |
| Superseded drafts stay inspectable | Holds — kept, read-only, excluded from publication |
| Approved/published revisions immutable | Holds — `_require_editable`, CAS on `version` |
| A stale revision cannot become current | Holds — `_reverify` marks `stale` and refuses |
| Account isolation | Holds — store is per-workspace; the router takes no account id |
| Audience/provider restrictions | Holds — unchanged in this phase |

One correction to the earlier record: the previous phase reported the two
candidate files as importing successfully. They compile, but they **do not
import**: `document.py` imports `DocumentManifest`/`PageRecord` and calls
`sources.read_page_texts`, and `chunks.py` imports `BookSection`/`PageSpan`/
`SourceChunk` — none of which existed. They were a design sketch, not runnable
code. That is stated here rather than quietly fixed because it changes what
"preserved candidate work" meant.

## 3. Evidence gaps carried forward

* No automated browser suite (no Playwright browser binary; downloading one is
  forbidden). This phase did not add one.
* The previous phase's German layout and keyboard checks were never done; they
  are still not done, and the new panel adds strings that have never been seen in
  German or Persian.
* `i18n:parity` and `i18n:audit` still exit non-zero (see §26).

## 4. Upstream release check

`v1.7.1` remains the newest stable upstream release; `upstream/main` is
`f7aed0744`. Nothing was merged, and no upstream change was needed for this
phase's work, which is product-side.

## 5. Decision on the two candidate files

**Adopted, repaired, not discarded.** Both were kept at their paths and their
design was used, because the design is the right one: a whole-page manifest with
per-page outcomes, and chunks whose provenance is the point of them.

What had to change for them to run:

* `models.py` gained `PageRecord`, `DocumentManifest`, `PageSpan`, `BookSection`,
  `SourceChunk`, `PageState` and `StructureState`.
* `sources.py` gained `read_page_texts`: batched, digest-verified once, and
  returning empty text for a text-less page instead of refusing (the citation
  path keeps refusing, because a citation needs real text).
* `document.py` was rewritten to use those, to store retry attempts in an
  `attempts` field instead of overloading `chars`, and to re-raise
  `source_changed` instead of swallowing it.
* `chunks.py` is otherwise unchanged: it already produced deterministic ids,
  page spans and per-section boundaries.

## 6. Files

**Added**

* `deeptutor/learning/course_factory/structure.py` — detection, editing, gaps.
* `web/components/course-factory/BookStructurePanel.tsx` — page progress,
  structure review, coverage.
* `deeptutor/learning/tests/test_course_factory_whole_book.py` — 24 tests.

**Adopted from the candidate work**

* `deeptutor/learning/course_factory/document.py` (rewritten, same design)
* `deeptutor/learning/course_factory/chunks.py` (kept, now backed by real models)

**Modified**

* `models.py` (page/section/chunk entities, `Course.documents`, `Course.sections`,
  `structure_state`, `structure_revision`, `OutlineModule.section_ids`)
* `sources.py` (`read_page_texts`, `MAX_BOOK_PAGES`)
* `service.py` (extraction, structure, section selection, coverage, guards)
* `generator.py` (`_spread_pages`)
* `api/routers/course_factory.py` (4 routes)
* `web/lib/course-factory-api.ts`, `web/components/course-factory/CourseReview.tsx`
* `web/locales/{en,de,de-AT,fa-IR,zh}/app.json` (+30 keys, +29 where a key existed)

## 7. Root cause of the outline defect

```python
def _source_pages_for(pin: SourcePin, modules: int) -> dict[int, str]:
    last = max(1, min(pin.page_count, modules))
    pages = src.read_pages(pin, list(range(1, last + 1)))
```

and the caller passed `gen.MAX_OUTLINE_MODULES` (12). The number of *modules*
therefore decided how many *pages* existed: a 300-page book was represented by
pages 1–12, and no chapter after page 12 could ever be proposed. A second,
hidden limit sat underneath it — `sources.MAX_PAGES = 24` refuses a single read
of more than 24 pages, so even a "read the whole book" fix would have failed on
page 25 rather than at page 13.

## 8. Root cause of the lesson defect

```python
pages = _source_pages_for(pin, max(len(wanted), 1))
```

`wanted` is the list of modules being drafted, so three modules meant pages 1–3
for *every* lesson. Lesson 3 about chapter 9 was written from page 3. The
generator compounded it: `sorted(request.pages.items())[:module_count]` and
`[:MAX_LESSON_BLOCKS]` both took a prefix, so sending more pages would still have
used the earliest ones.

## 9. Other truncation points found

* `sources.MAX_PAGES = 24` — a per-request boundary limit that was being used as
  if it were a document limit. Fixed by batching in `read_page_texts`.
* `DeterministicCourseGenerator.outline` — prefix slice, now `_spread_pages`.
* `DeterministicCourseGenerator.lesson` — prefix slice, now `_spread_pages`.
* `_normalize_modules` capped modules at `MAX_MODULES`, which is legitimate (a
  course-structure limit) and was left alone; it no longer influences pages.
* `gen.MAX_LESSON_BLOCKS` caps blocks per lesson, legitimately.
* Outline request size: bounded by `MAX_OUTLINE_CHARS` per *page*, never by
  dropping pages (see §11).

## 10. Page-extraction architecture

```
PDF (pinned digest, page_count)
  → document.start(pin)            every page 1..N, state=pending
  → document.extract(pin, manifest, max_batches=k)
       batch = first k*24 pending pages
       reader = sources.read_page_texts (batched, digest checked once)
       on whole-batch failure → per-page read, so neighbours still record
       classify → extracted | blank | no_text | failed(attempts)
  → service.extract_pages           persists the manifest on the course
  → service._ensure_extracted       loops until every manifest is complete
```

Text has one definition (`native_page_texts`, layout-sorted page text) shared
with the index and the lesson reader. No second extractor, no OCR.

## 11. Page states and the completeness contract

| State | Meaning |
|---|---|
| `pending` | not read yet |
| `extracted` | usable native text |
| `blank` | nothing drawn, nothing written — accounted for, not a failure |
| `no_text` | artwork but no text: a scan, which this phase does not OCR |
| `failed` | terminal after `MAX_PAGE_ATTEMPTS = 2`, with a reason code |

`complete` = "no page is `pending`" — derived from the manifest, never from a job
returning. `unreadable` = `no_text` + `failed`, and those pages are named in the
payload and excluded from coverage. A book with scans is therefore *complete and
partly unreadable*, which is the honest pair of facts.

## 12. Structure detection

Order of evidence, strongest first:

1. the PDF's own outline (`bookmark`, high confidence) via `get_toc`;
2. numbered or short title lines at the top of pages (`heading`, low confidence);
3. one section covering the document (`page_sequence`, low confidence).

A section ends where the next entry at the same or a higher level begins, so a
chapter contains its subsections and siblings never overlap; entries sharing a
page are dropped after the first. Titles are clipped, levels clamped to 1–4, and
at most 200 sections are produced. Nothing is invented: if only page breaks
exist, the answer is one section, not twelve chapters.

## 13. Confidence and review

`detection` says *how* a boundary was found, `confidence` is categorical
(`high`/`low`), and `review` is `detected`, `reviewed` or `excluded`. There is no
numeric probability because there is no calibrated one. Detection sets
`structure_state` to `needs_review` when anything was heuristic, `detected` when
every boundary came from the book's own outline.

## 14. Manual corrections

`update_structure` accepts title, range, nesting and exclusion — never the
detection method or confidence — validates range, level, parent and sibling
overlap, and writes a **new** `structure_revision`. Reprocessing does not
overwrite it: detection returns early when sections exist unless `force` is
passed. Excluded sections never feed generation.

## 15. Chunking and provenance

`chunks.build` cuts one section's page texts at paragraph boundaries, targets
~2,800 characters (hard 4,200, max 4 pages per chunk), and records, for every
chunk: owner-facing `kb_ref`/`document_key`, `source_digest`, `section_id`,
`ordinal`, the page list, and one `PageSpan` per contributing page. Ids are
`sha256(digest:section:ordinal)[:12]`, so a resumed run regenerates the same ids
instead of duplicating work.

## 16. Idempotency and resumability

The manifest lives on the course and is saved after each bounded call; a second
call continues from `pending` and retries `failed` pages only while
`attempts < 2`. `service.extract_pages` is bounded by `max_batches` and by
`MAX_EXTRACTION_BATCHES` overall, so no request can be held open by a bad file.
Generation jobs keep their existing `(course_id, kind, request_id)` uniqueness and
the store's compare-and-swap, so a double-submit is a no-op and two tabs cannot
overwrite each other.

## 17. Outline and lesson generation inputs

* Outline: representative pages from the selected sections, at most
  `MAX_OUTLINE_MODULES * 2` (24), chosen by `_spread`, which always keeps the
  first and last candidate — so the last page of the book is always in reach.
  Each page is trimmed to `MAX_OUTLINE_CHARS / pages`; pages are never dropped.
* Modules record `section_ids`, derived from the pages their evidence cites.
* Lessons: `_module_sections` → `_section_pages` (≤ 8 pages) for **that module**,
  so a late chapter's lesson reads the late chapter.
* Module count is now `min(len(selected sections), 12)` — a structure limit only.

## 18. Coverage

Two numbers, never merged:

* **Processing** — pages accounted for / pages in the document, per document,
  plus unreadable page numbers.
* **Educational** — selected sections cited by verified evidence / selected
  sections, plus excluded count and the ids with no evidence.

`approve_outline` refuses with `source_incomplete` if any manifest is incomplete,
`structure_required` if no structure exists, and `coverage_incomplete` if no
selected section is drawn on. A read page is not thereby taught, and the panel
says so in words.

## 19. Multi-source: deferred, with the reason

The data model already carries per-source identity everywhere it matters
(`BookSection`, `SourceChunk`, `Evidence` all carry `kb_ref` + `document_key` +
digest), and sections of two documents cannot collide because identity includes
the document. What is *not* done is generation across documents:
`OutlineRequest.pages` and `LessonRequest.pages` are keyed by page number alone,
so two PDFs that both have a page 7 would be indistinguishable to a generator.

Rather than ship a page-number-keyed merge that silently conflates documents,
this phase keeps generation single-source and records the limitation. The safe
next step is to key generator requests by `(document_key, page)` and teach the
normalisers to resolve `(source, page)` pairs; the storage side is already ready.

## 20. Source versions and revision integrity

An immutable pin is `(kb_ref, document_key, digest, page_count)`. A manifest is
only resumed for the same digest — otherwise it restarts (`document.resume`). A
source that changes mid-processing raises `source_changed` and nothing is
written. A page, chunk or section always names its exact digest. Course revisions
record the sections/evidence they were built from, and the publication path still
re-verifies every quote, so a stale extraction cannot be published and superseded
lesson drafts are still preserved.

## 21. UI changes

`BookStructurePanel` sits above the outline in the review page and shows three
things that used to be invisible: pages accounted for (with a progress bar and a
count of unreadable pages), the detected structure with editable title and range
and an include/exclude checkbox, and processing vs educational coverage as two
separate figures. Actions are gated by the server's `allowed_actions`
(`extract_pages`, `detect_structure`, `edit_structure`, `approve_structure`), so
a button cannot offer an action the server would refuse.

## 22. Localization and RTL

+30 strings in `en`, `de`, `zh`; +29 in `de-AT` and `fa-IR`, where `Title`
already existed. Persian and German translations are real, not copied English.
The panel uses logical spacing (`ms-`) and normal flex/gap layout so RTL mirrors
without a second stylesheet. Uncertain terminology ("Book processing",
"Educational coverage", "Structure needs review") is marked here for human review.

## 23. Accessibility

Progress is a real `role="progressbar"` with `aria-valuenow`; busy state is
announced through the existing `aria-live` region; every range input has a
visible label or an `aria-label` including the section id; the exclusion control
is a native checkbox with a text label, so inclusion is never signalled by colour
alone; sections are a list of labelled controls and each panel is a labelled
`section`. Keyboard order follows DOM order. **Not verified with a screen reader
or in a browser.**

## 24. Operational limits

| Limit | Value | Why |
|---|---|---|
| `sources.MAX_PAGES` | 24 | per-request PDF boundary; batched around, never a document limit |
| `PAGE_BATCH` | 24 | one manifest batch |
| `MAX_PAGE_ATTEMPTS` | 2 | bounded retry, terminal failure recorded |
| `MAX_EXTRACTION_BATCHES` | 400 | 9,600 pages of work per request chain, then refuse |
| `MAX_OUTLINE_CHARS` | 120,000 | request size; trims per page, drops none |
| `MAX_LESSON_PAGES` | 8 | one lesson's reading |
| `MAX_SECTIONS` | 200 | structure size |
| `MAX_BOOK_PAGES` | 20,000 | corrupt page-count guard |

Memory stays bounded because a batch is at most 24 pages and page text is capped
at 12,000 characters each. Nothing is silently truncated: the one trimming
budget is documented above and applies to prompt input only.

## 25. Tests

```
.venv-e2e/Scripts/python.exe -m pytest \
  deeptutor/learning/tests/test_course_factory.py \
  deeptutor/learning/tests/test_course_factory_reliability.py \
  deeptutor/learning/tests/test_course_factory_whole_book.py -q
→ 89 passed, 1 warning in 21.21s
```

42 (4.17) + 23 (4.17.1) + 24 (new) = 89, **0 failed, 0 skipped**. The new file
covers: all 30 pages accounted; 60-page book past the 24-page ceiling; blank page;
scan page (`no_text`); resumption; changed source refused; retry-then-terminal;
manifest not reused across digests; outline reaching pages 24 and 30; module count
independent of page count; a late lesson citing only its own chapter; every module
holding its sections; bookmark structure; no-bookmark fallback; manual edits not
overwritten; overlap and range refusals; approval; exclusion; deterministic chunks
with page spans; section-bounded chunks; coverage separation; approval refused on
an unprocessed source; two accounts with the same filename staying separate.

Broader backend sweep — the whole learning suite:

```
.venv-e2e/Scripts/python.exe -m pytest deeptutor/learning/tests -q
→ 1 failed, 1095 passed, 1 warning in 97.19s
```

The one failure is `test_assessment.py::test_old_submission_retry_cannot_overwrite_newer_answer`,
which is **pre-existing and flaky**: it passed on one run and failed on the next
at this HEAD, and it fails the same way in a clean worktree at `35ab3ef7a`
(`1 failed, 20 passed`). It is in assessment submission handling, which this
phase did not touch, and it is not counted as a pass.

## 26. Typecheck, lint, i18n, build

| Check | Result |
|---|---|
| `npm run typecheck` | exit 0 |
| `npx eslint` (changed files) | exit 0 |
| `npm run build` | exit 0 |
| `npm run i18n:parity` | exit 1 — **pre-existing** |
| `npm run i18n:audit` | exit 1 — **pre-existing** |
| `npm run test:unit` (full vitest) | **NOT RUN** — the suite takes ~13 minutes here and blew the command window; no dedicated web test exists for this surface |
| `npm run test:node` | **NOT RUN** |
| Playwright | **NOT RUN** — no browser binary, and downloading one is forbidden |

Locale key coverage measured directly against the delivered baseline
`35ab3ef7a`, so the pre-existing gaps are separated from anything new:

| Locale | Baseline | Now | Missing keys |
|---|---|---|---|
| `en` | 6735/6735 | 6765/6765 | 0 |
| `de` | 6735/6735 | 6765/6765 | 0 |
| `zh` | 6734/6735 | 6764/6765 | 0 |
| `de-AT` | 5811/6735 | 5841/6765 | 924 (unchanged) |
| `fa-IR` | 5813/6735 | 5843/6765 | 922 (unchanged) |

That is the important line: the new strings introduced **no** new gaps. The two
red gates are the same two that were red before this phase.

## 27. Browser evidence

**None for this phase.** No page was opened in a browser. What is verified about
the UI is: it typechecks, it lints, it builds, and its data comes from an API
whose payload shape is asserted by the backend tests. That is weaker than a
screenshot and is not described as visual verification.

## 28. Baseline failures versus new failures

* Both i18n gates fail before and after; measured in §26.
* No new test failure was introduced: the three course-factory suites were already
  green at `35ab3ef7a` and remain green (89 passed).
* `test_assessment.py::test_old_submission_retry_cannot_overwrite_newer_answer`
  fails intermittently in the wider learning suite. Reproduced at `35ab3ef7a` in
  a separate worktree, so it is a pre-existing flake in assessment submission
  ordering, not a regression here. It is recorded rather than repaired, because
  fixing it is outside this phase's scope and would need its own investigation.
* Five tests in the new file failed on first run. All five were mistakes in the
  tests (stale `course` objects after a reload, one comprehension that treated an
  id as evidence, two missing directories, and a fixture whose every page began
  with a heading-like line). They were fixed in the tests, not by relaxing the
  product.

## 29. Security and ownership verification

* Every page read goes through `resolve_kb_document_path`; a document the account
  cannot read raises `source_unavailable` before any text is read.
* Every generation and approval path re-verifies the digest; a changed file
  raises `source_changed` and writes nothing.
* Sections, chunks and evidence all carry `kb_ref` + `document_key` + digest, so
  the same filename under two accounts cannot merge (tested).
* Source text remains data: it is fenced in the prompt, the policy canary is
  still checked, and untrusted page text never selects tools, paths or providers.
* Provider gate unchanged: `deterministic-test-fake` remains refused in
  production twice over; no credential, key, model, browser or OCR download was
  used, and no external service was called.
* Audience: `adults_only` unchanged; nothing here adds a child/guardian surface.

## 30. Outstanding gaps and next steps

1. Multi-source generation (see §19) — storage ready, requests not yet keyed.
2. Browser and screen-reader verification of the new panel, in German and Persian.
3. An automated browser test for the whole-book flow, which needs a browser
   binary this machine is not allowed to download.
4. Real section detection against a real textbook: bookmarks are the strong path,
   and the heading heuristic has only been exercised on synthetic books.
5. `structure_state` is advisory: generation proceeds with a detected structure,
   and only defects (gaps/overlaps) and processing incompleteness block approval.
   Requiring explicit approval would be stronger, and is a product decision, not a
   technical one — it is called out rather than decided silently here.
6. Chunks are computed and tested but not yet persisted or used as retrieval
   units by the generator; that is the next step for long-book prompting.

## 31. Provider confirmation

No real provider, API key, external AI service, model download, OCR model,
browser download, ASR, TTS or avatar provider was used, read or configured. All
generation in tests runs on `DeterministicCourseGenerator`, which is `test_only`
and impossible to activate in production. **No semantic AI generation was
verified in this phase and none is claimed.**

## 32. Commit, merge, push and remote verification

| End commit | `65461eaa334b5ec561f965dec5b3732cf50a8165` |
| Branch | `feat/phase-4.17.2-whole-book`, fast-forwarded into `main` |
| Push | `origin` only; `main` = `origin/main` verified afterwards |
| Upstream push sentinel | `https://invalid.invalid/DO-NOT-PUSH.git`, unchanged |

The end-commit hash is recorded by a follow-up documentation commit, because a
commit cannot contain its own id.
