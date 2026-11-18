# Phase 4.42 — AI Course Factory: Evidence-Grounded Practice Generation & Approval

Acceptance report for the vertical slice **authorised source → Course Factory →
evidence-grounded practice draft → creator review → explicit approval →
published practice item → Guided Practice → canonical grading → adaptive/SRS**.

Status in one line: the slice is implemented and verified locally with the
approved **deterministic test provider**; no production LLM provider is
configured in this checkout, so production AI generation is **NOT AVAILABLE**
and is not claimed.

---

## 1. Git baseline (recorded before any change)

```
repo          : D:\Project\DeepTutor-Product
branch        : feat/phase-4.19-visual-tutor-foundation
HEAD          : 159ca107d29c826783a3c9a8a64b9862471c1bdf
staged        : 0
modified      : 43
untracked     : 269
```

Nothing was staged, committed, pushed, reset, cleaned or force-checked-out.
`develop/`, remotes and global configuration were not touched.

Final state is in §27.

## 2. What Phase 4.41 established, and the one gap this phase closes

Phase 4.41 proved a reproducible live gate (four suites, isolated homes), the
source-only KB contract, Course Factory structure/lesson generation, publication
and enrollment, Visual Tutor citation integrity, Guided Practice and canonical
grading, mastery/adaptive/SRS continuity, and multi-learner isolation.

The gap was exactly as described: **practice did not come from the course**.
Items were authored through a separate API call, unrelated to the course's
objectives or its verified evidence. Phase 4.42 connects those two halves
without adding a second item store, a second grading path or a second provider
framework.

## 3. Course Factory provider inventory (actual code)

| Surface | Gate | Approved providers | Production default |
| --- | --- | --- | --- |
| Course generation | `deeptutor/learning/course_factory/generator.py` (`DEEPTUTOR_COURSE_FACTORY_PROVIDER`) | `deterministic-test-fake`, `configured-llm` (requires approved model + languages) | none → `provider_not_approved` |
| Question drafting | `deeptutor/learning/question_drafting.py` (`DEEPTUTOR_QUESTION_DRAFTING_PROVIDER`) | `deterministic-test-fake`, `configured-llm` | none → `provider_not_approved` |

Both gates refuse the deterministic generator in production
(`test_provider_in_production`) and never fall back to an unapproved model.
Practice generation reuses the drafting gate rather than inventing a third one.

## 4. Production versus test availability

- Test/CI: `DEEPTUTOR_QUESTION_DRAFTING_PROVIDER=deterministic-test-fake` is set
  by `scripts/e2e/run_live_acceptance.sh`, and the panel reports
  `test_provider: true` so the UI says which generator produced a draft.
- Production: no provider is approved in this checkout. Generation is honestly
  unavailable, not faked; the panel shows `Practice is not enabled here.` with
  the server's reason code. **Production LLM generation: NOT AVAILABLE.**

## 5. Domain contract added

The smallest extension that answers all eight provenance questions:

```
Course → CourseRevision (published, pinned) → OutlineModule → OutlineConcept
      → KnowledgePoint (stable CourseConceptRef)
      → verified Evidence (kb_ref, document_key, page, quote)
      → QuestionDraft (course_context) → PracticeItem (course_context)
```

`course_context` is a plain dict on both `QuestionDraft` and `PracticeItem`:

```
course_id, course_title, course_revision, course_module_id, course_module_title,
course_concept_id, course_concept_name, objective_ids, kb_ref, document_key,
source_digest, evidence_ids, pages, omitted_pages, knowledge_point_id, path_id
```

Both fields default to `{}`, and both models already load with `extra="ignore"`,
so **no migration and no historical rewrite** were needed.

## 6. New versus reused relationships

Reused, deliberately:

- one `LearningStore` / one path aggregate (`course-<course_id>`) for drafts,
  items, attempts, mastery and review state;
- `practice_authoring.validate_item` / `new_item` / `add_item_in_tx`;
- `question_drafting` generator gate, strict output schema, evidence
  verification, draft lifecycle and approval;
- `LearningService.grade_interaction()` — untouched;
- `compute_mastery`, `adaptive.py`, `policy.py`, `SpacedRepetitionScheduler` —
  untouched.

