# Phase 4.17.5 — Final Verification, Frontend Regression and Learning Data Integrity

**Status: COMPLETE for the verification and data-integrity scope, with OPEN
findings listed in §26 and two pre-existing red gates left red on purpose.**

This phase did three things and deliberately nothing else: it drove the
multi-source Course Factory in a real browser, it ran the whole Vitest and Node
suites that earlier phases had never executed, and it settled the Assessment
submission-ordering question. Two real defects were found and fixed — one of them
was a multi-source data-integrity bug that would have attached one book's lesson
to another book's pages.

The previous phase's headline claim about the Assessment test turned out to be
**wrong**, and this record corrects it with evidence rather than repeating it
(§16).

| | |
|---|---|
| Start commit | `b305ee7c7` (`main` = `origin/main`, clean apart from Freebuff's own `.cloud-attachments/`) |
| End commit | `d37b8d883164c14521178d6585711f6b3e403422` (the delivery commit); the documentation commit that carries this line follows it, because a commit cannot contain its own id |
| Upstream | `v1.7.1` (`f7aed0744`); merge-base equals the recorded baseline; 46 ahead / 0 behind; nothing merged |
| Upstream push sentinel | `https://invalid.invalid/DO-NOT-PUSH.git` (unchanged) |

---

## 1. Verified starting and ending Git commits

Checked before editing, not taken from the previous report:

* branch `main`, HEAD `b305ee7c71fbb48570d35853b465ec1ac207cc61`, tracking `origin/main`.
* `origin` = `https://hassanbht@github.com/hassanbht/SmartTutor.git` (fetch and push).
* `upstream` fetch = `https://github.com/HKUDS/DeepTutor.git`; push = the sentinel above.
* Worktree clean except one untracked directory, `.cloud-attachments/`, which is
  tool state and was never read, staged or modified.
* `git fetch upstream --tags --prune` → highest tag `v1.7.1`;
  `git merge-base main upstream/main` = `f7aed0744…`, exactly the value in
  `docs-for-user/upstream-baseline.json`; `46 0` ahead/behind. There is nothing
  new upstream, so nothing was integrated — a newer release is not a reason to
  merge one.

Nothing under `develop/` was read, enumerated, staged or modified.

## 2. Prerequisite assessment — Phase 4.17.4

Re-verified against code and behaviour rather than the report:

| 4.17.4 claim | Verdict here |
|---|---|
| Whole-book PDF extraction, resumable and bounded | Holds. Every page accounted for in the coverage report; extraction advanced by repeated bounded calls. |
| Persistent, count-verified chunk storage | Holds. Six chunks for two 3-page books; `chunk_manifests` counts match. |
| Section-aware BM25 retrieval with a relevance floor | Holds. No padding: a section with no matching term is reported empty. |
| Evidence-grounded outline and lesson generation | Holds — **after** the section-id fix in §12. Before it, a two-book outline cited the correct books but lesson retrieval for a module could read the *other* book. |
| Multiple authorized PDF sources | Holds at the service, API and UI level (verified in a browser, §6). |
| Multi-source selection and management UI | Holds. Driven end to end in Chrome. |
| Source detachment from editable drafts | Holds. Removes the pin, keeps the PDF and its chunks. |
| Source-specific citations | Holds. Every chip names its document; overlapping page numbers stay distinguishable. |
| Persian retrieval normalization | Holds (unchanged by this phase). |
| Server-side structure and publication gates | Holds. `structure/approve` is required before `outline/approve`, which is required before lessons. |
| Frontend verified in a browser | **Did not hold.** Closed here (§6–§11). |
| Full Vitest and Node suites run | **Did not hold.** Both executed here (§12–§14). |
| Assessment race unresolved | **Not reproducible.** Investigated and closed in §16–§19. |

## 3. Exact files changed

| File | Change |
|---|---|
| `deeptutor/learning/course_factory/service.py` | `detect_structure` scopes section ids to their document when a course has more than one source (+18). |
| `deeptutor/services/session/sqlite_store.py` | `_record_assessment_sync` decides the current answer by timestamp plus the log's monotonic `rowid`, not by lexical `attempt_id` (+12/−12). |
| `web/components/course-factory/CourseReview.tsx` | Remove-source confirmation: focus moves into it, Escape closes it, focus returns to the trigger (+34). |
| `deeptutor/learning/tests/test_course_factory_multi_source.py` | +3 regression tests for section identity across documents (+86). |
| `deeptutor/learning/tests/test_assessment_submission_ordering.py` | New: 11 deterministic ordering/concurrency tests. |
| `docs-for-user/e2e-evidence/phase-4.17.5-*.png` | 19 browser screenshots. |
| `docs-for-user/PHASE_4_17_5_FINAL_VERIFICATION_DATA_INTEGRITY.md` | This record. |
| `docs-for-user/CARRY_FORWARD_FINDINGS.md` | Findings updated. |
| `docs-for-user/SMARTTUTOR_PRODUCT_ROADMAP.md` | One status paragraph. |
| `docs-for-user/PRODUCT_ROADMAP_RECONCILIATION.md` | Course Factory status line. |

No catalog, configuration, dependency or provider file was changed. No migration
was written; the section-id change is forward-only and leaves single-document ids
byte-identical (§12).

## 4. Browser environment discovered

The previous phase reported `$LOCALAPPDATA/ms-playwright` as empty and concluded a
browser was unavailable. That conclusion was not justified, and the directory was
not empty here:

* `$LOCALAPPDATA/ms-playwright` contains `chromium-1228`, `chromium-1243`,
  `chromium_headless_shell-1228`, `ffmpeg-1011`, `winldd-1007`.
* System **Google Chrome 156.0.8078.48** and **Microsoft Edge 156.0.4314.58**
  are installed.
* `web/node_modules/playwright-core` is 1.57.0, which expects Chromium revision
  **1200** — not one of the installed revisions, so Playwright's bundled browser
  could not be used as-is.

Nothing was downloaded or installed. Browsers were launched through Playwright's
`channel: "chrome"` / `channel: "msedge"` options, which use the installed
browser. No machine-specific executable path was added to committed
configuration.

## 5. Browser test setup

A private harness (not committed) started the real stack:

* backend: `python -m uvicorn deeptutor.api.main:app --host 127.0.0.1 --port 8123`
  with `DEEPTUTOR_HOME` pointed at a throwaway directory,
  `AUTH_ENABLED=true`, `DEEPTUTOR_PRODUCT_AUDIENCE=adults_only`,
  `DEEPTUTOR_COURSE_FACTORY_PROVIDER=deterministic-test-fake`;
* frontend: `npm run dev -- -p 3000` with
  `NEXT_PUBLIC_API_BASE=http://127.0.0.1:8123` (port 3000 is in the backend's
  CORS allowlist; 3100 is not);
* two synthetic adult accounts (`courseowner` admin/bootstrap, `secondlearner`),
  with the adults-only declaration accepted through
  `POST /api/audience/acknowledge`;
* nine synthetic PDFs in two knowledge bases, generated with reportlab, including
  a 96-character filename and a Persian document (Tahoma embedded).

Every document, account and quota is invented for this phase. No real user
account or document was opened.

Browser state was reset once: the first `next dev` start failed with
`Could not parse module '[project]/node_modules/next/app.js'`, because a stale
`.next` directory (gitignored) did not match the running Next version. Removing
`web/.next` and restarting fixed it; it is a local cache, not product state.

## 6. Actual multi-source UI journey

All of the following was driven in Chrome against the running backend. Values are
the observed ones, not intended ones.

| Step | Result |
|---|---|
| Sign in at `/login` | 200 → `/chat` |
| Open `/course-factory` | source list rendered 7 documents |
| Select 4 of 7 | counter `4 of 4 selected · A course can combine at most 4 documents.` |
| Attempt a 5th | checkbox `disabled`; `[false×4, true×3]`; a forced DOM click left the count at 4 |
| Create from 4 | 201 → `/course-factory/course_a94fabeaac0a48c8`, panel `4 of 4` |
| Create from 1 | 201 → panel `1 source` |
| Create from 2 | 201 → panel `2 of 4` |
| Open a course, open the add picker | options listed the one document not already pinned |
| Add it | panel 1 → 2, counter `2 of 4` |
| Reload | still 2 |
| Remove → confirm → Cancel | confirmation shows *"Removing it keeps the PDF in your knowledge base and clears any outline built from it."*; nothing removed |
| Remove → confirm → confirm | panel 2 → 1 |
| Reload | still 1 |
| PDF and chunks after removal | PDF still on disk; all 12 chunks still stored, including the removed document's |

Two courses were fully generated through the API so the citation surfaces had
real content: 6 modules, 6 lessons, 8 outline citations; evidence spans both
books at pages 1–3, i.e. the same page numbers in two different documents.

## 7. Screenshots and other evidence

All files are in `docs-for-user/e2e-evidence/`, captured from the running
application (not from a component test or a mock):

| Screenshot | Shows |
|---|---|
| `phase-4.17.5-course-factory-source-selection.png` | the picker with 7 authorized documents |
| `phase-4.17.5-course-factory-four-sources-max.png` | 4 selected, counter at the limit |
| `phase-4.17.5-course-four-sources-panel.png` | SourcePanel with 4 documents and the 96-character title |
| `phase-4.17.5-course-one-source-panel.png` | one-source course |
| `phase-4.17.5-course-two-sources-panel.png` | two-source course |
| `phase-4.17.5-source-panel-before-add.png` | 1 document before the add |
| `phase-4.17.5-add-source-picker.png` | the add-source control with its options |
| `phase-4.17.5-source-panel-after-add.png` | 2 documents after the add |
| `phase-4.17.5-remove-source-confirmation.png` | the inline confirmation and its consequence text |
| `phase-4.17.5-source-panel-after-remove.png` | 1 document after removal |
| `phase-4.17.5-outline-citations-two-documents.png` | citation chips naming document + page |
| `phase-4.17.5-evidence-panel-two-documents.png` | 18 quotes with their document labels |
| `phase-4.17.5-lesson-evidence-two-documents.png` | the per-lesson evidence panel |
| `phase-4.17.5-rtl-source-panel-fa-IR.png` | `dir="rtl"`, Persian labels, Latin titles preserved |
| `phase-4.17.5-rtl-evidence-panel-fa-IR.png` | Persian citation chips (`صفحه 1`) |
| `phase-4.17.5-german-de-AT-source-panel.png` | `de-AT` copy (`Quelldokumente`, `gebunden an SHA-256`) |
| `phase-4.17.5-german-long-source-name.png` | the long filename in German, no overflow |
| `phase-4.17.5-tablet-source-panel.png` | 820 px |
| `phase-4.17.5-mobile-source-panel.png` | 390 px |

A course-list screenshot was captured but deleted before delivery: it was taken
while the list was still loading and showed an empty state that was not true. It
is not referenced as evidence.

## 8. Keyboard verification

Measured by walking the real tab order and reading `document.activeElement`.

* Tab order from the top is linear and sensible: workspace switcher → search →
  sidebar → nav → *Learning* → *All courses* → the structure panel's inputs →
  the source rows. Thirty consecutive Tab presses reached no trap and never
  jumped backwards.
* Every interactive control in the SourcePanel has an accessible name
  (`Add a source document`, `Remove`, `Remove document`, `Cancel`, the
  `Document to add` select).
* **Defect found and fixed:** opening the remove confirmation replaced the button
  that had focus, so focus fell to `<body>` and the next Tab restarted at the top
  of the page; Escape did nothing; Cancel left focus on `<body>`. After the fix,
  all three are correct:

  | | Before | After |
  |---|---|---|
  | Focus when the confirm opens | `BODY` | `BUTTON:Cancel` |
  | Escape | confirm stays open | confirm closes |
  | Focus after Cancel | `BODY` | `BUTTON:Remove` |

  Focus lands on Cancel, not on *Remove document*, so a stray Enter cannot delete
  a document.
* Checkbox selection by keyboard works (native `<input type="checkbox">` inside a
  `<label>`), and selection at the limit is refused because the control carries
  the `disabled` attribute rather than a class.

## 9. Screen-reader and accessibility results

Verified structurally and through the accessibility tree that Playwright exposes;
**no screen-reader transcript was produced** — no screen reader was run, and none
is claimed.

* The panel is a labelled `<section>` with an `<h2>`; status text is
  `role="status"`; the selection counter is an `aria-live="polite"` region, so
  "4 of 4 selected · A course can combine at most 4 documents" is announced.
* The removal confirmation is `role="group"` with the accessible name
  *Remove document*, and states its consequence in words before either button.
* Disabled documents are communicated twice: by the `disabled` attribute and by
  the live-region sentence naming the limit.
* Citation chips carry the document title as text and the full quote as `title`;
  page numbers are rendered inside a sentence (`page 1`), not as a bare glyph.
* Status is never conveyed by colour alone: every tone has a text label
  (`verified`, `no citation`, the specific `problem`).
* Loading uses `role="status"` text, not a spinner alone.

## 10. Responsive-layout results

Measured as `document.documentElement.scrollWidth` versus `clientWidth` — equal
means no horizontal overflow.

| Viewport | Overflow | Source rows | Notes |
|---|---|---|---|
| 1440 px | none | 4 / 2 / 1 as applicable | long filename wraps inside its row |
| 820 px (tablet) | none | 2 | controls wrap, nothing clipped |
| 390 px (mobile web) | none | 2 | rows stack; Remove stays reachable |

Dialog and confirmation controls are inline (not fixed-position), so they cannot
overflow the viewport at these widths.

## 11. Locale results

| Locale | Interface | Course Factory surface |
|---|---|---|
| `en` | LTR | all labels and counters correct |
| `de` | LTR | catalog present; not driven separately from `de-AT` |
| `de-AT` | `lang="de-AT" dir="ltr"` | `Quelldokumente`, `3 Seiten · gebunden an SHA-256 …`, `3 von 3 Seiten lesbar`, `Entfernen`; long title fits |
| `fa-IR` | `lang="fa-IR" dir="rtl"`, computed direction `rtl` | `اسناد منبع`, `۳ صفحه · قفلشده بر SHA-256`, `۳ از ۳`; citation chips `applied-statistics-handbook.pdf · صفحه 1`; whole layout mirrored |
| `zh` | catalog present, 98.7 % | not driven in a browser; one pre-existing placeholder mismatch (§22) |

Document titles and quotations are **not** translated: the Persian view shows
`applied-statistics-handbook.pdf` and English quotes verbatim, which is the
intended behaviour.

## 12. Section identity across documents — a real multi-source defect

Found while verifying lesson citations, not by reading code.

`structure._from_entries` numbers sections per document (`s1`, `s2`, …), and
`detect_structure` calls it once per pinned document. A two-book course therefore
held **two `s1` sections**. Every later step resolves a section by id:
`_module_sections` builds `{section.id: section}`, chunks store `section_id`, and
evidence rows name one. The dictionary kept the last entry, so a module built from
the first book resolved its pages to the **second** book.

Observed before the fix, in the running application and in a unit test:

```
section ids: ['s1','s2','s3','s1','s2','s3']        # two books, three pages each
module m1 cites ['alpha.pdf'] but its sections resolve to ['beta.pdf']
```

The outline's citations were still correct (they are attached per objective at
generation time), which is exactly why this survived the previous phase: the
outline looked right and only lesson retrieval — which re-resolves sections —
went to the wrong document.

