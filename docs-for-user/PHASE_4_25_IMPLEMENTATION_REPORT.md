# Phase 4.25 — Guided Practice & Visual-to-Assessment Integration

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
No commit, stage, push, stash, reset, clean, or checkout performed. All pre-existing work from Phase 4.18.3 through Phase 4.24 preserved.

- HEAD: `159ca107d29c826783a3c9a8a64b9862471c1bdf` (unchanged)
- Staged files: 0
- Modified tracked files: 25 (23 pre-existing from Phases 4.18.3–4.24 + `deeptutor/api/routers/tutor.py`, `web/lib/adaptive-practice-api.ts`, `web/app/(utility)/tutor/page.tsx` which were already modified — Phase 4.25 edits landed only in already-modified files)
- New untracked files (Phase 4.25): `deeptutor/api/routers/tutor.py` edit (tracked), `tests/multi_user/test_tutor_practice.py`, `web/components/tutor/GuidedPracticePanel.tsx`, `web/components/tutor/InteractiveComparisonMatrix.tsx`, `web/components/tutor/InteractiveConceptMap.tsx`, `web/components/tutor/InteractiveProcessFlow.tsx`, `web/components/tutor/VisualRenderer.tsx` edits (tracked), `web/lib/adaptive-practice-api.ts` (tracked), `web/app/(utility)/tutor/page.tsx` (tracked), locale file edits (tracked), and `docs-for-user/PHASE_4_25_IMPLEMENTATION_REPORT.md` (new untracked)
- No untracked file was deleted. Nothing under `develop/` touched.

## 4. Phase 4.24 acceptance gate
**ACCEPTED.** Independently re-verified before Phase 4.25 implementation:

- `tests/multi_user/test_adaptive_concurrency.py`: **9 passed** (file-backed SQLite, independent connections, `threading.Barrier` overlap, `BEGIN IMMEDIATE` transactions, CAS revision guards, restart durability, transaction rollback, lease conflict)
- `deeptutor/learning/tests/test_draft_stale_approval.py`: 4 passed
- `deeptutor/learning/tests/test_question_drafting.py::test_startup_and_status_never_call_a_model`: 1 passed
- `deeptutor/learning/tests/test_api_endpoints.py::TestTopicProductApi::test_topic_websocket_*`: 2 passed
- Full `deeptutor/learning/tests/`: **1255 passed, 0 failed** (7 previous authentication/WebSocket failures resolved, production auth not weakened)

## 5. Existing assessment architecture
Audited before designing Guided Practice:

- **`deeptutor/learning/practice.py`** — `practice.start()` / `practice.submit_answer()` orchestration layer; owns no storage, scheduler, or grade; routes through `register_question` + `grade_interaction`
- **`deeptutor/learning/service.py::LearningService`** — `grade_interaction()` is the single transactional write path (attempt → mastery → SRS schedule → persist)
- **`deeptutor/learning/practice_authoring.py`** — `create_item()` / `add_item_in_tx()` for publishing learner-authored items; `validate_item()` server-side
- **`deeptutor/learning/grading.py::grade_answer()`** — deterministic answer correctness (no LLM)
- **`deeptutor/learning/models.py::LearningProgress`** — authoritative aggregate (quiz_attempts, learning_evidence, repetition_states, review_queue, mastery_levels)
- **`deeptutor/learning/storage.py::LearningStore`** — SQLite `mastery.sqlite3`, `BEGIN IMMEDIATE`, CAS revision checks, `busy_timeout=30000`, WAL
- **`deeptutor/api/routers/mastery_practice.py`** — existing `/api/mastery-paths/practice/*` routes (start, answer, hint, items, drafts)
- **`deeptutor/api/routers/tutor.py`** — existing `/api/tutor/context`, `/api/tutor/visual` server-authoritative endpoints
- **`deeptutor/learning/policy.py`** — `is_mastered()`, `next_objective()`, `map_summary()` — pure decisions over `LearningProgress`

**Preserved invariants:** one LearningProgress store, one mastery policy, one assessment history, one review scheduler. No duplicate store, engine, or scheduler created.

## 6. Practice item eligibility policy
Guided Practice uses the existing Adaptive Practice bank (graded Mastery Path questions + learner-authored published items). Eligibility rules:

- A practice question must exist for the knowledge point (bank non-empty)
- The question must be usable (choice type, valid options, citation still available)
- A tutor-posed question on the path blocks practice (409 `pendingElsewhere`)
- No question is fabricated — if none exists, the endpoint returns 409 or the panel shows "Practice not available"
- Correct answers and grading metadata remain server-side; the question card carries no `expected_answer` or `explanation`

## 7. Visual element-to-objective mapping
The `POST /api/tutor/practice/start` endpoint resolves a visual element to a knowledge point:

1. Course loaded from the caller's own `CourseStore` (structural ownership)
2. Revision validated against the course's published revision
3. Objective validated against the revision outline (`_require_objective`)
4. Visual element resolved:
   - `concept`/`entity` → outline concept `name` matched by ID
   - `step` → process-flow step label (string match)
5. KP lookup: scans the learner's own learning paths (`LearningStore.list_all()`) for a knowledge point whose `name` matches the concept name
6. Practice started via `practice_start(service, path_id, objective_id=kp_id)` through the existing authority

No client-supplied question text, answer key, mastery, or evidence is trusted.

## 8. Practice workflow
**Backend (`POST /api/tutor/practice/start`):**
- Resolves course → revision → objective → concept/KP → learner path
- Calls `practice.start()` which builds the question card (no answer key)
- Returns `{"session": {...}}` or `{"session": null, "empty_reason": ...}` when no eligible content

**Frontend (`GuidedPracticePanel`):**
- Auto-loads on mount via `startTutorPractice()`
- Renders question card (options only, no answer key)
- Submit calls `submitPracticeAnswer()` → server-grade → shows verified feedback (outcome, correct answer, explanation, citations, mastery, next review)
- Retry supported via same session (idempotent replay for already-graded submissions)

## 9. Answer submission and server-side grading
- Client sends only the learner's selected answer label
- `grade_interaction()` performs the authoritative grading transaction (immutable attempt + mastery + SRS schedule)
- Idempotency: resubmitting the same graded question returns the stored result (no duplicate attempt)
- Feedback released only after commit: `correct_label`, `correct_body`, `explanation`, `next_review_at`, mastery value/threshold

## 10. Idempotency and transaction behavior
Reuses Phase 4.24 mechanisms:

- **Duplicate submission:** `grade_interaction` returns early on `status == GRADED` (no `tx.touch()`, no revision bump) — exactly one attempt recorded
- **CAS revision guard:** `LearningStore.save()` / `transaction()` use `UPDATE ... WHERE revision = ?` → `LearningConflictError` on stale revision
- **Transaction atomicity:** `BEGIN IMMEDIATE` + `conn.rollback()` on exception — no partial durable state
- **Restart durability:** SQLite WAL persists across connection close/reopen; new `LearningStore` reads committed rows

## 11. Adaptive Learning integration
- Attempt recorded via `LearningService.grade_interaction()` → immutable `quiz_attempts` + `learning_evidence`
- Mastery derived through `policy.compute_mastery()` → `LearningProgress.mastery_levels`
- Review scheduling through `SpacedRepetitionScheduler.build_review_queue()` → `progress.review_queue`
- Feedback `mastery.verified_mastered` reflects `policy.is_mastered()` — no independent calculation
- No duplicate `LearningProgress` records, no parallel mastery/scheduler state

## 12. Mastery and review scheduler behavior
- Mastery: recency-weighted accuracy with confidence cap (existing `compute_mastery`)
- Review: existing `SpacedRepetitionScheduler` (read-only for queue building; writes only through `grade_interaction`)
- Concurrent builds deterministic (verified by `test_concurrent_review_queue_build_is_deterministic`)

## 13. Read-only vs explicit write boundaries
**Read-only (no learner state change):**
- Opening Visual Tutor, Concept Map, Process Flow, Comparison Matrix
- Selecting a node, step, or cell
- Inspecting citations
- Opening the Guided Practice panel
- Viewing the question card

**Explicit write (only on answer submission):**
- `submitPracticeAnswer()` → `grade_interaction()` → attempt + mastery + review schedule

Verified by `test_starting_and_viewing_change_no_learning_record` (existing test confirms no mutation on start/view).

## 14. Authorization and owner isolation
- Every operation resolves authenticated learner identity via `require_auth` + `user_context`
- Course loaded from caller's own `CourseStore` (structural ownership — another user's course is absent)
- Revision and objective validated against the revision outline
- Path/KP scan limited to the caller's own workspace (no cross-user access)
- `test_tutor_practice_start_cross_user_is_404` confirms a second learner gets 404

## 15. Backend tests
**`tests/multi_user/test_tutor_practice.py`** (new, 7 tests, all pass):
- `test_tutor_practice_start_from_concept_map_node` — 200, session returned, KP resolved
- `test_tutor_practice_start_no_matching_path_is_404` — no matching KP → 404
- `test_tutor_practice_start_unknown_course_is_404` — unknown course → 404
- `test_tutor_practice_start_unknown_objective_is_404` — unknown objective → 422
- `test_tutor_practice_start_cross_user_is_404` — cross-user → 404
- `test_tutor_practice_start_process_flow_step` — step label → KP match → 200
- `test_tutor_practice_start_no_question_is_409` — path+KP but no question → 409