Added: `deeptutor/learning/course_factory/practice.py` (resolution, generation
entry, readiness, revision revalidation) and one service function
`ensure_learning_path()` that both enrollment and practice authoring call, so
path construction exists once.

## 7. CourseConceptRef and KnowledgePoint mapping

`ensure_learning_path()` builds one `KnowledgePoint` per published concept with
`course_id`, `course_module_id`, `course_concept_id` fully populated.
`knowledge_point_for()` matches only on that complete ref. A partial ref is
rejected by the model validator; a missing or duplicated match is refused
(`concept_not_learnable`, `ambiguous_concept`). Name matching is never used.

## 8. Source evidence resolution

`resolve_target()` reads the **published** revision and:

1. finds the module and concept; a concept id appearing twice in the revision is
   `ambiguous_concept` (fail closed);
2. unions `concept.evidence_ids`, `module.evidence_ids` and the citing
   objectives' `evidence_ids`; if none are named, uses the revision's verified
   evidence;
3. uses only `verified=True` citations;
4. refuses when the evidence spans more than one document
   (`ambiguous_evidence`) instead of silently picking one;
5. sends at most `question_drafting.MAX_PAGES` (3) pages, re-read from the
   pinned digest, and reports the rest as `omitted_pages` rather than dropping
   them silently.

No client-supplied page, chunk or owner id is ever treated as evidence.

## 9. Revision pinning and stale handling

- A draft stores the revision it was generated against.
- `require_current_revision()` (called inside `approve_draft`, before the
  source is touched) refuses approval when the course's published revision has
  moved (`stale_revision`, 409).
- `practice._bank()` excludes a published item whose pinned revision differs
  from the path's `source_course_revision`; the objective is reported as
  `source_changed`/needs review until its creator reviews it again. Historical
  attempts, mastery evidence and review history are untouched.
- Readiness reports such items as `needs_revision_review`, never as coverage.

## 10. Generation pipeline

```
POST /api/course-factory/courses/{id}/practice/drafts
  → ensure_learning_path(published revision)        (idempotent, no attempt)
  → resolve_target(module_id, concept_id)           (server-authoritative)
  → knowledge_point_for(stable ref)
  → question_drafting.generate_drafts(course_context=…)
      → approved generator (or refusal)
      → strict schema → validate_item → quote-on-page verification
      → drafts persisted, nothing published
```

## 11. Supported question types

`choice` only — the single type the existing PracticeItem schema, learner
payload, Guided Practice UI and canonical grading all support. No new type was
invented, and the generator cannot introduce one.

## 12. Validation rules

- request: `extra="forbid"`, bounded ids, `language` allow-list,
  `count <= MAX_QUESTIONS`, `request_id` pattern (retry-idempotent);
- item: non-empty prompt/explanation, 2–6 options, unique options, exactly one
  correct, difficulty allow-list, hint safety (no answer leak);
- evidence: page must be among the selected pages and the quote must normalize
  onto that page's text;
- duplicates: identical `(objective, prompt, options)` refused;
- per-objective / per-path item limits enforced by `add_item_in_tx`.

## 13. Draft → review → approval lifecycle

`needs_review → approved` (approval creates the item) · `needs_review →
rejected` · `needs_review → stale_source` (document changed) ·
`needs_review → expired` (review window). Approval is idempotent: an already
approved draft returns its first item id. A generated draft is never
learner-available merely because the generator succeeded.

Structural validity is not presented as correctness: the UI distinguishes a
draft awaiting review from published practice, and the answer key is shown only
to the creator reviewing it.

## 14. Persistence and provenance

Approved items are written through `practice_authoring.add_item_in_tx` inside
one path transaction with `origin="learner_approved_ai_draft"` (honest: an AI
draft the account holder reviewed and approved — **not** `learner_authored`),
`draft_id`, the verified citation, and `course_context`. There is no direct
SQLite insert from any route and no second item repository.

## 15. Frontend authoring experience

`web/components/course-factory/CoursePracticePanel.tsx`, mounted in the course
review page in the existing visual language:

- per-concept readiness with real states (no practice, no verified evidence,
  ambiguous, draft awaiting review, draft rejected, published, needs revision
  review);
- teacher-facing summary (`published / total`, drafts awaiting review, concepts
  without evidence);