Correction (`service.detect_structure`): when a course has more than one source,
prefix each detected id and its parent id with the document's position
(`d1:s1`, `d2:s1`). Consequences:

* identifiers are unique per course, so modules, chunks and evidence cannot
  collide;
* single-document courses keep `s1`, `s2`, … **exactly as before**, so no stored
  course and no evidence row needs migrating and no migration was written;
* a course that already holds the old ambiguous ids keeps them until its
  structure is re-detected; nothing is silently rewritten.

Verification: the regression test fails on the pre-fix behaviour (shown above) and
passes after it; the comment in the code records why the id must be scoped.

## 13. Full Vitest results

```
cd web && npx vitest run --reporter=dot
Test Files  233 passed (233)
     Tests  1299 passed (1299)
  Duration  271.50s
EXIT=0
```

This is the first time the full Vitest suite has been executed in this product's
history of these phases. It took **4½ minutes**, not the ~13 minutes earlier
reports assumed, and it is fully green — including the Course Factory, multi-source
picker, SourcePanel, evidence panel, API-client, localization and RTL suites.

## 14. Full Node results

```
cd web && npm run test:node
1454 passed, 9 failed    EXIT=1
```

The nine failures are all locale-catalog assertions and are **pre-existing**
(§22): `every label helper returns a key that exists in the catalog`, three
German-copy rules, `every learner-facing label exists in the catalogs that have
parity tests`, `no lesson-video label falls back to an empty string`, `every
pipeline label is a key the catalogs already carry`, `the language selector labels
exist in every shipped catalog` (de-AT missing `language.vietnamese`), and
`Persian keeps interpolation placeholders and never renders a raw key`
(fa-IR missing `Within a week`). None is in a Course Factory file; this phase
changed no catalog.

