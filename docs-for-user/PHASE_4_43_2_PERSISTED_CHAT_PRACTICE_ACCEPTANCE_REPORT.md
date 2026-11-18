# Phase 4.43.2 — Persisted Chat Timeline Practice Cards

**Status: PARTIAL — the central requirement is not implemented.**

The Course Practice card is still a page-level sibling of `<ChatWorkspace />`.
It is not a persisted `MessageBlock`/`MessageSegment` in the conversation
timeline, and no browser journey was executed. This report records the baseline,
the verified current state, and the exact integration work that remains. It does
not claim Chat integration.

## 1. Git / worktree baseline (measured this phase)

```
repo      : D:\Project\DeepTutor-Product
branch    : feat/phase-4.19-visual-tutor-foundation
HEAD      : 159ca107d
staged    : 0
modified  : 48 tracked files
untracked : 314 files
```

No reset, clean, force-checkout, staging, commit or push. `develop/`, remotes,
credentials and prior reports untouched.

## 2. Phase 4.43.1 audit, confirmed again

```
web/app/(workspace)/chat/page.tsx:7              <CoursePracticeCard />
web/app/(workspace)/chat/[sessionId]/page.tsx:7  <CoursePracticeCard />
```

Both are siblings of the workspace component, outside the message pipeline.
Chat's interactive content instead flows through `MessageBlock` /
`MessageSegment` `card` blocks built from persisted `tool_metadata`
(`ask_user`, `mastery_question`).

## 3. Existing Chat event/message architecture (as audited)

- Stream events are normalised and previewed for persistence
  (`deeptutor/.../event_preview.py`) and stored per session in the SQLite chat
  store. `tool_metadata` on a tool event is what makes a card reconstructible.
- The renderer splits assistant messages into `process` / `card` / `answer`
  blocks and dispatches known card discriminators.
- Restoration re-reads the persisted message and rebuilds the card from stored
  metadata, not from the URL.

## 4. Chosen design (specified, not implemented)

A **trusted server-originated card event**, not a fabricated LLM tool call:

1. `POST /api/tutor/practice/chat-card/attach` with `course_id`, `concept_id`
   and the target chat session. The server resolves the same read-only card as
   `chat-card` and, if available, appends **one** event whose metadata is
   `{"card": "course_practice", "version": 1, "course_id", "course_module_id",
   "course_concept_id", "revision", "item_id", "path_id", "session_id"}` —
   identifiers only, never question text, never a key.
2. Persistence reuses the existing session store; no new message store.
3. Idempotency key = `(session_id, path_id, item_id)`; an existing key returns
   the stored segment instead of appending a second one.
4. The renderer gains one `course_practice` branch that calls the existing
   `chat-card` resolver on mount, so every render is re-authorised and
   re-validated (ownership, published revision, item still current, pending or
   graded interaction).
5. Start/Submit keep using `startTutorPractice` / `submitPracticeAnswer` →
   `grade_interaction()`. Restoration performs no start, no grade, no mastery or
   SRS write.
6. Both chat pages drop the sibling mount; the URL parameters remain only as a
   first-navigation hint that triggers attach.

## 5. Why it was not implemented here

The change touches the event schema (which today assumes tool-call origin), the
persistence/normalisation layer, the block splitter and the card dispatcher, plus
both chat pages — and its acceptance requires a real-browser Start/Submit/Reload
journey against a fresh isolated home. Neither the code change nor the browser
proof was completed, so the phase stays PARTIAL.

## 6. What is verified (unchanged from 4.43.1, re-confirmed)

| Check | Result |
| --- | --- |
| `pytest deeptutor/learning/tests/test_chat_practice.py` | 8 passed, exit 0 |
| Focused regression (course factory practice + chat practice + tutor practice) | 38 passed, 7.52s, exit 0 |
| `npm run typecheck` | exit 0 |
| `npm run lint` | exit 0, 0 errors, 57 warnings (inherited baseline) |
| Server-authoritative resolution, complete ref, ambiguity refusal | PASS |
| Read-only resolution (no session on render) | PASS |
| Card component + page mount | PASS |

## 7. Not verified / not done

- Card inside the conversation timeline: **not implemented**.
- Persisted card event and restoration: **not implemented**.
- Idempotency of card creation: **not implemented**.
- Removal of the page-level duplicate mount: **not done**.
- Real-browser journey (Start, Submit, Reload, restart): **not run**.
- Phase 4.42 provenance round-trip and backend-restart test: **not written**.
- Localization (`en`, `de-AT`, `fa-IR`, `zh`) and Persian RTL: **not done**.
- Mobile 390px, keyboard and accessibility checks: **not run**.
- Cross-user browser privacy: **not run**.
- Five-suite / combined live gate: **not run** for this phase.
- Hosted CI, Node 22, production generation: NOT VERIFIED / NOT AVAILABLE.

## 8. Provider brief

`docs-for-user/PHASE_4_43_PRODUCTION_AI_PROVIDER_DECISION_BRIEF.md` exists,
vendor-neutral, unchanged. No provider integrated; no credentials added.

## 9. Inherited limitations (unchanged)

`npm run test:node` 1,453 passed / 11 failed (ten locale/label, one middleware
matcher harness); 57 ESLint warnings; local Node 24.13.1; no hosted Actions run.

## 10. PASS / FAIL / NOT VERIFIED

| Criterion | Status |
| --- | --- |
| Reuse of existing Chat event pipeline | **FAIL (not implemented)** |
| Card inside conversation timeline | **FAIL (not implemented)** |
| Persisted MessageSegment card | **FAIL (not implemented)** |
| Server-originated (not fake tool call) | Design specified, **not implemented** |
| Page-level mount removed | **FAIL (still present)** |
| Context survives `/chat/{sessionId}` | Code-level only, **NOT VERIFIED** |
| Reload restores card and state | **NOT VERIFIED** |
| Restoration is read-only | PASS by current code, **NOT VERIFIED** in browser |
| Idempotency | **FAIL (not implemented)** |
| Canonical start/answer/grading reuse | PASS (code), **NOT VERIFIED** |
| Answer-key privacy | PASS by construction, **NOT VERIFIED** at DOM/network |
| Provenance survives restart | **NOT VERIFIED** |
| Localization + RTL | **FAIL (not implemented)** |
| Backend tests | PASS (8 + 38) |
| Typecheck / lint | PASS (0 / 0 errors, 57 inherited) |
| Browser acceptance / five-suite gate | **NOT VERIFIED** |

## 11. Final state

HEAD `159ca107d`, 0 staged, 48 modified, 314 untracked. The next phase should
implement §4 and prove it with the browser journey in one pass; the design above
is what makes that journey meaningful.