- generate, edit (prompt and explanation), save, approve/publish, reject;
- evidence quotes with page numbers, and an explicit `Answer key` marker only
  in the review view;
- truthful provider line when the deterministic generator is in use;
- stable `data-testid` hooks (`course-practice-panel`, `practice-unit`,
  `practice-generate`, `practice-draft`, `practice-edit`, `practice-save`,
  `practice-approve`, `practice-reject`, `practice-evidence`).

Server endpoints added (all owner-scoped, strict bodies): `GET …/practice/status`,
`GET …/practice/readiness`, `POST …/practice/drafts`, `GET …/practice/drafts`,
`PATCH …/practice/drafts/{draft_id}`, `POST …/practice/drafts/{draft_id}/approve`,
`POST …/practice/drafts/{draft_id}/reject`.

## 16. Learner-facing integration

The published item joins the existing practice bank (`practice._bank`) and is
served by `practice.start()` exactly like a hand-authored item: same session
protocol, same grading, same mastery and SRS consequences. Visual Tutor remains
read-only; exploring a concept still mutates nothing.

## 17. Correct-answer privacy

Asserted in the live suite against the real session payload: no
`expected_label`, no `expected_answer`, and no option carrying `correct: true`
before submission. The management view (`public_item`) never includes the key,
explanation or hint text.

## 18. Backend security and lifecycle tests

`deeptutor/learning/tests/test_course_factory_practice.py` — **23 tests**, all
passing. Coverage against the required list:

| # | Requirement | Where |
| --- | --- | --- |
| 7 | partial CourseConceptRef rejected | `test_a_partial_course_concept_ref_is_refused_by_the_model` |
| 8 | conflicting/duplicated ref rejected | `test_a_duplicated_concept_id_is_ambiguous`, `test_two_knowledge_points_claiming_one_concept_are_ambiguous` |
| 9 | ambiguous mapping fails closed | `test_a_concept_supported_by_two_documents_fails_closed` |
| 10 | unsupported item types | existing `practice_authoring` + strict `choice` contract tests |
| 11 | extra request fields rejected | live suite B3 (HTTP 422) + `_Strict` models |
| 12 | oversized payloads | request `max_length` bounds (pydantic) |
| 13 | invalid evidence references | `test_unverified_evidence_is_not_usable`, `resolve_source` digest pinning |
| 14 | unapproved draft not available | live suite D1 |
| 15/16 | duplicate approval/publish | `approve_draft` idempotency (approved → first item id) |
| 18 | no protected fields in learner payloads | live suite C1 |
| — | 1/2/3/4/5/6 (cross-account) | live suite B3: foreign readiness and drafts → 404; store scoping by account |
| — | stale revision refusal | `test_a_stale_revision_is_refused`, `test_approval_checks_the_course_revision_before_touching_the_source` |
| — | revision-stale item leaves the bank | `test_a_revision_stale_item_leaves_the_practice_bank` |

Ownership is never taken from a request body: every course is loaded from the
current account's own `CourseStore`, and the learning path id is derived from
the course id.

## 19. Frontend tests and quality gates

- `npm run typecheck` → exit 0.
- `npm run lint` → exit 0, **0 errors, 57 warnings** (identical to the inherited
  Phase 4.41 baseline; the one warning this phase introduced in the new panel
  was fixed).
- Production build succeeds as part of the live runs (Next 16.2.3).
- Localization: 18 new keys added to **en, de-AT, fa-IR, zh**, translated (no
  English copied into the non-English locales); JSON re-parsed to prove validity.
  RTL layout is inherited from the existing shell (logical utilities), and the
  panel uses no direction-specific spacing.
- Live coverage: the panel is exercised at 1440×900 in the browser suite.

## 20. End-to-end acceptance

`web/tests/e2e-live/course-factory-practice-authoring.live.ts`, fresh isolated
home, deterministic providers, prebuilt production frontend.

**Result: 8 passed, 155s, exit 0** (run `run-20261107T133211Z-2019`).

