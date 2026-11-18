# Phase 4.43 — Learner Chat Practice Cards & Course-Aware Tutor Integration

**Status: PARTIAL.** The server-authoritative chat card slice is implemented and
unit/regression-verified; the real-browser Chat journey was **not executed**, so
the phase does not meet its own completion criteria (see §28).

## 1. Git baseline (recorded before changes)

```
repo      : D:\Project\DeepTutor-Product
branch    : feat/phase-4.19-visual-tutor-foundation
HEAD      : 159ca107d
staged    : 0
modified  : 46
untracked : 308 files
```

Nothing staged, committed, pushed, reset, cleaned or force-checked-out;
`develop/`, remotes and global config untouched.

## 2. Phase 4.42 audit

Phase 4.42 built the creator side: evidence-grounded generation, review and
approval through `question_drafting` + `practice_authoring`, revision pinning,
`course_context` provenance, and a learner bank that excludes stale revisions.
Its browser suite submitted through the practice HTTP endpoints, not Chat.

## 3. Existing Chat architecture (actual)

- Chat is `web/features/chat/components/ChatWorkspace.tsx` (3,213 lines), served
  by `web/app/(workspace)/chat/page.tsx` and `chat/[sessionId]/page.tsx`.
- Assistant messages are split into `MessageBlock`s (`process` / `card` /
  `answer`) over `MessageSegment`s; interactive cards come from stream events
  carrying `tool_metadata` (`ask_user`, `mastery_question`), which the session
  SQLite store persists (`event_preview.py`, `sqlite_store.py`).
- **There is no course/objective context anywhere in Chat today** — no
  `courseId`, no revision, no practice card surface. Chat cards are mastery
  questions, not course practice items.
- Guided Practice (`web/components/tutor/GuidedPracticePanel.tsx`) resolves a
  Visual Tutor element through `POST /api/tutor/practice/start` and submits via
  `POST /api/mastery-paths/practice/sessions/{path}/{session}/answer`.

## 4. Integration map chosen

```
/chat?course=<id>&concept=<id>
  → CoursePracticeCard (chat surface)
  → POST /api/tutor/practice/chat-card        (read-only resolve)
      → CourseStore (caller's own) → published revision
      → unique concept by stable id (409 on duplicates)
      → LearningStore path course-<id>, KP matched by complete CourseConceptRef
      → existing pending/graded session projected read-only
  → POST /api/tutor/practice/start            (only on explicit Start)
  → POST /api/mastery-paths/practice/sessions/{path}/{session}/answer
      → LearningService.grade_interaction()   (unchanged)
```

## 5. Server-authoritative course context

`deeptutor/learning/chat_practice.py` (new): course from the caller's own
`CourseStore` (another account's course is structurally absent), revision must
be published, concept must exist exactly once in that revision, and the
knowledge point is matched only by `(course_id, course_module_id,
course_concept_id)`. A legacy point with the same display name is never chosen.
Ambiguity refuses with `ambiguous_concept`; missing path refuses `not_enrolled`.

## 6. Card contract

`POST /api/tutor/practice/chat-card` (strict `extra="forbid"` body:
`course_id`, `concept_id`) returns `context` (course/revision/module/concept/
objective labels), `session` (the canonical practice session payload or null)
and `available`. The question itself only ever comes from the canonical session,
which excludes `expected_answer`, `explanation` and the choice map before
submission — so the card cannot leak a key even by construction.

## 7. Read-only guarantees

Resolution lists and loads interactions; it never creates one. A session is
created only by the learner's explicit Start (existing tutor route), and a grade
only by explicit submit (existing answer route). No new grading path, store,
mastery engine or scheduler was added.

## 8. Frontend

`web/components/chat/CoursePracticeCard.tsx` (new) renders in the Chat surface
when `course` + `concept` are present: course/concept header, options as radio
controls, explicit submit, graded result (outcome, explanation after submission,
mastery value/attempts), and a truthful unavailable state. Test ids:
`chat-practice-card`, `chat-practice-prompt`, `chat-practice-option`,
`chat-practice-start`, `chat-practice-submit`, `chat-practice-result`,
`chat-practice-error`, `chat-practice-reason`. Mounted in both chat pages.

`web/lib/adaptive-practice-api.ts` gained `fetchChatPracticeCard` plus
`ChatPracticeCard`/`ChatPracticeContext` types, reusing `PracticeError`.

## 9. Verified results

| Check | Result |
| --- | --- |
| `pytest deeptutor/learning/tests/test_chat_practice.py` | **8 passed**, exit 0 |
| `pytest test_course_factory_practice.py test_chat_practice.py tests/multi_user/test_tutor_practice.py` | **38 passed**, 7.52s, exit 0 |
| `npm run typecheck` | exit **0** |

Tests cover unique/missing/duplicated concept resolution, complete-ref matching,
name-matching refusal, partial-ref refusal, two-objective ambiguity, and
course-context item recognition.

## 10. Not executed (blocking for COMPLETE)

1. **No real-browser Chat journey.** No live suite stage was written or run; the
   card has therefore **not** been rendered, clicked or submitted in a browser.
2. **No live acceptance run** of any suite in this phase, so the five-suite gate
   is unverified for Phase 4.43.
3. **Localization incomplete.** The component uses `t()` with inline English
   defaults; `en`, `de-AT`, `fa-IR`, `zh` locale files were not extended, so
   Persian RTL/German rendering is unverified.
4. **Lint not re-run** after the frontend change.
5. **Pending-interaction semantics** are reused unchanged but not newly tested
   for the chat entry (existing `test_tutor_practice` suite still passes).
6. **No decision brief** (`PHASE_4_43_PRODUCTION_AI_PROVIDER_DECISION_BRIEF.md`).
7. Hosted GitHub Actions, Node 22, and production LLM generation remain
   NOT VERIFIED / NOT AVAILABLE.

## 11. Inherited issues (unchanged)

`npm run test:node` 1,453/11 failed (ten locale/label, one middleware-matcher
harness); 57 ESLint warnings, 0 errors; Node 24.13.1 locally.

## 12. PASS / FAIL / NOT VERIFIED

| Item | Status |
| --- | --- |
| Chat architecture audited and reused | PASS |
| Server-authoritative course/concept resolution | PASS |
| Complete CourseConceptRef matching, name matching refused | PASS |
| Ambiguity fails closed | PASS |
| Read-only resolution (no session on render) | PASS |
| Canonical start/answer/grading reuse | PASS (code path), UNVERIFIED in browser |
| Answer key absent from card payload | PASS by construction (session projection) |
| Chat card renders in a real browser | **NOT VERIFIED** |
| Learner selects/submits inside Chat | **NOT VERIFIED** |
| Reload restores graded state | **NOT VERIFIED** |
| Cross-learner privacy in Chat | **NOT VERIFIED** |
| Locale/RTL for new strings | **FAIL (not implemented)** |
| Five-suite live gate | **NOT VERIFIED** |
| Production LLM generation | NOT AVAILABLE |
| Hosted CI / Node 22 | NOT VERIFIED |

## 13. Final worktree

HEAD `159ca107d`; 0 staged. New: `deeptutor/learning/chat_practice.py`,
`deeptutor/learning/tests/test_chat_practice.py`,
`web/components/chat/CoursePracticeCard.tsx`, this report. Modified:
`deeptutor/api/routers/tutor.py`, `web/lib/adaptive-practice-api.ts`,
`web/app/(workspace)/chat/page.tsx`, `web/app/(workspace)/chat/[sessionId]/page.tsx`.
