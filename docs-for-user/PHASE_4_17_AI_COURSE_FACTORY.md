# Phase 4.17 — AI Course Factory (source-grounded course generation)

**Status: COMPLETE WITH LIMITATIONS.**

An owner can pick a PDF they may already read, have an outline proposed from its
pages, edit and approve that outline, draft one lesson per module, approve each
lesson, and publish an immutable revision that a learner view renders — with
every citation re-checked against the digest-pinned source at approval and
again at publication. Generation is still **off** unless an operator enables
it; the only generator that ran in this phase is the deterministic test one,
and what it proves is workflow integrity, not teaching quality.

---

## 1. Verified commits

| | Value |
|---|---|
| Start (verified) | `d44ecf74bf9ab8e6e361cfc435d5bb046eb10c7d` — `main` = `origin/main`, worktree clean |
| End | the merge commit recorded in §19 |
| Branch | `feat/phase-4.17-course-factory`, fast-forwarded into `main` |

The reported baseline was independently confirmed before any change: branch
`main`, HEAD equal to `main` and `origin/main`, clean worktree, remotes
`origin` = `https://hassanbht@github.com/hassanbht/SmartTutor.git` and
`upstream` fetch `https://github.com/HKUDS/DeepTutor.git` with the push URL
sentinel `https://invalid.invalid/DO-NOT-PUSH.git` intact.

## 2. Upstream release check and integration decision

`git fetch upstream --tags` left the highest tag at **`v1.7.1` =
`f7aed0744c36c5afef16a4261c31ebee1208cac2`**, which is also the tip of
`upstream/main`; divergence from `main` is **34 ahead / 0 behind**. Nothing new
appeared upstream, so there was no candidate to review. No merge was attempted
and `docs-for-user/upstream-baseline.json` is unchanged (no integration
happened). The upstream push sentinel was verified after delivery (§19).

## 3. Source capability matrix

Measured against the code that exists, not against what the format could
support. Course Factory reads sources through exactly two existing functions:
`resolve_kb_document_path` (the learner's own knowledge-base visibility) and
`source_pages.native_page_texts` (the page-text definition the index and the
lesson reader already share).

| Source type | Existing ingestion | Reliable locator | Used for Course Factory |
|---|---|---|---|
| PDF | `native_page_texts` (PyMuPDF `get_text(sort=True)`) + `source_digest` (SHA-256) | **Yes** — physical page index, stable digest | **Yes.** This is the only format accepted. |
| DOCX | `document_extractor.extract_text_from_bytes` | **No** — text only, no page/section identity | No. A citation could not name a locatable page. |
| EPUB | `reading/extract.py` spine + `document_extractor` | **No** — spine order, no page numbers | No, same reason. |
| Slides / XLSX | `extract_docx_rich` / `extract_pptx_rich` / `_extract_xlsx` | No | No. |
| Audio / video / web | Reading and web-source pipelines exist | No page model | No, and explicitly out of scope this phase. |

Consequence, stated plainly: a citation in this phase always means *“page N of
this SHA-256-pinned PDF contains this exact text”*. Formats without that
guarantee are not accepted rather than accepted with weaker claims.

No second extractor, no second source registry and no new ingestion format was
added.

## 4. Architecture and entity relationships

```
Course (owner-scoped aggregate, compare-and-swap on `version`)
├── sources[]      SourcePin            kb_ref, document_key, title, SHA-256, page_count
└── revisions[]    CourseRevision       immutable value, one per revision number
    ├── outline    CourseOutline
    │   ├── modules[]     OutlineModule  ── objectives[] OutlineObjective
    │   │                                └─ concepts[]   OutlineConcept
    │   └── prerequisites[] PrerequisiteSuggestion   (status: suggested|accepted|rejected)
    ├── lessons[]  Lesson  ── blocks[] LessonBlock ── evidence_ids[]
    │                      └─ warnings[] LessonWarning  (unverifiable claims, per section)
    └── evidence[] Evidence   kb_ref, document_key, page, quote, verified, problem
```

A revision is stored as one JSON document, so an approved revision cannot be
half-overwritten by a stray field write. `CourseGenerationJob` is a separate
row, keyed by `(course_id, kind, request_id)`.

| Part | File |
|---|---|
| Entities | `deeptutor/learning/course_factory/models.py` |
| Persistence (SQLite, WAL, CAS) | `deeptutor/learning/course_factory/store.py` |
| Authorized source + citation validation | `deeptutor/learning/course_factory/sources.py` |
| Provider gate + deterministic generator | `deeptutor/learning/course_factory/generator.py` |
| Lifecycle, review, publication | `deeptutor/learning/course_factory/service.py` |
| HTTP boundary | `deeptutor/api/routers/course_factory.py` |
| Web client / display rules | `web/lib/course-factory-api.ts`, `web/lib/course-factory-display.ts` |
| Web surfaces | `web/components/course-factory/*`, `web/app/(workspace)/course-factory/*` |

The store follows `LearningStore`'s conventions (workspace-scoped SQLite, WAL,
one aggregate per row, compare-and-swap) and adds no database technology. It
lives beside it under the workspace's `learning/course_factory/` directory.