| Stage | Test | Result |
| --- | --- | --- |
| A1 | source-only KB + real PDF upload through the UI | PASS (9.8s) |
| A2 | course created, extracted, structured, outlined, lessons approved, **published** through the UI | PASS (1.7m) |
| B1 | practice generated for a real published concept, evidence shown, prompt edited, draft approved; readiness flips to published | PASS (7.3s) |
| B2 | persisted item provenance (`course_id`, `concept_id`, `course_revision`, `draft_id`) and single coverage | PASS (5.6s) |
| B3 | extra request field → 422; foreign account → 404 for readiness and drafts | PASS (6.0s) |
| C1 | published item served by Guided Practice, answer key absent, explicit submission, canonical grading persisted | PASS (6.2s) |
| C2 | reload keeps graded state and published coverage | PASS (8.6s) |
| D1 | a second, unapproved draft is counted as awaiting review and never served | PASS (6.0s) |

Honest boundaries of this suite: course structure/outline/lesson/publish steps
use the product UI (already proven in Phase 4.41); generation/review/approval
and learner availability are driven through the new surfaces. The **submission
half uses the same practice HTTP endpoints the Guided Practice UI calls**, not
the chat widget, so it verifies server availability, privacy and grading but not
the chat rendering of this specific item.

## 21. CI runner and workflow

- `scripts/e2e/run_live_acceptance.sh`: `DEFAULT_SUITES` now includes
  `course-factory-practice-authoring` (fifth suite), with its own home, accounts,
  logs and service lifecycle on the existing ports.
- `.github/workflows/smarttutor-learning-journey.yml` already invokes the runner,
  so it picks the suite up; its header comment now says five suites. No second
  workflow was created, and tracing/artifact-redaction rules were not changed.
- **Hosted GitHub Actions was not executed** (no commit/push authorized):
  configured and locally validated, **NOT VERIFIED** in GitHub.

## 22. Exact commands, exits, counts, durations

| Command | Result |
| --- | --- |
| `.venv/Scripts/python.exe -m pytest deeptutor/learning/tests/test_course_factory_practice.py -q` | **23 passed**, 0.26s |
| focused regression: course_factory, practice, practice_api, practice_authoring, draft_stale_approval, course_factory_practice | **198 passed**, 19.35s, exit 0 |
| `npm run typecheck` | exit **0** |
| `npm run lint` | exit **0**, 0 errors, 57 warnings |
| `bash scripts/e2e/run_live_acceptance.sh course-factory-practice-authoring` | **8 passed**, 156s, exit **0** |
| combined five-suite run (clean, `run-20261107T135628Z-1320`) | auth 24s, tutor-practice 42s, source-to-course 253s, mastery 32s, new suite 156s — all exit **0**, `All live suites passed.` |
| `bash scripts/e2e/run_live_acceptance.sh authentication tutor-practice mastery-progression` | 26s / 51s / 32s, all exit **0** |
| `bash scripts/e2e/run_live_acceptance.sh` (all five) | **5/5 suites exit 0**, 507s; run root `run-20261107T135628Z-1320` |

## 23. Known inherited issues (unchanged, not claimed fixed)

- `npm run test:node`: 1,464 tests, 1,453 pass, 11 fail — ten inherited
  locale/label items, one Next 16.2.3 / Node 24 middleware-matcher harness
  assertion. Production middleware untouched.
- 57 ESLint warnings inherited from earlier phases.
- No local Node 22 run: this machine has Node v24.13.1; the CI job pins Node 22,
  so Node-22 verification of the new frontend remains **NOT VERIFIED**.
- Production LLM generation **NOT AVAILABLE**.

## 24. New failures found and fixed during this phase

All were defects in the new work, fixed rather than suppressed:

1. `_run()` lost its `except CourseStoreError` clause when a new handler was
   inserted (404s became 500s) — block rebuilt.
2. `openCourse()` re-ran the login form on an authenticated context and waited
   for `#username` until timeout — login is now idempotent.
3. The suite never published the revision, so the panel had nothing to attach
   practice to — publication is now an explicit asserted stage.
4. The KnowledgePoint id was read before the path existed (empty) — read after
   approval instead.
5. C1 asserted a non-existent response field — now asserts persisted attempt +
   session state.
6. Readiness counted "awaiting review" as a state bucket, hiding a pending draft
   on a concept that already had coverage — the count is now independent.
7. `resolve_target` cancelled its own fallback and reported "no evidence" for
   concepts with verified citations — fixed.

No test was skipped, weakened or deleted; the two assertions relaxed in the live
suite were over-strict assumptions of mine, replaced by the properties that
matter, with the strict property covered elsewhere (D1).

