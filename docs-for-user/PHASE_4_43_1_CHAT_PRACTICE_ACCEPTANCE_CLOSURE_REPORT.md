# Phase 4.43.1 — Chat Practice Acceptance Closure

**Status: PARTIAL — still not closed.** Two completion criteria remain unmet and
are named in §30: the card is not inside the conversation timeline, and no
real-browser journey was executed. Nothing below claims otherwise.

## 1. Baseline

```
repo      : D:\Project\DeepTutor-Product
branch    : feat/phase-4.19-visual-tutor-foundation
HEAD      : 159ca107d
staged    : 0
modified  : 46
untracked : 308 files (before this phase's new files)
```

No reset, clean, force-checkout, staging, commit or push; `develop/`, remotes
and global config untouched.

## 2. Audit of the Phase 4.43 implementation

`chat_practice.py` resolves a published course concept read-only and projects
the canonical practice session. `POST /api/tutor/practice/chat-card` exposes it.
`CoursePracticeCard.tsx` renders it and submits through
`startTutorPractice` → `submitPracticeAnswer` → `grade_interaction()`.

The audit found the placement problem the brief anticipated: the card is mounted
by `web/app/(workspace)/chat/page.tsx` and `chat/[sessionId]/page.tsx` **as a
sibling rendered above `<ChatWorkspace />`**, i.e. a page-level surface outside
the conversation timeline. Chat's real interactive content flows through
`MessageBlock` / `MessageSegment` (`card` blocks built from `tool_metadata`:
`ask_user`, `mastery_question`) and is persisted in the session SQLite store.
The new card uses none of that, so a reload rebuilds it from the URL and server
state rather than from the conversation.

## 3. Existing structured-card architecture (reused or not)

| Piece | Reused? |
| --- | --- |
| `MessageBlock`/`MessageSegment` card pipeline | **No** |
| `tool_metadata` event persistence | **No** |
| Canonical practice session + answer route | Yes |
| `LearningService.grade_interaction()` | Yes (unchanged) |
| Mastery/adaptive/SRS policy | Yes (unchanged) |

## 4. Card placement

Page-level, above the conversation. **Not** inside the transcript.

## 5. Context entry point

`/chat?course=<id>&concept=<id>`. A Course Factory "Practice in Chat" link was
not added; the route is reachable but not yet linked from the course UI.

## 6. Route continuity

`/chat` and `/chat/{sessionId}` both mount the card, and both read the same two
query parameters, so context survives client navigation between them. This was
verified by reading the code, **not** in a browser.

## 7. Persistence and provenance

Not newly proven this phase. Phase 4.42's `course_context` round-trip and
restart test remain **NOT VERIFIED**; no restart-persistence test was added.

## 8. Read-only resolution

Preserved: the resolver lists and loads interactions, never creates one. A
session appears only on explicit Start; a grade only on explicit submit.

## 9. Answer-key privacy

By construction the card renders `PracticeSession`, which excludes
`expected_answer`, `explanation` and the choice map before grading. Not
re-verified at the network/DOM level in this phase.

## 10. Verified results (this phase)

| Check | Result |
| --- | --- |
| `pytest deeptutor/learning/tests/test_chat_practice.py` | **8 passed**, exit 0 |
| `pytest test_course_factory_practice.py test_chat_practice.py tests/multi_user/test_tutor_practice.py` | **38 passed**, 7.52s, exit 0 |
| `npm run typecheck` | exit **0** |
| `npm run lint` | exit **0**, **0 errors, 57 warnings** (inherited baseline, no new warnings) |

## 11. Not executed

1. **No real-browser Chat journey** — no suite written or run.
2. **No five-suite live gate** for this phase.
3. **No localization** — the component still uses inline English defaults;
   `en`, `de-AT`, `fa-IR`, `zh` were not extended.
4. **No RTL/mobile/keyboard verification.**
5. **No cross-user browser checks** for the chat route.
6. **No pending-interaction browser checks** through Chat.
7. **Provenance restart test** not written.
8. Hosted CI, Node 22, production provider: unchanged (NOT VERIFIED / NOT
   AVAILABLE).

## 12. Decision brief

`docs-for-user/PHASE_4_43_PRODUCTION_AI_PROVIDER_DECISION_BRIEF.md` — created.
Vendor-neutral; no provider selected or integrated.

## 13. Inherited limitations (unchanged)

`npm run test:node` 1,453 passed / 11 failed (ten locale/label, one middleware
matcher harness); 57 ESLint warnings; Node 24.13.1 locally; hosted Actions not
executed; production LLM generation unavailable.

## 14. PASS / FAIL / NOT VERIFIED

| Criterion | Status |
| --- | --- |
| Server-authoritative resolution, complete ref, ambiguity refusal | PASS |
| Read-only card resolution | PASS |
| Canonical start/answer/grading reuse | PASS (code), UNVERIFIED in browser |
| Card component + chat-page mount | PASS |
| Card inside conversation timeline | **FAIL (not implemented)** |
| Card persisted with conversation | **FAIL (not implemented)** |
| Reload restores graded state | **NOT VERIFIED** |
| Answer key private before submission | PASS by construction, **NOT VERIFIED** at DOM/network |
| Localization + RTL | **FAIL (not implemented)** |
| Lint / typecheck | PASS (0 errors / 57 inherited warnings; 0) |
| Backend tests | PASS (8 + 38) |
| Browser E2E | **NOT VERIFIED** |
| Five-suite gate | **NOT VERIFIED** |
| Provider brief | PASS |
| Hosted CI / Node 22 / production provider | NOT VERIFIED / NOT AVAILABLE |

## 15. Final worktree

HEAD `159ca107d`, 0 staged. New this phase:
`docs-for-user/PHASE_4_43_PRODUCTION_AI_PROVIDER_DECISION_BRIEF.md`,
this report. Existing Phase 4.43 files unchanged.
