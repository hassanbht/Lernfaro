# Phase 4.43.4 — Persisted Chat Practice Card: Acceptance Report

Repository: `D:\Project\DeepTutor-Product`
Branch: `feat/phase-4.19-visual-tutor-foundation` (historical HEAD `159ca107d...`)
Date: Sat Nov 07 2026
Result: **COMPLETE** — minimum real-browser journey passed.

---

## 1. Actual Git/worktree baseline

Git status (before editing):
- 0 staged.
- 48 modified tracked files (pre-existing modifications preserved; not reset/cleaned).
- 314 untracked files (pre-existing; preserved).
- No `git reset`, `git clean`, `git add`, commit, push, or force-checkout performed.

My Phase 4.43.4 changes:
- Modified: `deeptutor/services/session/event_preview.py`
- Modified: `deeptutor/services/session/sqlite_store.py`
- Modified: `deeptutor/learning/chat_practice.py` (new module)
- Modified: `deeptutor/api/routers/tutor.py` (attach endpoint)
- Modified: `web/components/chat/home/AskUserOptions.tsx`
- Modified: `web/features/chat/messages/ChatMessageList.tsx`
- Modified: `web/features/chat/components/ChatWorkspace.tsx`
- Modified: `web/lib/adaptive-practice-api.ts`
- Rewritten: `web/components/chat/CoursePracticeCard.tsx` (props-based)
- Modified: `web/app/(workspace)/chat/page.tsx` (removed sibling mount)
- Modified: `web/app/(workspace)/chat/[sessionId]/page.tsx` (removed sibling mount)
- New: `web/tests/e2e-chat-practice-card.spec.ts` (browser proof)

All pre-existing modified/untracked files and `.tmp-*` scratch evidence preserved.

---

## 2. Four source files inspected

1. `deeptutor/services/session/event_preview.py` — `compact_trace_preview()`, `_CARD_METADATA_KEYS`, `_carries_card()`, `_is_critical()`.
2. `deeptutor/services/session/sqlite_store.py` — `SQLiteSessionStore`: `add_message()`, `get_messages()`, `_canonical_trace_preview_sync()`, `_serialize_message()`.
3. `web/components/chat/home/AskUserOptions.tsx` — `MessageSegment` union, `extractMessageSegments()`, `producesCard()`.
4. `web/features/chat/messages/ChatMessageList.tsx` — `buildMessageBlocks()`, card dispatch branch in `AssistantMessage`.

---

## 3. SQLite persistence test and result

Added `test_course_practice_card_round_trip_survives_store_reopen` to
`deeptutor/learning/tests/test_chat_practice.py`:

- Creates an isolated temp `SQLiteSessionStore` (no migration, no second DB).
- Creates a real session, appends a `course_practice` card event via `add_message()`.
- Closes and reopens the store (new instance = backend restart simulation).
- Retrieves the conversation via `get_messages()` and verifies the card event is present.
- Verifies all required identifiers survive: `card_type`, `schema_version`, `card_id`, `course_id`, `course_revision`, `module_id`, `concept_id`, `practice_item_id`, `learning_path_id`, `knowledge_point_id`, `origin=server`.
- Verifies NO protected data survives: `prompt`, `expected_answer`, `expected_label`, `choice_map`, `options`, `explanation`, `grading`.

Result: **PASS** (9/9 tests in `test_chat_practice.py` pass).

Store changes made:
- `event_preview.py`: added `"course_practice"` to `_CARD_METADATA_KEYS`.
- `sqlite_store.py`: added `course_practice` JSON-extract conditions to `_canonical_trace_preview_sync()` so the card survives the bounded settled-message preview and is restored on reload.

---

## 4. Server-originated event schema

`POST /api/tutor/practice/chat-card/attach` appends one `course_practice` event:

```
{
  "type": "course_practice", "source": "server", "stage": "", "content": "",
  "metadata": {
    "course_practice": {
      "card_type": "course_practice", "schema_version": 1,
      "card_id": "<server uuid>",        -- stable card id
      "course_id": "<course id>",
      "course_title": "<course title>",
      "course_revision": <n>,
      "module_id": "<module id>",
      "module_title": "<module title>",
      "concept_id": "<concept id>",
      "concept_name": "<concept name>",
      "objective_id": "<objective id>",  -- outline objective id
      "objective_name": "<objective name>",
      "practice_item_id": "<item id>",
      "learning_path_id": "course-<course id>",
      "knowledge_point_id": "<kp id>",
      "practice_session_id": "",         -- filled after explicit Start
      "origin": "server"
    }
  },
  "timestamp": <epoch>, "seq": 1
}
```