## 15. Python learning-suite results

| Command | Result |
|---|---|
| `python -m pytest deeptutor/learning/tests -q` (before changes) | **1141 passed**, 2 warnings, 156.74 s, exit 0 |
| `python -m pytest deeptutor/learning/tests -q` (final) | **1155 passed**, 2 warnings, 151.79 s, exit 0 |
| `python -m pytest deeptutor/learning/tests/test_course_factory_multi_source.py -q` | **17 passed** (14 pre-existing + 3 new) |
| `python -m pytest deeptutor/learning/tests/test_assessment.py deeptutor/learning/tests/test_assessment_submission_ordering.py -q` | **32 passed**, run 3× consecutively, identical result |
| `python -m pytest tests/multi_user/test_audience.py tests/api/test_security_guard.py tests/i18n/test_audience_declaration_locales.py -q` | 96 passed, **26 failed**, 23 skipped |

1155 = 1141 + 14 new tests. No test was skipped, weakened, quarantined or marked
xfail. The 26 failures in the last row were reproduced with the same command at
`35ab3ef7a` in a throwaway worktree: **26 failed there too**, so they are
pre-existing.

## 16. Assessment submission ordering — what the failure actually was

The previous phase reported
`test_assessment.py::test_old_submission_retry_cannot_overwrite_newer_answer` as
intermittently failing and reproducing at baseline `35ab3ef7a`. Neither claim
holds on this machine:

| Run | Result |
|---|---|
| the named test alone, 20× | 20 passed |
| the whole `test_assessment.py` (21 tests), 6× | 6 × 21 passed |
| the whole learning suite (1141 tests) | all passed, twice |
| the same named test at `35ab3ef7a` (worktree) | 3/3 passed |

The behaviour the test asserts was fixed upstream before the reported baseline:
`924f8cd22` *"fix(learning): preserve latest assessment projections on retries"*
(2026-09-23) is an ancestor of `35ab3ef7a`. The earlier record was therefore
carrying a stale failure, not a live one. `pytest-randomly` — a plausible cause of
intermittency — is **not installed** here, so ordering was not the cause either.

## 17. The ordering weakness that *was* real

Reproducing the design by hand found a genuine hole that the named test does not
cover, because it needs two submissions sharing a timestamp.

The current answer was chosen by comparing `(occurred_at, attempt_id)` and keeping
the greater tuple. `attempt_id` is usually a sha1 or a client string, so it is
**arbitrary**; a tie in `occurred_at` was therefore decided by lexical accident.

Measured against the pre-fix store:

```
attempt 'aaa' t=100 (correct answer 4) accepted
attempt 'zzz' t=100 (incorrect answer 3) accepted
=> card shows '3';  attempts = 2
```

