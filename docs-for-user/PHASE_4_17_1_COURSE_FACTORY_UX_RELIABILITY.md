# Phase 4.17.1 — Course Factory UX, Source Readiness & Revision Reliability

**Status: COMPLETE WITH LIMITATIONS.**

This phase made the Course Factory verifiable and stopped it destroying work. The
whole journey — pick a PDF, propose an outline, approve it, draft lessons,
approve each one, publish, read it as a learner — was driven in a real browser
for the first time. A document that exists but is not usable *yet* is now
reported as preparing rather than vanishing, and an outline revision keeps the
lesson drafts a person wrote instead of deleting them.

Two limitations are stated up front rather than buried: no automated browser test
was added (Playwright's synthetic clicks were swallowed by the dev overlay, so
part of the journey used DOM clicks), and no real model was involved — the
deterministic test generator only exercises workflow integrity.

---

## 1. Verified commits

| | Value |
|---|---|
| Start (verified) | `821a782baf44792593179380942904090e165640` — `main` = `origin/main`, worktree clean |
| End | recorded in §19 |
| Branch | `feat/phase-4.17.1-course-factory-ux`, fast-forwarded into `main` |

Confirmed independently before any edit: branch `main`, HEAD equal to `main` and
`origin/main`, clean worktree, `origin` =
`https://hassanbht@github.com/hassanbht/SmartTutor.git`, `upstream` fetch =
`https://github.com/HKUDS/DeepTutor.git` with push URL
`https://invalid.invalid/DO-NOT-PUSH.git`. Nothing under `develop/` was read or
touched.

## 2. Upstream check and integration decision

`git fetch upstream --tags` produced no new tags: the highest is still
**`v1.7.1`**, and `upstream/main` is `f7aed0744c36c5afef16a4261c31ebee1208cac2`.
Divergence from `main` is **36 ahead / 0 behind**. There was therefore no
candidate fix to review, no merge was attempted, and
`docs-for-user/upstream-baseline.json` is unchanged.

## 3. Exact files changed

Modified:

| File | Change |
|---|---|
| `deeptutor/learning/course_factory/sources.py` | `SourceReadiness`, `probe_source`, `indexing_state`; readiness is classified, never invented |
| `deeptutor/learning/course_factory/models.py` | `LessonState` gains `superseded`; `Lesson` gains `superseded_at` / `superseded_reason` |
| `deeptutor/learning/course_factory/service.py` | `_active_lessons` / `_revision_complete`, non-destructive outline edit, `discard_superseded_lessons`, publish/revise over active lessons only |
| `deeptutor/api/routers/course_factory.py` | `/sources` reports readiness + index state, `/sources/pending` cheap probe, `POST .../lessons/discard-superseded` |
| `web/components/course-factory/CourseFactoryPage.tsx` | readiness states, bounded polling, explicit "check again", index-state hint |
| `web/components/course-factory/CourseReview.tsx` | preserved-draft section, explicit discard, two-step publish, live status for screen readers |
| `web/lib/course-factory-api.ts` | readiness types, `pendingSources`, `discardSupersededLessons`, `superseded_lessons` |
| `web/lib/course-factory-display.ts` | superseded label, index-state and readiness-reason labels |
| `web/locales/{en,fa-IR,de,de-AT,zh}/app.json` | +106 / +105 / +106 / +105 / +106 Course Factory keys |
| `docs-for-user/CARRY_FORWARD_FINDINGS.md` | findings 7 and 8 closed, new findings recorded |
| `docs-for-user/SMARTTUTOR_PRODUCT_ROADMAP.md` | one status paragraph |

Added:

- `deeptutor/learning/tests/test_course_factory_reliability.py` (23 tests)
- `docs-for-user/PHASE_4_17_1_COURSE_FACTORY_UX_RELIABILITY.md` (this file)

## 4. UI journey and evidence

Driven against a real backend (`uvicorn`, port 8001, fresh `DEEPTUTOR_HOME`,
`AUTH_ENABLED=true`, adults-only gate, `DEEPTUTOR_COURSE_FACTORY_PROVIDER=deterministic-test-fake`)
and the real Next dev server (port 60565), signed in as a synthetic owner
(`courseowner`, registered as the bootstrap admin).