## 5. Course and lesson state transitions

| From | Action | To |
|---|---|---|
| — | create from a readable PDF | `created` / revision `draft` |
| `created` | generate outline | `outline_generating` → `outline_needs_review` |
| `outline_needs_review` | owner edit | `outline_needs_review` (same revision; lessons dropped) |
| `outline_needs_review` | **owner approves** | `outline_approved` |
| `outline_approved` | generate lessons | `lessons_generating` → `lessons_needs_review` |
| `lessons_needs_review` | approve each lesson | last approval ⇒ `ready_for_publication` (revision `approved`) |
| `ready_for_publication` | **owner publishes** | `published` |
| `published` | start a new revision | new revision `outline_needs_review`; published revision keeps serving |
| any pre-approval | source changed or revoked | revision `stale`, course `stale` (or stays `published`) |
| any | generator refusal/failure | `failed` (job carries a code) |

A lesson is `draft` → `needs_review` → `approved` | `rejected` → (`stale`).
Only `approved` lessons appear in the learner view; the view is built from the
published revision, never from the draft being edited.

## 6. Generation job lifecycle

`queued` → `running` (stage: `reading_source`, `generating`, `validating`) →
`succeeded` | `failed` | `interrupted`.

- **Durable**: the row is committed before generation starts, so a status
  survives the request that created it.
- **Idempotent**: `(course_id, kind, request_id)` is unique. A double-clicked
  generate button re-reads the existing job instead of generating twice
  (tested).
- **Content-free failures**: only a stable code is stored
  (`provider_not_approved`, `source_changed`, `unverified_evidence`,
  `generation_error`, `interrupted`, …). A provider message can echo private
  source text, so it is never stored or logged — a test asserts a
  `RuntimeError("upstream said: SECRET PRIVATE SOURCE TEXT")` leaves `SECRET`
  nowhere in the job record.
- **Restart behaviour is reconciliation, not resumption**: a job found in
  `queued`/`running` by a new store instance is marked `interrupted` and the
  course keeps its pre-attempt content. This is tested; no claim is made that a
  half-finished generation resumes.
- **No partial publication**: a failed job never writes a partially built
  outline or lesson set.

## 7. Source provenance and citation-validation design

1. **Pin at creation.** `pin_source` resolves the document through the
   learner's own KB visibility, records its SHA-256 and page count. An
   inaccessible or non-PDF document is refused (`source_unavailable`), not
   recorded and refused later.
2. **Read bounded pages.** `read_pages` re-checks the digest first, then reads
   only the requested physical pages. A document swapped between selection and
   generation cannot contribute text from another version (`source_changed`).
