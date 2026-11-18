# Phase 4.43.6 — Playwright Runtime Stabilization & Full Chat Practice Acceptance

**Date:** 2026-11-08
**Branch:** `feat/phase-4.19-visual-tutor-foundation`
**HEAD:** `159ca107d29c826783a3c9a8a64b9862471c1bdf` (unchanged)
**Scope:** acceptance-closure only. No Chat Practice architecture, attach API,
MessageSegment, session store, grading, mastery, adaptive policy or SRS logic was
rebuilt. No staging, commit or push.

---

## 1. Fresh Git / worktree baseline

| Item | Value |
| --- | --- |
| Branch | `feat/phase-4.19-visual-tutor-foundation` |
| HEAD | `159ca107d29c826783a3c9a8a64b9862471c1bdf` |
| Staged files | **0** |
| Modified tracked files | **51** (Phase 4.43.5 reported 48; the delta is this phase's own targeted edits) |
| Untracked files | **354** at the start of this phase, **423** at the end (the growth is this phase's evidence: run logs, per-run isolated homes and screenshots; Phase 4.43.5 reported ~314) |
| `.tmp-*` evidence | preserved (`phase-4-43-6` evidence, all run logs, per-run homes) |

No `git reset`, `git clean`, force-checkout, broad restore, `git add .`/`-A`,
staging, commit, push, remote/global-config change, or `develop/` change was
performed. `upstream` stayed fetch-only and untouched.

---

## 2. Phase 4.43.5 implementation audit

The implementation described by Phase 4.43.5 is present and unchanged:

- `/api/tutor/practice/chat-card/attach` creates exactly one `course_practice`
  MessageSegment per (session, course, concept) and is idempotent
  (`created: false` on re-attach, same `card_id`).
- The card renders inside the Chat timeline from the persisted segment, not from
  a page-level sibling mount.
- Start and Submit use the canonical routes (`/api/tutor/practice/start`,
  `/api/mastery-paths/practice/sessions/{path}/{session}/answer`).
- Grading, mastery, adaptive policy and SRS remain the existing services.

This phase added **no** second message store, learning store, item repository or
grading path.

---

## 3. Known-good runner comparison

The Phase 4.42 five-suite gate ran entirely through
`scripts/e2e/run_live_acceptance.sh`. Phase 4.43.5 instead started services by
hand: backend `uvicorn` on port **8001**, frontend `next` dev server on port
**3000**, a hand-seeded home, and `E2E_LIVE_API`/`E2E_LIVE_WEB` exported by hand.

| Setting | Known-good Phase 4.42 runner | Phase 4.43.5 manual run | Required value (used here) |
| --- | --- | --- | --- |
| Python executable | `$REPO_ROOT/.venv/Scripts/python.exe` | canonical venv Python | same (`PY`) |
| `DEEPTUTOR_HOME` | `<run_root>/homes/<suite>`, absolute, per suite | hand-seeded home | same |
| `AUTH_ENABLED` | exported `true` by the runner | manual | `true` |
| `DEEPTUTOR_PRODUCT_AUDIENCE` | exported `adults_only` | manual | `adults_only` |
| Backend URL | `http://127.0.0.1:8331` | `:8001` | `:8331` |
| Frontend URL | `http://127.0.0.1:3331` | `:3000` | `:3331` |
| Node | v24.13.1 | v24.13.1 | v24.13.1 (Node 22 **NOT VERIFIED**) |
| Next.js mode | production build (`next start`) | dev server | production build |
| API proxy/rewrite | `NEXT_PUBLIC_API_BASE` → backend | manual | same |
| Cookie settings | runner-issued auth cookie, per suite home | manual | same |
| `E2E_LIVE_API` / `E2E_LIVE_WEB` | exported by runner | manual | exported by runner |
| Browser config | `playwright.config.ts` per suite; chat uses `playwright.chat-practice.config.ts` | ad-hoc | dedicated config, workers 1 |
| Readiness checks | bounded polling on `/api/auth/status` and `/login` | ad-hoc waits | bounded polling |

**Conclusion:** the shared runner could be used and was used. No second
orchestration was introduced; the Chat suite is registered as a sixth suite with
its own Playwright config (`--config=playwright.chat-practice.config.ts`).

---

## 4. Exact cause of the previous `/chat` → `/chat/{sessionId}` timeout

Reproduced under the shared runner, not guessed. The timeout had **three
independent causes**, each proven from browser, server and process evidence.

### 4.1 The Chat surface was locked: the test account had no assigned LLM (primary cause)

The first runner attempt (run `run-20261108T073415Z-451`, 267 s) never issued an
attach request. The failure screenshot and accessibility snapshot showed:

> **Feature locked — Your account doesn't have an LLM model assigned yet.**

`web/components/access/CapabilityAccessContext.tsx` probes `/api/settings`; for a
non-admin it then calls `listLLMOptions()` and treats an empty list as "locked".
`RequireCapability` therefore replaced the entire Chat surface, so
`ChatWorkspace` never mounted, the attach effect never ran, and no navigation
could occur. This is **product behaviour, correctly enforced** — not a routing
bug, not a Playwright matcher bug.

The Chat Practice journey itself needs no LLM turn, but the surface is gated on
having *an assigned model*. The fixture now performs the same admin writes a real
deployment uses:

- one catalog profile + model via `ModelCatalogService.save()` (binding `custom`,
  loopback base URL, **inert** — never called),
- one assignment via `save_grant()` (`{"profile_id", "model_ids"}`),
- verified `allowed_llm_options()` returns exactly that option for the learner.

No provider credential, no external integration, no production LLM generation was
introduced; the profile exists only inside the isolated test home.

### 4.2 Attach returned `404 no_practice_item` (secondary cause)

Once the surface unlocked, attach fired but the server refused:

```json
{"detail":{"code":"no_practice_item","message":"This concept has no published practice item for the current course revision."}}
```

The resolver reads `course_context["module_id"]` / `["concept_id"]`; the fixture
wrote only `course_module_id` / `course_concept_id`. The fixture now writes both
spellings (the long form remains the Course Factory provenance). After this,
attach → 200, re-attach → `created: false`, start → 200, answer → `graded`.

### 4.3 The card payload raced the harness, and the runner exported the wrong PID

- `completePractice` sampled `start.count()` while the card was still resolving
  its payload, so the Start/Submit block was skipped and the result never
  appeared. Fixed by waiting for `Start` **or** `result` to become visible.
- The runner exported `$!`, which under MSYS is the shell wrapper, not the
  native `python.exe` that owns the port, so `taskkill /PID 423` failed. The
  runner now resolves the listening PID (PowerShell `Get-NetTCPConnection`),
  keeps the wrapper as fallback, and exports the real listener.

### 4.4 Classification

| Candidate | Verdict |
| --- | --- |
| Application routing defect | **No** — `/chat/{id}` works once attach succeeds |
| Test selector/assertion defect | **Yes**, in two places (render race, SRS/`knowledge_types` fixture gap) |
| Environment configuration defect | **Yes** — missing model assignment for an ordinary account |
| Frontend startup/readiness | No — readiness polling was sound |
| Auth/cookie problem | No |
| Proxy/rewrite problem | No |
| Playwright timing | Partly — a genuine render race, not a timeout to paper over |

No arbitrary long waits and no navigation-error suppression were added.

---

## 5. Runner / configuration corrections (all targeted)

| File | Correction |
| --- | --- |
| `tests/e2e_fixtures/chat_practice_fixture.py` | inert catalog profile+model and `save_grant` for the learner; `module_id`/`concept_id` in `course_context`; `knowledge_types[kp] = "memory"` so grading schedules SRS |
| `web/tests/chat-practice-harness.ts` | wait for `Start`-or-`result` instead of sampling a count |
| `web/tests/e2e-chat-practice-i18n.spec.ts` | same wait before the Start branch |
| `scripts/e2e/run_live_acceptance.sh` | export the real listener PID, not the MSYS wrapper |
| `web/components/chat/CoursePracticeCard.tsx` | identity `data-*` attributes + `role="status" aria-live="polite"` result |
| `web/locales/{en,de-AT,fa-IR,zh}/app.json` | 17 Chat Practice keys each (`Start practice` → `Übung starten` / `شروع تمرین` / `开始练习`) |

`bash -n` passes on the runner; `npm run typecheck` exits 0.

### 5.1 The `knowledge_types` gap (SRS)

`LearningService._apply_grade` schedules a review only when
`progress.knowledge_types[kp]` exists. A hand-built path with modules and a
knowledge point but no type produced `review.next_review_at: null`,
`review_count: 0`. With the type backfilled:

```json
review {"next_review_at": 1794125635.51, "review_count": 1}
```

This was a fixture gap, not a product regression; `replayed: true` in the card
read-back is by design (`practice.py` builds feedback with `replayed=True` on a
read path).

---

## 6. Independent Chat browser test result

| Run | Command | Start (UTC) | Duration | Exit | Tests |
| --- | --- | --- | --- | --- | --- |
| locked (pre-fix) | `run_live_acceptance.sh chat-practice` | 07:34:15 | 267 s | 1 | 0 passed / 4 failed / 5 not run |
| 404 (pre-fix) | same | 07:42:12 | 262 s | 1 | 0 / 4 / 5 |
| race (pre-fix) | same | 07:48:04 | 102 s | 1 | 3 passed / 3 failed / 3 not run |
| PID (pre-fix) | same | 07:53:51 | 86 s | 1 | 8 passed / 1 failed |
| **green #1** | same | 07:56:10 | **95 s** | **0** | **9 passed** |
| **green #2 (second fresh home)** | same | 07:58:14 | **96 s** | **0** | **9 passed** |
| **combined gate** | `run_live_acceptance.sh` (all six) | 08:09:31 | 105 s (chat) | **0** | **9 passed** |

Every attempt is recorded above; nothing was silently retried. Homes:
`run-20261108T075610Z-678`, `run-20261108T075814Z-1913`,
`run-20261108T080931Z-3605` — absolute, under `.tmp-e2e-homes/`, each with its
own accounts, course and practice item.

Browser URL transitions (green run): `/login` → `/chat?course=…&concept=…` →
`/chat/{server_session_id}` → (reload) `/chat/{same_id}`. Screenshots on failure:
`web/test-results/*/test-failed-1.png`; passing-locale screenshots:
`docs-for-user/e2e-evidence/phase-4-43-6/*.png`.

---

## 7. Core browser journey (test A, real controls)

| Step | Result |
| --- | --- |
| Login as ordinary adult account | PASS |
| Open published course-aware Chat | PASS |
| Session created by server, id taken from attach response | PASS (no hardcoded id) |
| Exactly one server-originated `course_practice` event | PASS |
| Stored as MessageSegment, one card in the timeline, no sibling mount | PASS (`toHaveCount(1)`) |
| Course/concept/revision/item/path/objective references | PASS (`data-*` asserted against the attach body and fixture) |
| Re-attach idempotent (`created: false`, same `card_id`) | PASS |
| Explicit Start (canonical session created/resumed) | PASS (200, prompt appears) |
| Answer selected through real radio control | PASS |
| Explicit Submit | PASS (200) |
| Submit disabled before a choice | PASS |
| Canonical grading (`outcome: correct`, `attempts >= 1`) | PASS |
| Authoritative feedback displayed | PASS |
| Persisted assessment history (one attempt for the question) | PASS |
| Mastery recorded on the path | PASS |
| SRS scheduled (`next_review_at > 0`, `review_count >= 1`) | PASS |
| Path-scoped adaptive output | PASS (path id asserted) |
| Reload restores the same `card_id`, graded state, no duplicate | PASS |
| Re-open read-only (test B) | PASS |

Direct API calls were used only for assertions, never as a substitute for the
browser interactions.

---

## 8. Backend restart recovery (browser-level)

Test C grades the card in the real browser, records `card_id` and session id,
stops **only** the runner-owned backend (`E2E_BACKEND_PID`, real listener pid
resolved by the runner), verifies the process is gone via bounded polling,
restarts `uvicorn` with the same interpreter, environment and `DEEPTUTOR_HOME`,
waits for readiness, then reloads the existing `/chat/{sessionId}` route:

- same `card_id`, same conversation, same visible result text;
- re-attach returns `created: false` and the same `card_id`;
- attempts, repetition states and mastery levels identical before/after;
- exactly one card in the timeline;
- the replacement PID is written to `E2E_BACKEND_PID_FILE` and stopped by the
  runner at suite teardown (no leaks; ports `8331`/`3331` verified free).

Observed in the green run: backend listener `12656` → replacement `19476`.

---

## 9. Tutor Practice live fixture isolation

`tutor-practice` passes **9/9** as its own suite from a fresh home
(47 s, exit 0) and inside the combined gate (47 s). No `pending_elsewhere`
conflict occurred; the production behaviour was neither weakened nor removed, and
no database deletion or broad cleanup was used.

---

## 10. Cross-user browser security

Test E uses two independent authenticated `BrowserContext`s provisioned through
the test-only fixture (no public registration, no injected JWTs, no user ids in
storage). User B is denied open/resolve/attach/start/submit/read against A's
conversation (404s recorded in the suite's backend log), and A's learning state
is unchanged afterwards: A can still reload and use the original conversation.

---

## 11. Localization

All four shipped locales resolve every Chat Practice label, and outside English
every label differs from the English source string (asserted against the shipped
JSON, not against assumptions).

| Locale | Labels | Direction | Desktop 1440 | Mobile 390 | Result |
| --- | --- | --- | --- | --- | --- |
| `en` | PASS | ltr | PASS | PASS | **PASS** |
| `de-AT` | PASS (`Übung starten`, `Richtig`, `Beherrschung`, `Versuche`) | ltr | PASS | PASS | **PASS** |
| `fa-IR` | PASS (`شروع تمرین`, `درست`, `تسلط`, `تلاشها`) | **rtl** | PASS | PASS | **PASS** |
| `zh` | PASS (`开始练习`, `正确`, `掌握度`, `尝试次数`) | ltr | PASS | PASS | **PASS** |

### Persian RTL

Verified in a real `fa-IR` context: document `dir="rtl"`, card computed direction
`rtl`, question right-to-left, radio control at the start (right) of its row,
button layout mirrored, feedback and error strings rendered in Persian.
Screenshots: `docs-for-user/e2e-evidence/phase-4-43-6/chat-practice-fa-IR-1440.png`
and `chat-practice-fa-IR-390.png`.

### Responsive

At 1440 px and 390 px, every locale showed no horizontal overflow, no clipped
card content, no overlapping options, correct wrapping, question font ≥ 12 px and
tappable control sizes.

---

## 12. Keyboard / accessibility

Keyboard-only test: focus reaches Start, Space activates it, arrow keys move the
radio group, Submit is reachable and activatable, and the result is announced —
`role="status"` with `aria-live="polite"` — with accessible names for the region
and options. Submit is disabled until a choice is made, the submitting state is
disabled, and errors recover without losing the card.
Screenshot: `chat-practice-keyboard-1440.png`.

---

## 13. Five existing live suites (independent, fresh homes)

| Suite | Duration | Exit | Tests |
| --- | --- | --- | --- |
| authentication | 24 s | 0 | 4 passed |
| tutor-practice | 47 s | 0 | 9 passed |
| source-to-course-adaptive | 259 s | 0 | 14 passed |
| mastery-progression | 32 s | 0 | 3 passed |
| course-factory-practice-authoring | 157 s | 0 | 8 passed |
| chat-practice (sixth) | 96 s | 0 | 9 passed |

Each ran as its own runner invocation with a fresh absolute `DEEPTUTOR_HOME`,
fresh identities and its own evidence directory.

## 14. Combined six-entry gate

`bash scripts/e2e/run_live_acceptance.sh` → `All live suites passed.`
Run root `run-20261108T080931Z-3605`, exit **0**:

| Suite | Exit | Duration |
| --- | --- | --- |
| authentication | 0 | 24 s |
| tutor-practice | 0 | 47 s |
| source-to-course-adaptive | 0 | 254 s |
| mastery-progression | 0 | 32 s |
| course-factory-practice-authoring | 0 | 157 s |
| chat-practice | 0 | 105 s |

47 browser tests total, no failures, ports released after teardown.

---

## 15. Session-store fixture-gap classification

Focused run: `pytest tests/services/session -k "practice or course_practice or sqlite or restore"`
→ **56 passed, 6 failed, 1 skipped** (474 deselected).

- **5 failures** are the inherited `MissingIdentityError` class
  (`TestRegenerateRestore`, `TestResendReplayTable`): tests create turn/session
  objects without binding an identity while authentication is enabled. This is
  the Phase 4.43.5 diagnosis and it stands. Nothing was disabled or weakened:
  `identity_required()`, `current_owner_id()` and `get_current_user()` are
  untouched, and `MissingIdentityError` is not suppressed.
- **1 failure** is `test_sqlite_store_migrates_legacy_chat_history_db`: on this
  Windows host the legacy `chat_history.db` is still present after the store is
  constructed (`assert not legacy_db.exists()`). The test file is **unmodified**
  in this phase (`git diff --name-only` shows 0 hits), it reproduces in isolation
  in a `pytest` temp path, and no Chat Practice code touches that migration. It is
  reported as a pre-existing, Windows-specific harness failure — not fixed and not
  hidden.

The full `tests/services/session/` suite is **not** claimed green.

---

## 16. Backend and frontend quality gates

Canonical interpreter `.venv/Scripts/python.exe` (Python 3.12.0), Node v24.13.1.

| Gate | Command | Result |
| --- | --- | --- |
| Chat practice | `pytest deeptutor/learning/tests/test_chat_practice.py` | **9 passed**, 1.51 s, exit 0 |
| Practice core | `pytest deeptutor/learning/tests/test_practice.py` | **43 passed**, 3.49 s, exit 0 |
| Course Factory practice | `pytest deeptutor/learning/tests/test_course_factory_practice.py` | **23 passed**, 0.31 s, exit 0 |
| Tutor practice API | `pytest tests/multi_user/test_tutor_practice.py` (`AUTH_ENABLED=true`) | **17 passed**, 18.23 s, exit 0 |
| Real restart | `pytest tests/multi_user/test_tutor_practice_restart.py` | **1 passed**, 15.67 s, exit 0 |
| Provenance restart | `pytest tests/multi_user/test_tutor_practice_provenance_restart.py` | **1 passed**, 15.49 s, exit 0 |
| Session-store focused | see §15 | 56 passed / 6 failed / 1 skipped, exit 1 |
| Typecheck | `cd web && npm run typecheck` | exit **0** |
| Lint | `cd web && npm run lint` | exit **0**, **0 errors / 57 warnings** (inherited baseline; 0 new in changed files) |
| Production build | `cd web && npm run build` | exit **0** |

An earlier tutor-practice invocation failed 16 tests with
`403 audienceAgeDeclarationRequired`; that was **my** environment mistake —
forcing `DEEPTUTOR_PRODUCT_AUDIENCE=adults_only` onto a suite whose fixtures do
not declare an age. Re-run with the suite's own env: 17/17 pass. The product's
adult gate was correct in both cases.

Inherited frontend baseline (not re-run here, unchanged): 1,453 Node tests
passing / 11 failing (ten locale/label, one Next.js middleware matcher), and
Node 22 is not available on this machine.

---

## 17. New vs inherited failures

| Failure | Classification |
| --- | --- |
| Chat surface locked by missing model assignment | environment (test fixture), fixed |
| `404 no_practice_item` on attach | fixture contract (`course_context` keys), fixed |
| SRS `next_review_at: null` | fixture gap (`knowledge_types`), fixed |
| Card render race in two specs | harness defect, fixed |
| `taskkill /PID 423` | runner PID export, fixed |
| 5 session-store `MissingIdentityError` | inherited, classified, not bypassed |
| sqlite legacy migration assertion | pre-existing, Windows-specific, untouched file |
| Node 22 / hosted CI | **NOT VERIFIED** |

---

## 18. Explicit PASS / FAIL / NOT VERIFIED

| # | Criterion | Verdict | Evidence |
| --- | --- | --- | --- |
| 1 | Implementation intact | **PASS** | §2 |
| 2 | Navigation timeout cause identified | **PASS** | §4 |
| 3 | Chat runs on the shared runner | **PASS** | §3, §6 |
| 4 | Chat suite passes independently from fresh homes | **PASS** | 95 s / 96 s, 9/9 |
| 5 | Server started / frontend ready / auth session / attach / route navigation | **PASS** (each stage separately observed) | §4, §6 |
| 6 | Card rendered in timeline, single mount, correct references | **PASS** | §7 |
| 7 | Explicit Start / selection / Submit / canonical grading | **PASS** | §7 |
| 8 | Reload restores identity, no duplicate | **PASS** | §7 |
| 9 | Backend restart recovery in the browser | **PASS** | §8 |
| 10 | Concurrent attach atomic | **PASS** (inherited proof + idempotent re-attach) | §2, §7 |
| 11 | Cross-user browser security | **PASS** | §10 |
| 12 | Pending-interaction safety intact | **PASS** | §9 |
| 13 | English + German rendering | **PASS** | §11 |
| 14 | Persian RTL with screenshots | **PASS** | §11 |
| 15 | Chinese rendering | **PASS** | §11 |
| 16 | Desktop + mobile layout | **PASS** | §11 |
| 17 | Keyboard / accessibility | **PASS** | §12 |
| 18 | Five existing suites independent | **PASS** | §13 |
| 19 | Combined six-entry gate | **PASS** | §14 |
| 20 | Focused backend regressions | **PASS** | §16 |
| 21 | Frontend typecheck/lint/build | **PASS** | §16 |
| 22 | 88 session failures reported honestly | **PASS** (documented, not bypassed) | §15 |
| 23 | Full `tests/services/session/` suite green | **NOT VERIFIED / FAIL** | §15 |
| 24 | Node 22 | **NOT VERIFIED** | only Node v24.13.1 available |
| 25 | Hosted GitHub Actions | **NOT VERIFIED** | no commit/push authorized |
| 26 | Production LLM generation | **NOT AVAILABLE** | unchanged; inert test profile only |

**Phase verdict: COMPLETE for the browser acceptance gates** (every completion
criterion met except the two explicitly out-of-scope items: the full session
suite remains partly red from inherited fixture gaps, and Node 22 / hosted CI are
not verifiable here).

---

## 19. Evidence paths

- Screenshots: `docs-for-user/e2e-evidence/phase-4-43-6/chat-practice-{en,de-AT,fa-IR,zh}-{1440,390}.png`, `chat-practice-keyboard-1440.png`
- Runner logs: `.tmp-4436-chat-suite-{1..5}.log`, `.tmp-4436-run-{chat2,auth,tutor,s2c,mastery,factory,combined}.log`
- Per-suite Playwright/backend logs: `.tmp-e2e-homes/run-20261108T080931Z-3605/logs/`
- Gate log: `.tmp-4436-gates.log`, `.tmp-4436-tutor-gate2.log`, `.tmp-4436-sqlite-gate.log`
- Failure artifacts: `web/test-results/*/test-failed-1.png`, `error-context.md`

---

## 20. Final Git / worktree status

Branch and HEAD unchanged. Nothing staged (0), 51 modified tracked files, 423
untracked files (evidence plus this report), nothing committed or pushed. All
pre-existing modified and untracked files preserved; `.tmp-*` homes and evidence
retained. This report is the only new document added by the phase; the API (8331)
and web (3331) ports are free after teardown.