| Step | Result |
|---|---|
| Sign in through `/login` | 200, session cookie, dashboard |
| Open `/course-factory` | source dropdown lists `biology-notes.pdf · 3 pages` |
| Create a course from it | 201 → `/course-factory/course_f4f1a80d78db4e81`, source pinned to `SHA-256 5b92b51d79be…` |
| Propose an outline | `POST …/outline/generate` 200 → 3 modules, 15 verified citations |
| Review outline | modules, objectives, concepts, "suggested from source order" prerequisites |
| Approve outline | → `outline_approved` |
| Draft lessons | 3 lessons, each section citing a page |
| Approve each lesson | all three `approved` → "Every lesson approved — ready to publish" |
| Publish | two-step confirm → `POST …/publish` 200 → `Published` |
| Learner view | "What a learner sees": 3 modules × 3 cited blocks |
| Reload | state persisted (page reloaded for the RTL check and still showed the published course) |
| Persian RTL | `dir="rtl"`, `lang="fa-IR"`, Persian copy throughout the surface |

Server-side confirmation after publication:

```
learner title: biology-notes.pdf | published_at set: True
modules: [('Glycolysis', 3, 3), ('The Krebs cycle', 3, 3), ('Electron transport', 3, 3)]
```

## 5. Browser evidence — automated vs manual

**Manual, in the packaged Chromium on this machine, against the live dev server.**
No browser binary was downloaded.

An honest detail that matters for anyone re-running this: Playwright's synthetic
click on "Propose an outline" reached the button (verified with
`document.elementFromPoint`) but produced **no request** — a DOM `.click()` on
the same element immediately produced `200 OK`. That is a dev-overlay/HMR
interaction problem, not a product defect, but it means part of this journey was
driven by scripted DOM clicks rather than real pointer input. Buttons that were
clicked with Playwright worked for sign-in, "Create course" and the select/title
fields.

**Automated browser tests: none added.** The repository's Playwright projects
need a browser binary that policy forbids downloading, and the existing suite
does not cover these surfaces.

## 6. Source-readiness state model

Course Factory readiness is deliberately *not* index readiness.

| State | Meaning | Shown as |
|---|---|---|
| `ready` | resolved through the learner's own access check, digest + page count read, page 1 text extracted | selectable |
| `preparing` | document exists or a knowledge base is not listable yet, and cannot be used *yet* | "still being prepared" + bounded polling |
| `unreadable` | an old file that cannot be parsed, or a page with no extractable text | "cannot be read here" with a reason |

Index state travels separately, per knowledge base: `processing` (including
`initializing`), `ready`, `needs_reindex`, `error`, `unknown`. Nothing is ever
upgraded to `ready`, and a failed index is never shown as success.

Classification rules (`probe_source`):