3. **Verify every quote server-side.** `verify_evidence` compares a Unicode-,
   case- and whitespace-normalized form of the quote against the normalized page
   text. A quote that is not on the cited page is stored with
   `verified: false` and a code (`quote_not_found`, `page_out_of_range`,
   `quote_too_short`) so a reviewer can see what was claimed — but it is never
   counted as support.
4. **Re-verify before approval and again before publication.** `_reverify`
   re-resolves the source, re-checks every citation, and marks the revision
   `stale` when the document changed or vanished. Approval and publication
   refuse rather than publish text nobody can check.
5. **Citations name their document.** Each `Evidence` carries `kb_ref` and
   `document_key`, so a revision with several sources later still resolves each
   quote to the right file.
6. **Client and model input are never proof.** No client-supplied digest, page
   number, quote or owner id is trusted; every one of them is re-resolved.

## 8. Human review and approval model

Generated content is a draft, always:

- The outline is editable — title, description, level, module titles, purposes,
  objective text, prerequisite accept/reject — and saving it returns the
  revision to `outline_needs_review`.
- Prerequisite edges generated from page order are labelled
  `basis: source_sequence` with `status: suggested`. They are never presented as
  something the source states, and only an owner action moves one to
  `accepted`.
- Objectives and sections without a citation are surfaced (`no citation`,
  `section_without_evidence`, `unverified_citation`) rather than hidden.
- Approval is per artefact and explicit: `approve_outline`, `approve_lesson`.
  Approving the outline does not approve lessons; approving lessons does not
  publish the course.
- The UI's approval buttons exist only for actions the server says are allowed
  (`allowed_actions`), so a draft cannot look publishable in one browser and not
  another.

## 9. Revision immutability and publication behaviour

- A revision that reaches `approved` or `published` is immutable: editing it
  raises `revision_immutable`. An approved *lesson* likewise cannot be edited.
- Publication references exactly one approved revision and records
  `published_revision`. Publishing twice returns the same revision and does not
  write a second publication event.
- `revise` opens revision *N+1* as a copy of the published one. The published
  revision keeps serving the learner view until a new revision is approved and
  published; the course reports `has_unpublished_changes`.
- A structural outline edit discards the lesson drafts built from the previous
  outline, because those lessons would otherwise describe modules that no longer
  exist.
- Publishing refuses while any lesson's citation no longer verifies.

## 10. Provider and test-only isolation

Generation is gated by one operator variable,
`DEEPTUTOR_COURSE_FACTORY_PROVIDER`, mirroring the AI question-drafting gate
rather than adding a second provider system:

| Value | Effect |
|---|---|
| unset (default) | disabled — `provider_not_approved` |
| `deterministic-test-fake` | the deterministic test generator; refused in production |
| `configured-llm` | the shared LLM factory, only when `DEEPTUTOR_COURSE_FACTORY_APPROVED_MODEL` equals the configured model and `DEEPTUTOR_COURSE_FACTORY_LANGUAGES` lists approved languages |
| anything else | `provider_unknown` |

The test generator is marked `test_only`, is refused twice in production
(`resolve_generator` returns `None`; `collect_violations` adds
`course_factory_provider_invalid` and the process refuses to start), and
performs no network access — a test patches `socket.getaddrinfo` and
`socket.create_connection` to raise and the whole outline generation still
succeeds.

### Before a real provider may be enabled (owner decisions, none made here)

1. Choose the provider and exact model, and confirm its data-processing terms
   cover learners' private PDFs and their quotations.
2. Approve the provider in the egress allowlist through normal security review —
   not by loosening the allowlist for this feature.
3. Approve the exact language set, and have the output reviewed by a native
   speaker per language. **Persian output must not be judged with
   `qwen2.5:7b-instruct`.**
4. Review retention: a course stores quotations from the learner's document.
5. Set the three variables, restart, and confirm `GET /api/course-factory/status`
   reports the expected model and languages.
6. Keep human approval mandatory: nothing in this design auto-publishes.