An attempt that is demonstrably not newer rewound the learner's current answer.
The root cause is not the retry path (`attempt_id` idempotency already refuses
those, and the projection-failure rollback is intact) but the **tiebreak**: the
only ordering evidence used for equally-stamped submissions was an opaque id.

## 18. The correction

`_record_assessment_sync` now inserts the attempt first and then asks the log
which row is current, ordering by `occurred_at DESC, rowid DESC`, and updates the
Question Bank card only if the row it just wrote is that one.

* `rowid` is the log's monotonic acceptance sequence, so ties are resolved by the
  order submissions were accepted — deterministic, and not forgeable by choosing
  an id that sorts high.
* The primary key is still `attempt_id`, so idempotency, duplicate delivery and
  restart behaviour are unchanged.
* No new framework, lock or table was added; `BEGIN IMMEDIATE`, the existing
  transaction boundary and the immutable attempt log are untouched.
* No migration: `rowid` is intrinsic to the existing table.

Explicit corrections still win, because a correction carries a later timestamp.
Nothing about "server arrival time" was introduced — `occurred_at` was already the
domain's ordering field, and it still is.

## 19. New deterministic regression tests

`deeptutor/learning/tests/test_assessment_submission_ordering.py` — 11 tests, no
sleeps and no reliance on scheduling luck; timestamps are explicit and assertions
read the persisted card and the attempt history, never an HTTP status:

1. old request that completes last cannot overwrite the newer answer;
2. newer answer accepted while the older request is pending (`asyncio.gather`);
3. equal timestamps resolve by acceptance order, not by id — **fails before the
   fix with `'3' != '4'`, passes after**;
4. retry of an accepted submission is idempotent;
5. duplicate delivery does not duplicate history or rewind;
6. an explicit correction after an older answer becomes current;
7. concurrent submissions for the same question converge on the newest;
8. concurrent submissions for separate questions stay separate;
9. concurrent submissions from separate owners do not cross (two stores, same
   session id, different answers);
10. an interrupted projection leaves no attempt behind, and a retry afterwards is
    a first write;
11. a stale retry after a restart (second store over the same file) cannot rewind.

## 20. Historical answers and progress integrity

* The attempt log remains append-only; every scenario above asserts the full
  ordered history, not just the card.
* A retry or duplicate never adds a second attempt row.
* Separate questions, separate sessions and separate owners stay isolated; the
  owner test asserts each store only sees its own attempt.
* Older answers remain readable in history after a correction, with their original
  result.
* Mastery/retention paths were not touched: the ordering change only decides which
  projection row is current.
* Nothing in this phase computes mastery, schedules reviews or sequences content.

## 21. SQLite and chunk-storage findings

Observed on the isolated stack; nothing about the storage architecture was
changed.

* Store: `<DEEPTUTOR_HOME>/data/user/workspace/learning/course_factory/course_factory.sqlite3`,
  WAL mode, `busy_timeout` 30 s, `BEGIN IMMEDIATE` for writes, one connection per
  operation, `PRAGMA foreign_keys = ON`.
* Chunk text is stored **verbatim** in the `chunks` table (12 chunks, ~6.3 kB of
  text across 4 documents here). The store is therefore as sensitive as the PDFs.