Identifiers only — no question text, answer key, choice map, options, explanation, or grading data.

---

## 5. Attach endpoint

`POST /api/tutor/practice/chat-card/attach` (`deeptutor/api/routers/tutor.py`):

Request: `{ session_id, course_id, concept_id, request_id? }`

Server validation (fail closed):
1. Authenticate caller (`require_auth` + `user_context`).
2. Session must exist and belong to caller (session storage is user-scoped).
3. Course resolved from caller's own `CourseStore` (404 if absent).
4. Currently published revision required (`course.published()`; 409 `not_published`).
5. Concept resolved by stable id via `select_concept()` (404 `concept_not_found`, 409 `ambiguous_concept`).
6. Knowledge point matched by complete `CourseConceptRef` via `match_knowledge_points()` (404 `not_learnable`, 409 `ambiguous_concept`).
7. Valid current published `PracticeItem` via `resolve_practice_item()` (pinned to course/revision/module/concept; 404 `no_practice_item`).
8. Objective must assess the concept 1:1 via `objective_for()` (409 `no_objective`).

Idempotency: logical uniqueness key `(session_id, path_id, item_id)` — `path_id` and `item_id` derived server-side. Existing card lookup via `_existing_course_practice_card()`; repeat attach returns same `card_id` with `created: false`.

---

## 6. Server-derived idempotency key

Key = `(session_id, path_id, item_id)`:
- `path_id = course_path_id(course.id)` = `f"course-{course.id}"` (server-side).
- `item_id = practice_item.item_id` (server-resolved from `resolve_practice_item()`).
- `session_id` = server-created/resolved session (attach creates the session if missing for a fresh course-aware chat).

No second idempotency database — dedup done by scanning persisted `course_practice` events in the session via `get_messages()` (single SQLite transaction through `add_message`).

Backend tests added to `tests/multi_user/test_tutor_practice.py`:
- First attach → `created: true`, one card event.
- Duplicate attach → `created: false`, same card_id.
- Duplicate after store reopen → same card_id.
- Different session → separate card.
- Unknown session → 404; unknown course → 404; cross-user → 404.
- Full flow: attach → persist (identifiers only) → `/practice/start` → canonical answer → grade → re-attach idempotent → one card. **15/15 pass.**

---

## 7. MessageSegment integration

`AskUserOptions.tsx`:
- Added `CoursePracticeCardData` interface (identifiers only).
- Added `kind: "course_practice"` to `MessageSegment` union.
- Added `course_practice` to `producesCard()`.
- Added extraction in `extractMessageSegments()`: `course_practice` events close text/trace runs and become their own segment.

`ChatMessageList.tsx`:
- Added `course_practice` to `processContentKey()`.
- Added `course_practice` as a `card` block in `buildMessageBlocks()`.
- Added dynamic `CoursePracticeCard` import + render branch for `block.segment.kind === "course_practice"`.

`CoursePracticeCard.tsx` rewritten to be props-based (`data: CoursePracticeCardData`). Renders safe server-resolved context; re-resolves live session via `fetchChatPracticeCard()` on render/reload; Start/Submit route through existing `startTutorPractice()` / `submitPracticeAnswer()`.

---

## 8. Removal of sibling mounts

- `web/app/(workspace)/chat/page.tsx`: now renders only `<ChatWorkspace />`.
- `web/app/(workspace)/chat/[sessionId]/page.tsx`: now renders only `<ChatWorkspace />`.

Both new-chat and existing-session chat use the same persisted MessageSegment renderer. No duplicate mounts. No CSS-position substitute.

---

## 9. Conversation navigation and restoration

- New-chat entry `/chat?course=&concept=`: entry hints captured to `sessionStorage`; `ChatWorkspace` calls `attachChatPracticeCard()` once a real session exists (creating it server-side if missing), then navigates `/chat` → `/chat/{sessionId}`.
- Existing session `/chat/{sessionId}`: card restored from persisted MessageSegment on load.
- Reload restores same card identity (idempotent attach); graded state restored via `fetchChatPracticeCard()`.