## 11. API and UI routes introduced

API (mounted at `/api/course-factory`, behind `require_learning_surface`, inside
the enabled `mastery` module):

| Method | Path | Purpose |
|---|---|---|
| GET | `/status` | provider status; never implies a model when there is none |
| GET | `/sources` | readable PDFs the account may build from (metadata only) |
| GET | `/courses` | the account's own courses |
| POST | `/courses` | create from `{kb_ref, document_key}` |
| GET | `/courses/{id}` | owner view (drafts, jobs, allowed actions) |
| DELETE | `/courses/{id}` | remove one course |
| POST | `/courses/{id}/outline/generate` | propose an outline (idempotent) |
| PATCH | `/courses/{id}/outline` | owner edit |
| POST | `/courses/{id}/outline/approve` | owner approval |
| POST | `/courses/{id}/lessons/generate` | draft lessons (idempotent) |
| PATCH | `/courses/{id}/lessons/{lesson_id}` | owner edit of a draft lesson |
| POST | `/courses/{id}/lessons/{lesson_id}/approve` | owner approval |
| POST | `/courses/{id}/lessons/{lesson_id}/reject` | keep it out of publication |
| POST | `/courses/{id}/publish` | publish an approved revision |
| POST | `/courses/{id}/revise` | open the next revision |
| GET | `/courses/{id}/learner` | published content only (404 when unpublished) |

UI: `/course-factory` (list + create) and `/course-factory/[courseId]` (review:
outline editor, evidence inspector, lesson drafts, approval, publication,
learner preview, generation history), reached from a **Course Factory** link in
the Learning hub header. `/courses` keeps its existing temporary redirect to
`/learning`; `/api/courses` stays unavailable. No upstream course route was
restored.

## 12. Exact files changed

Added:

- `deeptutor/learning/course_factory/{__init__,models,store,sources,generator,service}.py`
- `deeptutor/api/routers/course_factory.py`
- `deeptutor/learning/tests/test_course_factory.py`
- `web/lib/course-factory-api.ts`, `web/lib/course-factory-display.ts`
- `web/components/course-factory/CourseFactoryPage.tsx`, `CourseReview.tsx`
- `web/app/(workspace)/course-factory/page.tsx`
- `web/app/(workspace)/course-factory/[courseId]/page.tsx`
- `docs-for-user/PHASE_4_17_AI_COURSE_FACTORY.md`, `docs-for-user/CARRY_FORWARD_FINDINGS.md`

Modified:

- `deeptutor/api/main.py` — mount the router behind `require_learning_surface`
- `deeptutor/api/routers/auth.py` — `/api/course-factory` belongs to the learner's
  `chat` surface, exactly like `/api/mastery-paths`
- `deeptutor/services/security/production.py` — refuse the test generator at start-up
- `web/components/learning/LearningDashboard.tsx` — one hub link
- `docs-for-user/SMARTTUTOR_PRODUCT_ROADMAP.md` — implementation status only

No existing learning, grading, mastery, drafting or scheduler module was
modified.

## 13. Automated test commands and results

| Command | Result |
|---|---|
| `python -m pytest deeptutor/learning/tests/test_course_factory.py -q` | **42 passed** |
| `python -m pytest deeptutor/learning/tests/{test_course_factory,test_question_drafting,test_practice_api,test_test_only_generators}.py -q` | **154 passed** |
| `npm run typecheck` (in `web/`) | **exit 0** |
| `npx eslint` on the new and touched web files | **exit 0** |
| `npm run i18n:check` | **exit 1 — pre-existing.** A clean worktree at `HEAD` (`git worktree add` at `d44ecf74b`) also exits 1 for both `i18n_parity.mjs` and `i18n_audit.mjs`, and none of this phase's copy appears in the audit output. |
| Full `pytest`, `vitest`, `npm run build`, `playwright` | **NOT RUN** — reported as not run, not as passing. |

Coverage the 42 tests actually establish:

- creation, digest/page pinning, refusal of unreadable or non-PDF sources;
- provider-off refusal, generated-outline grounding, page-exact quote matching,
  a forged quote refused (`quote_not_found`), an out-of-range page refused;
- owner outline editing, unknown-evidence refusal, prerequisite cycle refusal,
  explicit and idempotent outline approval;
- lesson generation per module with citations, approved-lesson immutability,
  rejection keeping a course out of publication;
- publication requiring every lesson approved, publication idempotency, the
  learner view refusing an unpublished course;
- revision branching that leaves the published revision untouched;
- changed and revoked sources blocking approval, publication and lesson
  approval, with the revision marked `stale` and its content preserved;
- hostile source text (prompt injection) that cannot approve or publish
  anything, and a generator echoing its instructions refused (`prompt_leak`);
- generator failure recorded without partial content or provider text;
- interrupted-job reconciliation that does not resume; stale-writer CAS refusal;
- test-generator marking, unknown/unapproved generator refusal, model-mismatch
  refusal, production refusal at both layers, and no network access;
- the HTTP boundary from creation to publication, unknown-field rejection and
  error codes instead of tracebacks.

## 14. Manual browser evidence — separately identified

**NOT RUN this phase.** No Playwright browser binary is installed and one was
not downloaded, so there is **no browser evidence** for the new surfaces: page
render, the review interactions, and Persian RTL on `/course-factory` are
**unverified**. The UI is supported by `typecheck` and `eslint` only.

What *is* automated evidence — a live HTTP journey against a real server
(`uvicorn`, fresh `DEEPTUTOR_HOME`, real KB upload of a real PDF, session
cookie, adults-only acknowledgement), not a browser:

```
register 201 · login 200 · acknowledge 200
create_kb 200 · upload 200 → notes.pdf
GET /api/course-factory/sources 200 → [{kb_ref admin:kb:cfkb, document_key notes.pdf, page_count 2}]
POST courses 201 → created
POST outline/generate 200 → outline_needs_review
POST outline/approve 200 → outline_approved
POST lessons/generate 200 → lessons_needs_review
POST lessons/l_m1/approve 200 · lessons/l_m2/approve 200 → ready_for_publication
POST publish 200 → published
GET learner 200 → 2 modules, 4 citations
GET /courses without a session → 401
```

This is what proves the slice works through real application services. It does
not replace a browser check of the UI.

Two things observed in the server log of those runs, recorded rather than
smoothed over:

- The one traceback is the pre-existing knowledge-base indexing path failing
  with `No active embedding model is configured` (`knowledge/add_documents.py`).
  It is unrelated to Course Factory: page reading uses
  `source_pages.native_page_texts`, which needs no embedding model — which is
  exactly why a course can be built from a document whose *indexing* failed.
- In one run `GET /api/course-factory/sources` returned an empty list
  immediately after the upload, while the KB entry was still being registered.
  The listing reads the existing KB manifest, so it reflects upload state; a
  retry returns the document. No source text enters that endpoint.

## 15. Evaluation corpus and human scorecard

Structural, provenance and security correctness are covered by the tests in §13,
including the cases the brief lists: strong headings, weak/missing headings
(page text with no heading-like line falls back to the first sentence), repeated
concepts, a proposed objective whose quote is not on the page, ambiguous
ordering (page-order edges marked `suggested`), revoked and changed sources,
hostile source text, and non-English/RTL language metadata.

**Natural-language and pedagogical quality were not evaluated.** No model was
approved, so there is no real output to judge, and deterministic fixture output
must not be scored as if it were teaching material.

Scorecard for when a real provider is approved (0–4 each; 3+ required to enable
a language):