* Windows ACLs are the default for the directory: `SYSTEM`,
  `Administrators` and the owning account, all `FullControl`. There is no
  per-course isolation and **no encryption at rest is claimed or implemented**.
* `-wal` and `-shm` side files appear next to the database during writes; they
  carry the same sensitivity and disappear on a clean checkpoint.
* Sampling three distinctive source sentences across the backend log produced
  zero matches, i.e. chunk text is not written to ordinary request logs on these
  paths. This is a sample, not an exhaustive audit of every logger.
* Repository queries filter on `owner_scope`; the two-account tests in the suite
  keep passing.
* Removal does not delete: the PDF, its page text and its chunks survive
  detachment (verified on disk and in SQL after a UI removal).

## 22. Baseline i18n failures versus new failures

Measured at the verified HEAD. **No catalog was edited in this phase**, so any
difference would have been a mistake.

| Gate | Exit | Detail |
|---|---|---|
| `npm run i18n:parity` | **1** | `de-AT` 924 keys missing (5621/6792, 82.8 %, floor 95 %); `fa-IR` 922 missing (3495/6792, 51.5 %); `zh` 1 placeholder mismatch and one non-string entry |
| `npm run i18n:audit` | **1** | pre-existing findings in unrelated surfaces (command palette, co-writer, settings sections) |

Both are the same numbers the previous phase recorded (924 / 922), which is the
evidence that the 19 Course Factory strings it added in 4.17.4 introduced no new
gap. Neither gate was touched, and no broad translation cleanup was attempted.

## 23. Typecheck, ESLint and production build

| Gate | Command | Result |
|---|---|---|
| Typecheck | `cd web && npm run typecheck` | exit 0 |
| ESLint | `cd web && npx eslint components/course-factory lib/course-factory-api.ts` | exit 0, no findings |
| Build | `cd web && npm run build` | exit 0 — compiled in 78 s, TypeScript 44 s, 54/54 static pages |

All three were re-run after the `CourseReview.tsx` change.

## 24. Existing failures versus introduced failures

| Failure | Classification |
|---|---|
| 9 Node locale assertions | **Pre-existing.** No catalog touched; same assertions fail on `main` before this phase. |
| 26 `test_audience_declaration_locales.py` failures | **Pre-existing.** Reproduced identically at `35ab3ef7a` (26 failed). |
| `i18n:parity` / `i18n:audit` exit 1 | **Pre-existing** and numerically unchanged. |
| Anything introduced by this phase | **None observed.** The full learning suite, Vitest, typecheck, ESLint and the build are green after the changes. |

The four known-bad suites were **not** fixed, because they belong to catalog
completeness and a different decision; they are reported, not hidden.

## 25. Production and provider restrictions

* Audience remains exactly `adults_only`; the declaration gate was exercised for
  real (`403 audienceAgeDeclarationRequired` → `200` after acknowledging) and
  `adult` is still rejected.
* No real provider credential was read or written, and no external AI, embedding,
  OCR, ASR, TTS or avatar call was made. The only generator is
  `deterministic-test-fake`; production still refuses every value except unset or
  `configured-llm`.
* No model, browser binary, package or system dependency was downloaded; the
  browser was the installed Chrome.
* Ownership was exercised across two accounts: the Course Factory store is
  account-scoped (`admin:kb:…`), and the suite's two-store tests still deny
  cross-account reads and removals.
* Source text stayed data: it was quoted into citations and never able to choose a
  tool, path or provider.

## 26. Outstanding gaps