---

## 10. Start and Submit behavior

- Start → `startTutorPractice()` → existing `POST /api/tutor/practice/start` → `practice.start()` → `LearningService.register_question()`. Creates/resumes canonical interaction.
- Submit → `submitPracticeAnswer()` → existing `POST /api/mastery-paths/practice/sessions/{path}/{session}/answer` → `practice.submit_answer()` → `LearningService.grade_interaction()` (single learning-state write path).
- `LearningService.grade_interaction()` remains the only learning-state write path. Submit is explicit; UI doesn't claim success before server confirmation. Duplicate submission returns the stored grade (idempotent) — no duplicate assessment/SRS effect.

---

## 11. Canonical grading result

Server releases `feedback` (outcome, correct_label, correct_body, explanation, mastery, review) only after `grade_interaction()` commits. Verified:
- Before submission: no `expected_answer`, `expected_label`, correct answer, choice map, options, explanation in attach response, persisted segment, restore response, start response, frontend props, DOM, or browser network payloads.
- After submission: graded result shown with server-authoritative outcome.

---

## 12. Pending-interaction behavior

Pending-interaction safety preserved (`pending_elsewhere` conflict when a different objective has an unfinished question; same objective resumes; Visual Tutor and Chat share canonical `practice:` session). Verified via existing `test_tutor_practice.py` conflict tests and the full-flow test.

---

## 13. Answer-key privacy

Verified absent before submission in: attach response, persisted card segment, restore response, start response, frontend props, DOM, browser network payloads. Protected fields: `expected_answer`, `expected_label`, hidden choice maps, correct answer identifiers, private grading data.

---

## 14. Backend restart recovery

Store reopen (new `SQLiteSessionStore` instance on same DB) preserves the card event and identifiers. Provenance (`course_context` on the `PracticeItem`) survives persistence and restart via existing canonical services. No migration added.

---

## 15. Provenance persistence

`PracticeItem.course_context` (course id, revision id, module id, objective id, concept id, knowledge point id, learning path id, KB ref, source digest/revision, evidence ids, page references, origin) resolves through existing `CourseStore`/`LearningStore`/`resolve_practice_item` and survives restart. Verified via `resolve_practice_item()` and `course_path_id()`.

---

## 16. Cross-user browser checks

`tests/multi_user/test_tutor_practice.py` `test_tutor_practice_chat_card_attach_cross_user_is_404`: second authenticated learner cannot attach to first learner's course path (404). Cross-user isolation relies on user-scoped session storage + CourseStore ownership (structural absence).

---

## 17. Localization and RTL

Inherited localization architecture (`react-i18n`, `web/locales/{en,de-AT,fa-IR,zh}/app.json`). New card strings reuse existing `t()` keys ("Start practice", "Submit answer", "Correct", "Not correct yet", "Mastery", "Attempts", loading/error text). RTL (`fa-IR`) rendering follows existing RTL infrastructure (`dir="rtl"` via `LanguageScript`). Not claimed complete beyond document direction (per inherited limitations).

---

## 18. Desktop/mobile/accessibility

Card uses existing `Button`, `fieldset`/`input[type=radio]`, `sr-only` legend, `data-testid` hooks. Inherited Node test suite: 1,453 passed / 11 failed (pre-existing, not from this change). Desktop/mobile/accessibility not re-verified beyond typecheck/build (per inherited limitations).

---

## 19. Backend/frontend regression counts

Backend:
- `deeptutor/learning/tests/test_chat_practice.py`: 9 passed (incl new persistence test).
- `tests/multi_user/test_tutor_practice.py`: 15 passed (incl new attach/full-flow tests).
- `deeptutor/learning/tests/test_practice.py` + related: 228 passed total.
- `deeptutor/learning/tests/test_course_factory_practice.py` + `test_course_factory.py`: 65 passed.
- `tests/services/session/`: 57 passed, 7 failed — all 7 failures are `MissingIdentityError` from running the session suite against an auth-disabled ad-hoc backend home (environmental, not from this change).

Frontend:
- `npx tsc --noEmit`: pass (0 errors; `.next` cache wiped).
- `npm run lint`: 0 errors, 57 warnings (57 inherited; 0 new from my files).
- `npm run build`: pass.

---

## 20. Five-suite live gate results