| Dimension | What the reviewer judges | Weight |
|---|---|---|
| Fidelity to source | every lesson claim traceable to the quoted page; no invented fact | critical |
| Citation honesty | quotes support the claim they are attached to | critical |
| Structure | module/objective granularity teachable in one sitting | high |
| Prerequisite sanity | suggested order defensible, no false dependencies | high |
| Language quality | native-reader fluency in the requested language | high |
| Accessibility of prose | explainable to the stated level | medium |
| Exercise usefulness | later phase: assessments reuse existing Practice | low (this phase) |

## 16. Security and ownership results

- Everything is owner-scoped by the store the request resolves: another
  account's course is `not found`, never `forbidden`-with-detail, and no
  account id crosses the boundary. Verified by a two-store test and by the
  unauthenticated `401` on the live server.
- Sources are resolved through the existing knowledge-base visibility check on
  every use; a document the account may not read is absent, not refused by a
  separate rule.
- Client input cannot set state, approval, digest or ownership: request models
  forbid unknown fields (`422` tested).
- Model output is untrusted: schema-checked, page-checked, quote-checked,
  canary-checked, and never able to approve, publish or create learning records.
- The learner view exposes only the published revision's approved lessons; the
  unpublished path returns `404`.
- No learning authority was touched: no attempt, evidence, mastery value or
  review task is created anywhere in this phase (no such write exists in the
  module).
- Adults-only gate and authentication are unchanged; the new API inherits
  `require_learning_surface`.

## 17. Limitations and deferred work

1. **Only PDF is accepted**, because only PDF has a page-addressable locator
   here. DOCX/EPUB would need a section locator contract first.
2. **One source document per course.** The schema carries a `sources[]` list and
   each citation names its document, but creation takes one pin; multi-document
   courses are deferred.
3. **Generation reads the first N pages** (`min(page_count, 12)`), so a long book
   produces a course over its opening, not its whole structure. No semantic
   sectioning exists yet.
4. **No re-pin flow.** A changed source marks the revision `stale` and stops
   approval; the owner must rebuild the course. Re-pinning with re-verification
   is deferred.
5. **Deterministic output is restatement.** The test generator's objectives are
   source sentences and its prerequisites are page order. Nothing about quality
   can be inferred from it.
6. **No browser verification** of the UI or of Persian RTL on the new surfaces
   (§14).
7. **Job resumption is not implemented**; an interrupted job is reconciled to
   `interrupted`, tested as such.
8. **Approved *outline* remains editable** (it returns the revision to review
   and drops lesson drafts). Immutability is enforced from `approved` lessons
   and `published` revisions onward — the states a learner can already rely on.
9. No assessment integration was built: lessons are the deliverable, and the
   documented path is to reuse AI Question Drafting's review-then-approve flow
   in a later phase rather than create a second question bank.
10. Locale strings added by this phase exist in English only; no translations
    were invented.

## 18. Confirmation: no external AI was used

No live provider was activated. No API key was read or used, no outbound LLM,
ASR, TTS, avatar or other AI-provider call was made, no model or browser binary
was downloaded, and no egress-allowlist or production gate was changed. The only
generator that executed is `deterministic-test-fake`, which performs no network
access (asserted by test). `qwen2.5:7b-instruct` was not used for anything, and
no claim about Persian output quality is made.

## 19. Git delivery

| | Verified |
|---|---|
| End commit | `dbcd34895a4e756900182b982e45c3515a18142c` |
| Feature branch | `feat/phase-4.17-course-factory`, fast-forwarded into `main` (no merge commit) |
| Push target | `origin` only (`https://hassanbht@github.com/hassanbht/SmartTutor.git`) |
| `main` = `origin/main` | yes, after push |
| Upstream push sentinel | still `https://invalid.invalid/DO-NOT-PUSH.git`; nothing was pushed there |
| Force-push / reset / clean / stash | none used |
| Staging | exact paths only, verified with `git diff --cached --stat` before commit |
| Scratch removed | `.venv-e2e/`, `.cf17-home/`, `.cf17-server.log`, the temporary `i18n` worktree |

One follow-up documentation commit records these hashes, because a commit
cannot contain its own id.