- path cannot be resolved → `preparing` / `source_unavailable` (this is also what
  another account's document looks like);
- a file written in the last 30 s that fails to parse → `preparing` (still
  arriving), older → `unreadable`;
- pin succeeds but page 1 has no text → `unreadable`.

## 7. Upload-to-ready behaviour and retry policy

Measured live, immediately after a successful upload:

```json
{"sources":[{"document_key":"biology-notes.pdf","status":"ready","page_count":3,"indexing":"processing"}],
 "unavailable_knowledge_bases":[],"ready":1,"preparing":0}
```

The document was usable while its index was still building — exactly the
distinction Phase 4.17 could not express. In this run readiness was immediate, so
the `preparing` path was **not** observed live; it is covered by tests
(fresh partial file, unresolvable document, unlistable knowledge base).

The earlier ambiguity is removed structurally rather than by timing: a document
that cannot be pinned is now *listed* with `preparing`/`unreadable` and a reason
code instead of being dropped, so an empty list can only mean an empty library.

UI policy — no fixed sleeps, no endless polling:

- poll `/sources/pending` (manifest walk only: no digest, no PDF parse) every
  1200 ms for at most **8 attempts**, refreshing `/sources` when the document
  count changes;
- stop as soon as nothing is waiting, or at the ceiling;
- the ceiling shows "Check again in a moment" plus an explicit **Check again**
  button; the fetch is cancelled on unmount.

## 8. Missing or failed embeddings

A document whose index failed is `ready` for Course Factory, because reading a
page uses `source_pages.native_page_texts`, which needs no embedding model. The
UI says so in words — "Search index failed — the pages are still readable here" —
rather than blocking the document or pretending the index worked.

Live evidence of that separation: the upload's indexing run failed with
`No active embedding model is configured` (`provider_runtime.py:1218`), the
knowledge-base task recorded `Indexed 0/1 file(s); 1 failed`, and the document
was still `ready` with `indexing: "processing"` → later `error`. This is
pre-existing ingestion behaviour, unchanged by this phase.

## 9. Outline revision and lesson-draft preservation

Before: any outline save emptied `lessons`, so editing an approved outline
deleted hand-edited lesson work with no warning and no record.

Now:

1. A lesson whose module still exists is left untouched — same text, same
   citations, same state, including `approved`.
2. A lesson whose module was removed is **kept** and marked `superseded` with
   `superseded_reason: "module_removed"` and a timestamp. Its blocks, summary and
   citation ids survive, and its citations still resolve inside the revision.
3. Superseded drafts are read-only (`lesson_superseded`), are excluded from
   publication checks, and never reach a learner.
4. Content is never transferred to a different module automatically; a returning
   module is regenerated instead.
5. An explicit `POST …/lessons/discard-superseded` (UI: "Discard these drafts" →
   "Discard permanently") deletes them, and is refused once the revision is
   approved or published (`revision_immutable`).
6. Re-approving an outline whose remaining lessons are all approved now completes
   the revision (`approved` → `ready_for_publication`) instead of stranding it in
   a state that could never be published.

## 10. Revision concurrency and CAS

Unchanged mechanism, extended coverage: one aggregate row per course, one JSON
document per revision, compare-and-swap on `version`. Tests assert that a stale
writer is refused rather than merged and that preserved drafts survive the
refused write; repeated identical outline edits neither duplicate lessons nor
delete them; an outline edit of an approved revision is refused
(`revision_immutable`); a superseded revision never becomes the published one.

## 11. Localization and RTL

106 keys added to `en`, 105 to `fa-IR`, 106 to `de`, 105 to `de-AT`, 106 to `zh`
(one key already existed in the German and Persian catalogs). Keys follow the
project convention — the English sentence is the key — and values are real
translations, not copied English.

- Persian (fa-IR) RTL verified visually in the browser: `dir="rtl"`,
  `lang="fa-IR"`, headings, state badge ("منتشرشده"), source panel, outline
  editor, lesson cards and the two-step controls all render right-aligned with no
  clipping or overflow visible at the default viewport.
- German copy is added but **not** visually verified; long German labels were not
  exercised in a browser this phase.
- Deliberately untranslated: generated course content (it is data, not UI copy),
  file names, SHA-256 digests, page numbers, and pre-existing navigation strings
  outside this surface.
- Uncertain terminology is flagged for human review: "Course Factory"
  (کارخانه دوره / Kursfabrik / 课程工厂), "outline" (طرح درس / Lehrplan / 大纲),
  "approve" (تأیید / freigeben / 批准) and "publish" (انتشار / veröffentlichen /
  发布). No claim of complete locale coverage is made — `fa-IR` overall remains
  partial by design (see §15).

## 12. Accessibility review

Done by inspection, not by an axe run:

- the busy state is announced (`role="status"` + `aria-live="polite"`), and the
  readiness area is `aria-live="polite"` with `aria-busy` on the section;
- destructive and irreversible actions (publish, discard) require a second,
  clearly labelled confirmation, implemented inline with `role="group"` and an
  accessible name instead of `window.confirm`;
- approval and publication stay distinct actions; the publish button appears only
  when the server's `allowed_actions` says so;
- every input keeps its visible label (`<label>` wrap, `aria-label` on module
  title, section text, lesson title/summary, accept/reject prerequisite);
- citation chips expose the quoted text through `title` and show the server's
  verdict (`page N` + problem code);
- loading/disabled states prevent duplicate submissions.

**Not verified:** real keyboard traversal order, focus restoration after actions,
screen-reader output, contrast measurement, and narrow-viewport layout.

## 13. Test commands and exact results

| Command | Result |
|---|---|
| `pytest deeptutor/learning/tests/test_course_factory_reliability.py -q` | **23 passed** |
| `pytest deeptutor/learning/tests/test_course_factory.py -q` | **42 passed** |
| `npm run test:unit` (vitest) | **197 files / 1175 tests passed**; also reported **36 "unhandled error" entries** — `[vitest-pool]: Worker forks emitted error` / `Worker exited unexpectedly`, no failing test, none referencing course-factory |
| `npm run typecheck` | **exit 0** |
| `npx eslint` on the changed web files | **exit 0** |
| `npm run build` | **exit 0** (§14) |
| `npm run i18n:parity` | **exit 1 — pre-existing** (§15) |
| `npm run i18n:audit` | **exit 1 — pre-existing**, **0** findings for `course-factory` |
| `npm run test:node` | **NOT RUN** |
| Playwright projects | **NOT RUN** — needs a browser binary that was not downloaded |

The 36 worker-fork errors are environmental (forks exiting during a 766 s run on
a slow filesystem); they are reported here rather than smoothed into a clean
pass, and the baseline suite was not re-run to compare them.

## 14. Production build

`npm run build` → **exit 0**, all routes compiled including
`/course-factory` and `/course-factory/[courseId]`, build id written to
`web/.next/BUILD_ID`. The dev server was running during the build and did not
interfere; `typecheck` was re-run afterwards and still exited 0.

## 15. Baseline failures vs new failures

Measured by running both gates in a clean worktree at `821a782b` (the starting
commit) and comparing:

| Gate | Baseline `821a782b` | After this phase |
|---|---|---|
| `i18n:parity` | exit 1 — `de-AT` 924 English keys missing keys, 5458/6629 translated (82.3%, floor 95%); `fa-IR` 922 missing, 50.3% | exit 1 — same missing-key sets, `de-AT` 5564/6735 (82.6%), `fa-IR` 3438/6735 (51.0%) |
| `i18n:audit` | exit 1 | exit 1, identical pre-existing findings, **no** course-factory finding |
| `npm run typecheck` | 0 | 0 |

Translation coverage **rose** for both floored locales (+0.3 pp de-AT, +0.7 pp
fa-IR). No new failure was introduced; the two red gates are pre-existing and
are recorded as unresolved carry-forward work, not as passes.

## 16. Security and ownership results

- Sources still resolve only through `resolve_kb_document_path`; a document the
  account may not read is reported as `preparing` and its digest/page count are
  not exposed (`/sources` returns metadata only, and a test asserts no
  `source_digest` for a foreign document).
- The readiness probe never fabricates metadata: it reports counts
  (`/sources/pending`) or the classified result of a real read.
- Course state remains owner-scoped through the workspace store; a second store
  sees nothing and preserved drafts are not visible cross-account (tested).
- Client input still cannot set state, approval, digest or ownership: request
  models forbid unknown fields.
- Publication still re-verifies every citation against the digest-pinned source;
  superseded drafts are excluded from that check and from learner output.
- No audience, auth, egress or provider gate was changed, and the deterministic
  test generator remains impossible to enable in production.

## 17. Outstanding gaps

1. **No automated browser test** for these surfaces; the journey is manual and
   partly DOM-driven (§5).
2. **`preparing` was not observed live** — only in tests — because this upload
   became ready immediately.
3. **German layout unverified** in a browser; only Persian RTL was checked.
4. **Keyboard, screen-reader and contrast checks not performed** (§12).
5. **`npm run test:node` not run**, and the 36 vitest worker-fork errors were not
   compared against a baseline run.
6. **Two locale gates remain red** for pre-existing reasons (§15); closing them
   is its own data-cleanup task.
7. Course generation is still **PDF-only, one source, first N pages**; re-pin and
   whole-book sectioning remain deferred to 4.17.2.
8. Superseded drafts accumulate in a revision until explicitly discarded or the
   revision is closed; there is no automatic cap.

## 18. Confirmation: no external AI, provider, or download

No live provider was activated. No API key was read or used; no outbound LLM,
ASR, TTS, avatar or other AI-provider call was made; no model, browser binary or
external dataset was downloaded; no egress allowlist or production gate was
changed. The only generator that ran is `deterministic-test-fake`, which performs
no network access. `qwen2.5:7b-instruct` was not used, and no claim about Persian
output quality is made — the Persian strings added here are UI translations,
reviewed for meaning, not model output.

## 19. Git delivery

| | Verified |
|---|---|
| Feature branch | `feat/phase-4.17.1-course-factory-ux`, fast-forwarded into `main` |
| Push target | `origin` only |
| Upstream sentinel | `https://invalid.invalid/DO-NOT-PUSH.git`, unpushed |
| Force-push / reset / clean / stash | none used |
| Staging | exact paths only, verified with `git diff --cached --stat` |
| Scratch removed | `.cf171-home`, `.cf171-server.log`, `.cf171-web.log`, `.cf171-src`, `.tmp-*`, `.venv-e2e` |

| End commit | `3c75dd6b34bafbb7d0052b7822ee2fa30293968f` |
| `main` = `origin/main` | yes, after push |
| Origin URL | `https://hassanbht@github.com/hassanbht/SmartTutor.git` |

The end-commit hash is recorded by a follow-up documentation commit, because a
commit cannot contain its own id.