| # | Finding | Classification |
|---|---|---|
| 38 | A lesson page whose text contains no sentence of at least 40 characters yields `lesson_empty`, which fails the **whole** lesson generation for the course (`502`) and shows a `failed` banner. The revision returns to `outline_approved`, so a retry is possible; it is not a wedge. | OPEN — observed with a deliberately terse fixture; needs a decision (finer block splitting, or per-module failure instead of per-course). |
| 39 | The course list card summarises lessons with `course.sources[0]?.title`, so a multi-source course reads "… lesson drafts from <first document> only". | OPEN — cosmetic misstatement; not fixed here to keep this phase's diff to integrity work. |
| 40 | Creating a second knowledge base through `POST /knowledge-bases` rewrote `kb_config.json` and the first KB stopped being listed, although its files and chunks remained on disk. | OPEN — observed in this harness; needs reproduction through the normal UI path before being called a product defect. It changed how this phase had to arrange its fixtures. |
| 41 | Retrieval is still lexical BM25 with a heading bonus and script folding. | OPEN (carried from 4.17.4 §19) |
| 42 | German compounds are still a documented miss. | OPEN (carried) |
| 43 | A removed source's chunks and page text remain stored. | OPEN (carried, deliberate) |
| 44 | Detaching a source from an approved or published revision is refused; there is no re-draft flow. | OPEN (carried, deliberate) |
| 45 | The retrieval-quality corpus is seven synthetic queries. | OPEN (carried) |
| 46 | No screen-reader transcript was produced. | OPEN — no screen reader was run; structural and accessible-name evidence only. |
| 47 | 9 Node locale assertions and 26 audience-locale assertions fail on `main`. | OPEN (pre-existing, needs an owner decision on catalog completeness) |

## 27. Phase 4.18 readiness assessment

| Gate | Status |
|---|---|
| 1. Course Factory processing and retrieval reliable | **Yes** for extraction, structure, chunks, retrieval and gating; retrieval remains lexical. |
| 2. Multi-source creation works through the real UI | **Yes** — verified in Chrome, 1/2/4 documents and the 5th-document refusal. |
| 3. Citation and source-version integrity | **Yes after the §12 fix** — every citation names its document, overlapping pages stay distinct, digests are re-checked at generation. |
| 4. Approved/published revisions safe | **Yes** — locked against source removal and lesson edits; verified by test and by `allowed_actions`. |
| 5. Adequate browser and regression evidence | **Yes** — 19 screenshots, keyboard and responsive measurements, full Vitest and Node runs. |
| 6. Assessment race resolved | **Resolved.** The reported flake does not exist; a real ordering weakness was found, fixed and covered by 11 deterministic tests. |
| 7. Historical answers and progress consistent | **Yes** — append-only history, idempotent retries, no duplicated progress. |
| 8. Existing mastery and review systems mapped | **Not done here** — deliberately out of scope; the inputs they consume are now verified consistent. |
| 9. No competing mastery engine proposed | **Yes** — none proposed. |
| 10. Remaining blockers documented | **Yes** — §26. |

**Verdict: the foundations are ready for Phase 4.18**, with two caveats that must
be carried into it rather than forgotten: retrieval is lexical (a mastery engine
must not assume semantic recall), and findings 38–40 are open Course Factory
robustness items.

## 28. Confirmation of prohibited activity

No external AI provider, provider credential, embedding service, model download,
browser download, OCR service, ASR, TTS or avatar provider was used, read,
configured or contacted in this phase. No new external service was introduced. The
deterministic test generator remains the only generator and remains refused in
production.

## 29. Commit, merge, push and remote verification

| Item | Value |
|---|---|
| Branch | `feat/phase-4.17.5-final-verification`, fast-forwarded into `main` |
| Staged paths | the four modified files, the two test modules, the 19 screenshots, the three updated documents and this record — named explicitly, one per path |
| Push | `origin` only |
| Upstream | untouched; push sentinel still `https://invalid.invalid/DO-NOT-PUSH.git` |
| End commit | `d37b8d883164c14521178d6585711f6b3e403422`; verified equal to `origin/main` after the push |

No force-push, reset, clean, stash, `git add .`/`-A` or broad checkout was used.
The two throwaway paths created by this phase (`.tmp-4175/` and a detached
worktree at `35ab3ef7a`) were removed; the pre-existing untracked
`.cloud-attachments/` directory was left exactly as it was, so the worktree is not
claimed to be clean.
