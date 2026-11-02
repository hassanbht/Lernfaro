# SmartTutor product roadmap (proposed)

**Status: PROPOSED — pending product-owner approval.** Phase labels below are planning
identifiers, not commitments, and no phase is approved by this document.

This is the forward-looking roadmap. It does **not** replace
`SMARTBOOKTUTOR_PRODUCT_ROADMAP.md` (the reverse-chronological record of phases 4.7–4.16,
which stays authoritative for what was built when), nor
`PRODUCT_ROADMAP_RECONCILIATION.md` (upstream issue #498 mapped to this code base).

## 0. Ordering principle

The educational loop beats decorative media. A phase may only add media once the loop it
depends on (source → question → attempt → mastery → schedule) is browser-verified and
provider-approved. Three hard constraints apply to every phase below:

1. **No new learning authority.** Grading, mastery, attempts and the review scheduler stay
   with `LearningService` (`register_question` / `grade_interaction`). No phase may add a
   second question bank, grader or scheduler.
2. **No silent egress.** Every new outbound host needs an allowlist entry, a provider
   approval and accounting — that is an owner decision, not a build detail.
3. **Private material stays private.** Uploaded books are never sent to a third-party media,
   speech or avatar provider; only learner utterances and system prompts leave.

## 1. Dependency graph

```
4.16.5 (this) ──► 4.16.6 browser closure ──┬─► 4.19 Course Factory ──► 4.21 interactive media
                                           ├─► 4.20 Adaptive depth
                                           └─► 4.17 Interactive classroom ──► 4.18 Live avatar tutor
4.22 ecosystem (partners/MCP/web apps) ──► 4.23 SaaS/commerce ──► 4.24 desktop/offline
```

Phases 4.22–4.24 are growth work and are explicitly **not** prerequisites for 4.19/4.20.
They may be reordered by the owner without touching the learning loop.

## 2. Phase 4.16.5 — E2E closure, roadmap reconciliation, OpenMAIC feasibility (this phase)

| Field | Value |
|---|---|
| User-visible outcome | none directly; the product gains an evidence-based plan and an honest statement of what is unverified |
| Baseline | browser journeys unverified since v1.7.1; three Node locale gaps known |
| Deliverables | `POST_V1_7_1_BROWSER_E2E.md`, `PRODUCT_ROADMAP_RECONCILIATION.md`, `OPENMAIC_VISUAL_TUTOR_FEASIBILITY.md`, this file |
| Acceptance | documents exist, contain no claim that is not reproducible, and live generation stayed off |
| Non-goals | no classroom or tutor implementation, no provider selection, no upstream merge |

## 3. Phase 4.16.6 — Browser evidence closure (proposed, highest priority)

The gap this phase could not close is the product's largest credibility risk: several
surfaces are "written, unit-tested, never driven".

| Field | Value |
|---|---|
| User-visible outcome | none; confidence that the shipped paths actually work |
| Baseline | auth, adults-only gate and RTL verified (§3, §9 of the E2E doc); reading, Dito, practice, drafting not |
| Required new functionality | a **deferred model stub** that lets learning surfaces render without activating a real provider (the current model lock is correct but blocks all validation), or an explicit test-only "lesson without model" mode |
| Reusable components | existing Python suites; synthetic PDF fixture; `dt_workspace` session |
| New modules | `tests/e2e-live/` Playwright project against a real backend; synthetic fixtures only |
| Data/migration risk | none (isolated `DEEPTUTOR_HOME`) |
| Provider/egress | none — the deterministic fake only |
| Security/privacy | synthetic accounts and documents only |
| Tests | reading upload + page provenance, stale-source refusal, Dito hand-off, practice authoring/session/grading, drafting approve/reject/idempotency, RTL on reading/practice |
| Acceptance criteria | each journey has a pass/fail record and a screenshot or assertion; zero unexplained failures |
| Dependencies | owner approval of a test-only model stub (or acceptance that these journeys stay unverified) |
| Non-goals | no production model, no real user data |

## 4. Phase 4.17 — Interactive AI classroom (OpenMAIC-style)

| Field | Value |
|---|---|
| User-visible outcome | a generated lesson plays as slides with narration, spotlight/whiteboard and inline quizzes inside the learning workspace |
| Baseline | `video_lesson` renders Remotion lessons; `visualize` produces SVG/Chart/Mermaid/HTML; **no** slide DSL, no classroom playback, no TTS provider |
| Required new functionality | versioned lesson/scene contract; static playback (slides + captions + quizzes); whiteboard actions; export to single-file HTML |
| Reusable components | `visualize` renderers, `video_lesson` scene plumbing, drafting's citation/provenance rules |
| New modules | `deeptutor/learning/classroom/` (scene schema + validator), `web/features/classroom/` (player), optional `@openmaic/dsl` **only if** D1 is cleared |
| Data/migration risk | new scene documents stored beside the lesson aggregate; versioned schema needs a migration helper from day one |
| Provider/egress | narration needs an approved TTS provider (**owner decision, see 4.16.5 §11 D8**) |
| Security/privacy | every scene must cite a page of the pinned source; a scene without provenance is refused; no private text in URLs |
| Tests | schema validation, playback state machine, citation enforcement, refusal of ungrounded scenes, accessibility of the player |
| Acceptance criteria | a synthetic PDF produces a playable lesson whose every scene cites a real page; playback survives reload; no provider call without approval |
| Dependencies | 4.16.6; TTS approval; licensing review of the renderer (D1) |
| Non-goals | multi-agent classroom debate, PPTX export, MP4 render service |

## 5. Phase 4.18 — One-to-one live visual tutor (Praktika-style)

| Field | Value |
|---|---|
| User-visible outcome | spoken conversation with a tutor that knows the current lesson |
| Baseline | no STT; TTS only inside media; no avatar |
| Required new functionality | provider-neutral ASR/TTS/realtime contracts; push-to-talk voice loop; transcript + outcomes; consent record |
| Reusable components | turn engine, `adult-tutor-v1` policy, mastery gate, hint ladder |
| New modules | `deeptutor/voice/` (contracts + adapters), `web/features/voice/` (capture, playback) |
| Data/migration risk | transcripts are new personal data — retention policy required before launch |
| Provider/egress | new ASR + TTS hosts; per-minute accounting; explicit per-account consent |
| Security/privacy | voice is biometric-adjacent; no book text to speech providers; revocable consent; no provider URL from the client |
| Tests | contract tests with a fake provider, barge-in/timeout behaviour, consent gating, egress refusal, cost ceiling |
| Acceptance criteria | a 5-minute voice session with no private material leaving the device beyond the utterance; transcript persisted per policy; barge-in documented honestly (push-to-talk acceptable) |
| Dependencies | 4.17 audio work, provider approvals, legal review of voice retention |
| Non-goals | lip-sync, talking-head video, 3D avatar |

## 6. Phase 4.19 — AI Course Factory completion

Target pipeline:
`Source → Ingestion → Semantic structure → Concept map → Curriculum → Lesson drafts → Media/practice → Validation → Human approval → Published path`

| Stage | Today | Gap |
|---|---|---|
| Ingestion | PDF (pypdfium2/MinerU), DOCX, EPUB; audio/video **not** ingested | audio/video transcription (provider + cost), and a provenance record per artefact |
| Source/version pinning | exists (SHA-256 digest, `source_digest`) | extend to multi-document sources and re-pin on change |
| Structure extraction | page text + furniture removal; **no** chapter/section/concept/objective extraction | a deterministic structure pass + a validated extraction schema |
| Prerequisite graph | none | concept graph with cycle refusal and human-editable edges |
| Objectives (Bloom) | mastery objectives exist per path, authored in conversation | bulk authoring from structure with review |
| Lesson schema | mastery modules + practice items; `visualize` artefacts | blocks (rich text, formula, image, chart, example, practice) with versioning |
| Citations | per-question quote→page validation (drafting) | lesson-level citation validation |
| Question generation | drafting exists behind a provider gate | batch generation over a lesson with per-document budgets |
| Human approval | drafting approve/reject, video review | course-level review inbox with immutable revisions |
| Revisions | draft versions for questions | lesson/question immutability and diff review |
| Reuse across accounts | none (private uploads) | **must stay private**: only explicitly licensed or synthetic material may be reused |
| Jobs | per-feature jobs (video, drafting budget) | a durable job runner with recovery, idempotency and cost observability |

Acceptance: a synthetic 60-page book produces a reviewable 10-lesson path where every
lesson, question and citation is traceable to a page, a rejected lesson never reaches a
learner, and no copyrighted upload is republished.

**Implemented so far (Phase 4.17, 2026-11-01):** the first vertical slice shipped —
PDF-only source pinning, outline proposal, outline review/approval, one lesson draft
per module with server-verified citations, per-lesson approval, immutable published
revisions and a published-only learner view, behind a provider gate whose only
generator is test-only. Still proposed, not built: DOCX/EPUB locators, multi-document
and whole-book sectioning, batch question generation over a lesson, a course-level
review inbox, and re-pinning a changed source. See
`PHASE_4_17_AI_COURSE_FACTORY.md` and `CARRY_FORWARD_FINDINGS.md`.

**Implemented so far (Phase 4.17.1, 2026-11-01).** The Course Factory journey is
now browser-verified end to end on the deterministic test generator — pick a PDF,
propose an outline, approve it, draft lessons, approve each one, publish, then read
it as a learner — including Persian RTL. Two reliability gaps are closed: a
document that is not usable yet is reported as `preparing` instead of vanishing
from the source list (with index state kept separate, so a failed embedding run no
longer hides a perfectly readable PDF), and editing an outline no longer deletes
lesson drafts, which are preserved and marked superseded until an explicit discard.
Still open: automated browser coverage, German layout verification, multi-source
generation, and a live generation provider.

**Implemented so far (Phase 4.17.2, 2026-11-01).** Whole-book processing. Every
page of a PDF gets an explicit outcome in a persisted manifest - extracted, blank,
scanned or failed - read in bounded batches that resume where they stopped, so a
book is no longer described by its first twelve pages and a 24-page read limit is
no longer mistaken for the end of the document. The book's chapters come from its
own bookmarks first, then page headings, then one honest whole-document section,
and the detected structure is editable, excludable and never overwritten by
reprocessing. Modules map to sections, so a late chapter's lesson reads the late
chapter. Coverage is reported as two separate numbers, because reading every page
is not the same claim as teaching every section. Still open: a source picker in the UI, semantic retrieval, and browser evidence
for the review surfaces.

**Implemented so far (Phase 4.17.3, 2026-11-01).** Persistent evidence retrieval.
Chunks are now stored against an immutable source version and verified by count,
and generation reads them instead of sampling pages: every selected section is
searched, the best hits are interleaved so a late chapter cannot be starved by an
early one, and each request records which chunks supplied it. Requests carry the
document with every page, so one course can combine several PDFs without confusing
their page numbers, and a lesson can show exactly which passages of which book
support it. Coverage reports processing, stored chunks, retrievability and
representation as four separate numbers. Still open: a UI for adding a second
document, semantic (not just lexical) retrieval, and browser/vitest evidence.

**Implemented so far (Phase 4.17.4, 2026-11-01).** Multi-source courses and
measured retrieval. A course is now built from up to four PDFs in the UI, every
source is listed with its own readable/unreadable page counts, and a document can
be detached from a draft while the PDF and its stored chunks stay in the library.
Creation is atomic, so a rejected second document leaves no half-built course,
and an approved or published revision cannot lose a source. Every citation names
its document as well as its page, because two books both have a page 7. Retrieval
no longer pads a section with an unrelated passage to make coverage look
complete: a section that shares no term with the request is reported as having no
evidence. Quality is measured rather than asserted - Recall@5, Precision@5, MRR
and nDCG@3 are 1.0 over a seven-query corpus in English, German and Persian,
Persian and Arabic spellings fold together for matching without altering stored
text, and one documented miss (German compounds) is recorded as a passing test
instead of being papered over. Still open: browser evidence for the new surfaces,
semantic retrieval, and decompounding.

**Implemented so far (Phase 4.17.5, 2026-11-02).** Verification and integrity.
The multi-source Course Factory was driven in a real browser for the first time:
one-, two- and four-document courses, the fifth-document refusal, adding and
removing a source with its consequence text, reload persistence, and citations
that name their document so two books' page 1 stay distinct. Persian RTL, Austrian
German and 820/390 px layouts render without horizontal overflow, and the remove
confirmation now takes focus, closes on Escape and returns focus when cancelled.
The full Vitest suite (1299 tests) and the full Node suite (1454 passing, 9
pre-existing locale failures) were executed for the first time. Two real defects
were fixed: section ids were not unique across documents, so a module built from
one book resolved its lesson pages against another book; and the Assessment
"current answer" tiebreak compared opaque attempt ids, letting an equal-timestamp
attempt rewind the learner's answer. The reported intermittent Assessment failure
did not reproduce at HEAD or at its recorded baseline, and the record is corrected
rather than repeated. Still open: lexical-only retrieval, a terse page that fails
a whole lesson generation, and the multi-source course-list summary.

**AI Question Drafting is not a Course Factory.** It drafts individual questions from 1–3
selected pages, one batch at a time, with a human approving each question. It has no
curriculum, no lesson structure, no concept graph and no course approval.

## 7. Phase 4.20 — Adaptive Learning depth

| Field | Value |
|---|---|
| Baseline | mastery gate, spaced repetition, graded attempts, `adaptive.v1` recommendations (12 reason keys), 48 h dismissal cooldown |
| Required new functionality | flashcards with FSRS-compatible scheduling **inside the existing scheduler**, error classification over `error_records`, targeted remediation, alternative explanations, prerequisite-aware gating, learner dashboard |
| Reusable components | `policy.py`, `progress.review_queue`, `LearningStore`, `/adaptive` page |
| New modules | `deeptutor/learning/flashcards.py`, `web/features/practice/flashcards` |
| Data/migration risk | FSRS state is new per-card data; the scheduler must accept it without forking the review queue |
| Provider/egress | none required; explanations are generated through the existing turn loop |
| Security/privacy | mastery still changes only via the learning service; an LLM answer can never claim mastery |
| Tests | determinism of recommendations, scheduler authority, FSRS interval math against fixtures, no duplicate progress records |
| Acceptance criteria | a learner's review queue is produced by one authority; disabling the feature restores current behaviour exactly; recommendations remain explainable with a documented reason key |
| Dependencies | 4.16.6 (needs browser-verified practice) |
| Non-goals | teacher/organization analytics dashboards (a later, separate decision) |

## 8. Phase 4.21 — Richer interactive media and simulations

Simulations (sliders, physics/plot sandboxes), interactive charts, step-through worked
examples, richer Math Animator output. Baseline: `visualize`, `math_animator`,
`geogebra_analysis`, `video_lesson`. Risk: sandboxed execution and formula rendering
under RTL. Non-goal: a full 3D engine.

## 9. Phase 4.22 — Partner groups, MCP services, online web apps, calendar and planner

| Field | Value |
|---|---|
| Baseline | partners with IM channels; deferred MCP tools; Calendar and Task Board surfaces; no MCP registration UI; no hosted web app |
| Required new functionality | partner groups with roles; an MCP server registry with per-account scoping and egress review; a shared calendar/learning planner |
| Security/privacy | an MCP server is an outbound integration: allowlist + approval + per-account credentials. A shared planner must not leak another account's sessions |
| Acceptance | an admin can register an MCP server, a learner can use its tools, and a revoked server stops working immediately |
| Non-goals | public MCP marketplace |

## 10. Phase 4.23 — SaaS, free trial, quotas, subscriptions, organizations

Commerce scaffolding exists (plans, entitlements, admin console, checkout deliberately
503). This phase is almost entirely an **owner/business decision**: payment provider,
prices, tax, refunds, terms, quota policy, organization tenancy. Engineering scope:
payment webhook verification that cannot grant access when unverified, quota enforcement
that fails closed, and per-organization isolation. Non-goal: multi-region deployment.

## 11. Phase 4.24 — Desktop and offline experience

`apps/desktop/` (Electron shell) exists. Scope: packaged builds per OS, offline library
access, background sync, signed updates. Non-goals: a Flutter/ASP.NET rewrite — the
web-first runtime stays.

## 12. Cross-phase acceptance rules

1. Every phase ends with browser evidence for its user-visible surface, or an explicit
   statement of what was not driven.
2. Every new outbound host is an egress change with an owner approval and a cost ceiling.
3. Every new learning record has exactly one owning authority.
4. No phase weakens the adults-only declaration, per-account isolation, material-level
   authorization, hidden answer keys or provenance rules.
5. Live AI generation stays disabled until a provider is explicitly approved for a named
   feature, model and language set.