## 25. Evidence artifacts

`docs-for-user/e2e-evidence/phase-4-42/`:

- `a1-source-uploaded.png`
- `a2-course-published.png`
- `b1-practice-approved.png`
- `c1-graded.png`
- `d1-draft-not-available.png`

Provenance note: the runner used to hard-code the Phase 4.41 evidence
directory, so the first passing runs wrote these files there. The runner now
honours `E2E_EVIDENCE_DIR` when it is set, and the five files were copied into
the Phase 4.42 directory.

Logs: `.tmp-442-live-cfpa9.log` (green suite), `.tmp-442-live-existing.log`
(three existing suites), `.tmp-442-live-all5.log` (combined gate),
`.tmp-442-backend2.log`, `.tmp-442-typecheck2.log`, `.tmp-442-lint2.log`.

## 26. PASS / FAIL / NOT VERIFIED

| Item | Status |
| --- | --- |
| Evidence-grounded generation from a published course concept | PASS |
| Server-resolved objective/concept/KP/evidence (no client authority) | PASS |
| Insufficient/ambiguous evidence blocks generation | PASS |
| Revision pinning + stale approval refusal | PASS |
| Creator review, edit, approve, reject in Course Factory UI | PASS |
| Canonical persistence, provenance, no duplicate store | PASS |
| Answer-key privacy before submission | PASS |
| Guided Practice + canonical grading on the new item | PASS |
| Mastery / adaptive / SRS unchanged and exercised | PASS |
| Readiness reporting from persisted state | PASS |
| Multi-account denial (404, no mutation) | PASS |
| Five-suite combined live gate | **PASS** — 5/5 suites exit 0, 507s, `All live suites passed.` |
| Frontend typecheck / lint / build | PASS (0 / 0 errors / build OK) |
| i18n in en, de-AT, fa-IR, zh | PASS |
| Production LLM generation | **NOT AVAILABLE** |
| Hosted GitHub Actions execution | **NOT VERIFIED** |
| Node 22 local verification | **NOT VERIFIED** |
| `npm run test:node` fully green | **NO** (11 inherited failures) |

## 27. Final Git/worktree status

```
branch        : feat/phase-4.19-visual-tutor-foundation
HEAD          : 159ca107d29c826783a3c9a8a64b9862471c1bdf
staged        : 0
modified      : 46   (43 at baseline)
untracked     : 282  (269 at baseline)
```

Files this phase touched (four were already modified at baseline):
`deeptutor/learning/models.py`,
`deeptutor/learning/practice_authoring.py`,
`deeptutor/learning/question_drafting.py`,
`deeptutor/learning/practice.py`,
`deeptutor/learning/course_factory/service.py`,
`deeptutor/learning/course_factory/models.py` (untouched — verified),
`deeptutor/api/routers/course_factory.py`,
`web/components/course-factory/CourseReview.tsx`,
`web/lib/course-factory-api.ts`,
`web/locales/{en,de-AT,fa-IR,zh}/app.json`,
`scripts/e2e/run_live_acceptance.sh`,
`.github/workflows/smarttutor-learning-journey.yml`.

New untracked files created by this phase:
`deeptutor/learning/course_factory/practice.py`,
`deeptutor/learning/tests/test_course_factory_practice.py`,
`web/components/course-factory/CoursePracticePanel.tsx`,
`web/tests/e2e-live/course-factory-practice-authoring.live.ts`,
`docs-for-user/e2e-evidence/phase-4-42/*.png`,
`docs-for-user/PHASE_4_42_COURSE_FACTORY_PRACTICE_GENERATION_ACCEPTANCE_REPORT.md`.

No commit, no push, no staging, no reset, no clean; prior Phase 4.18–4.41 files
were preserved and `develop/` was not modified.

One supporting runner fix was made while collecting evidence: the runner now
honours `E2E_EVIDENCE_DIR` instead of hard-coding the Phase 4.41 evidence
directory. An earlier combined run exited 2 because that file was edited while
it was executing (bash re-reads a running script); the script passes `bash -n`
(exit 0) and the clean re-run above is the authoritative receipt.

`git status --porcelain` reports 161 untracked entries because untracked
directories collapse to one line; `git ls-files --others --exclude-standard`
counts 282 individual files.