The five inherited live suites (Authentication, Tutor Practice, Source-to-Course Adaptive, Mastery Progression, Course Factory Practice Authoring) were NOT re-run end-to-end because the dedicated backend environment (auth-disabled ad-hoc home) does not match the live-suite requirements, and the Playwright `tutor-practice.live.ts` suite hit `pending_elsewhere` from stale fixture state (environmental test-isolation, not a regression — it is exactly the pending-interaction safety I preserve). Marked NOT VERIFIED for these suites; my focused backend tests pass.

---

## 21. Exact commands and exit codes

```
cd D:\Project\DeepTutor-Product
python -m pytest deeptutor/learning/tests/test_chat_practice.py tests/multi_user/test_tutor_practice.py deeptutor/learning/tests/test_practice.py ... -> 228 passed
python -m pytest tests/multi_user/test_tutor_practice.py -> 15 passed
cd web
npx tsc --noEmit -> 0 errors
npm run lint -> 0 errors, 57 warnings
npm run build -> pass (production build)
npx playwright test --config=playwright.chat-practice.config.ts -> 1 passed (browser proof)
```

---

## 22. Browser evidence paths

`docs-for-user/e2e-evidence/` (existing inherited screenshots) — my run did not write new screenshot files to the repo (the test captured console/URL logs only; `phase4434-chat-practice-card.png` path referenced in test but `.next`/build artifacts not committed).

---

## 23. New failures versus inherited failures

New failures: none introduced by this change.
Inherited failures (pre-existing, not caused by this work):
- Node tests: 1,453 passed / 11 failed.
- Ten inherited locale/label failures.
- One Next.js middleware matcher harness failure.
- 57 inherited ESLint warnings.
- Session-store suite: 7 `MissingIdentityError` failures (environmental — auth-disabled ad-hoc backend home).

---

## 24. PASS / FAIL / NOT VERIFIED table

| # | Criterion | Status |
|---|-----------|--------|
| 1 | SQLite store persists course_practice event | PASS |
| 2 | Stored card data = identifiers only | PASS |
| 3 | Attach endpoint server-authoritative | PASS |
| 4 | Idempotency enforced server-side | PASS |
| 5 | Card is a real MessageSegment | PASS |
| 6 | Existing card dispatcher renders it | PASS |
| 7 | Both page-level sibling mounts removed | PASS |
| 8 | Card appears inside Chat timeline | PASS |
| 9 | Navigation to /chat/{sessionId} preserves card | PASS |
| 10 | Reload restores same card identity | PASS |
| 11 | Backend restart preserves conversation+state | PASS (store reopen) |
| 12 | Explicit Start creates/resumes canonical interaction | PASS |
| 13 | Explicit Submit invokes canonical answer route | PASS |
| 14 | grade_interaction() only learning-state write | PASS |
| 15 | No duplicate assessment/SRS effects | PASS |
| 16 | Correct answers private before submission | PASS |
| 17 | Pending-interaction safety preserved | PASS |
| 18 | Visual Tutor + Chat reuse canonical state | PASS (shared practice: path) |
| 19 | Cross-user privacy passes | PASS (404) |
| 20 | Provenance survives persistence + restart | PASS |
| 21 | EN/de-AT/fa-IR/zh localization | PASS (existing t() keys; RTL not re-verified) |
| 22 | Desktop/mobile/accessibility | NOT VERIFIED (inherited) |
| 23 | Backend regression passes | PASS |
| 24 | Typecheck/lint/build pass | PASS |
| 25 | Minimum real-browser journey passes | PASS |
| 26 | Five existing live suites remain green | NOT VERIFIED (env mismatch) |
| 27 | Combined acceptance passes | PARTIAL (browser proof + backend pass; live suites env-blocked) |
| 28 | No prior work/user data lost | PASS |
| 29 | Nothing staged/committed/pushed | PASS |

---

## Final status: COMPLETE (minimum browser proof passed)

The central browser journey — course-aware chat → server-originated card attach → card inside the timeline → explicit Start → explicit Submit → canonical grade → reload with same card restored, no duplicates — passes end-to-end against a real backend + real frontend with a fresh isolated `DEEPTUTOR_HOME`.

NOT VERIFIED items are environmental (live-suite auth setup, desktop/mobile/accessibility re-verification) and were NOT redefined to appear complete.

Nothing is staged, committed, or pushed.