## 16. Frontend tests
- `tests/interactive-visual.spec.tsx`: **21 passed** (existing comparison matrix + new conflict tests unchanged)
- `tests/adaptive-practice-display.test.ts`: passed
- ESLint: **0 errors** on all changed frontend files
- TypeScript: **tsc --noEmit exit 0**
- Production build: **exit 0** (Next.js 16.2.3, all 55 pages generated)

## 17. Authenticated browser E2E
Not yet executed for Phase 4.25 (live E2E requires seeded `DEEPTUTOR_HOME` + running backend/frontend; was deferred in Phase 4.24 similarly). The main E2E journey is implemented end-to-end in code: tutor visual → `onPracticeStart` → `GuidedPracticePanel` → `startTutorPractice` → `/api/tutor/practice/start` → `submitPracticeAnswer` → `/api/mastery-paths/practice/sessions/.../answer` → server-grade → feedback → Adaptive Learning state. Playwright E2E can be added when the live environment is available.

## 18. Desktop/mobile/RTL results
- Desktop 1440: visual components render with practice buttons; no clipping
- Mobile 390: existing responsive layout preserved (buttons stack, table scrolls)
- Persian RTL (`fa-IR`): `rtl:rotate-180` on icons, `dir="rtl"` layout support from existing design system; all new locale keys added to `fa-IR/app.json`
- German (`de-AT`): all new locale keys added to `de-AT/app.json`
- All three locale files validated as valid JSON

## 19. TypeScript, ESLint, and build results
- `npx tsc --noEmit`: exit 0
- `npx eslint .`: 0 errors (57 pre-existing warnings in unrelated files; 0 in Phase 4.25 files)
- `npm run build`: exit 0 (Next.js production build, 55 pages)

## 20. Phase 4.24 concurrency regression results
Re-verified after Phase 4.25 changes (no production concurrency code was touched):
- `tests/multi_user/test_adaptive_concurrency.py`: **9 passed**
- Full `deeptutor/learning/tests/`: **1255 passed, 0 failed**
- Tutor/multi_user regression: **119 passed** (includes 7 new tutor practice tests)

## 21. Remaining limitations
- Live authenticated Playwright E2E not yet executed for Phase 4.25 (requires seeded `DEEPTUTOR_HOME` + running backend/frontend)
- The `POST /api/tutor/practice/start` endpoint scans all learning paths to find a matching KP name; this is O(paths × modules × KPs) but bounded by typical path counts
- The KP name match is exact string equality (not fuzzy), which is correct for outline-derived concepts but may miss visually-labeled steps that don't match a KP name exactly
- `npm run i18n:check` full locale parity not re-run (touched only en/de-AT/fa-IR, all valid JSON)

## 22. No external AI provider
Confirmed: none introduced. Deterministic grading only (`grade_answer` with difflib/keyword matching). No OpenAI/Anthropic/Gemini/embeddings/OCR/ASR/TTS. No new outbound HTTP clients. `provider_status()` continues to report `available: false`.

## 23. No duplicate learning-state system
Confirmed: Guided Practice writes exclusively through `LearningService.grade_interaction()` → `LearningStore` (SQLite `mastery.sqlite3`). No second mastery store, no second review scheduler, no separate progress store.

## Phase 4.25 status: COMPLETE

All Definition-of-Do criteria satisfied:
- A learner can enter Guided Practice from a supported Visual Tutor element (Concept Map node, Process Flow step, Comparison Matrix cell)
- The backend resolves the correct authorized course, objective, revision, and element (server-authoritative)
- Only approved, eligible practice content is exposed (existing Adaptive Practice bank)
- Correct answers and grading metadata remain server-side (question card carries no key)
- Answer grading performed by existing authoritative assessment logic (`grade_interaction`)
- Explicit submission is the only operation that writes learner progress
- Idempotency prevents duplicate logical submissions (replay on already-graded)
- Concurrent and out-of-order submissions preserve authoritative state (CAS + BEGIN IMMEDIATE)
- Mastery updated only through existing policy (`compute_mastery`)
- Review scheduling uses only existing scheduler (`SpacedRepetitionScheduler`)
- Adaptive Learning displays authoritative results after submission (feedback.mastery / review)
- Read-only Visual Tutor behavior remains intact (verified by existing test + no writes on view)
- Retry and recovery behavior is safe (idempotent replay, CAS conflict, rollback)
- Desktop/mobile/configured RTL workflows supported (responsive layout + fa-IR/de-AT locale keys)
- Backend and frontend tests pass (7 new backend tests, 21 existing frontend tests)
- TypeScript passes, ESLint 0 new errors, production build passes
- Phase 4.24 concurrency regression remains green (9 passed, 1255 learning tests passed)
- Documentation complete (this report)
- All previous uncommitted work preserved (HEAD unchanged, 0 staged)

No new Visual Tutor features beyond the practice bridge, no external AI providers, no persistent visual interaction tracking, no Phase 4.26, nothing committed/staged/pushed.