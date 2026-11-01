# Phase 4.16.7 — Learning Journey Completion & Windows Reliability

**Status: COMPLETE WITH LIMITATIONS.**

An Adaptive Practice session now runs end to end against a real backend (present →
hint → answer → grade → replay → isolation), the reported Windows Calendar 500 was
investigated and **did not reproduce** (its real cause is identified below and no
fix was invented), stale-source approval is proven to refuse without publishing
anything, and the Persian RTL learning surfaces were checked in a real browser.
Two gaps remain and are stated in §11: the Dito selection hand-off was not driven,
and the draft-review surface was not re-checked in RTL.

## 1. Verified commits

| | Commit |
|---|---|
| Start | `aa85886c2f236b3ca70c674a5e06a8b7c68330b6` (verified `main` = `origin/main`, clean) |
| End | the commit that adds this file — `git log -1 --format=%H -- docs-for-user/PHASE_4_16_7_LEARNING_JOURNEY_AND_WINDOWS_RELIABILITY.md` |

## 2. Upstream release check and decision

`git fetch upstream --tags` was clean. The highest stable tag is still **`v1.7.1`**
(`f7aed0744c36c5afef16a4261c31ebee1208cac2`), which is also the tip of
`upstream/main`; `git rev-list --left-right --count main...upstream/main` is
**33 ahead / 0 behind**. Nothing new upstream since the v1.7.1 integration
recorded in `upstream-baseline.json`, so **no merge was attempted** and
`merge-base(main, upstream/main)` remains the recorded baseline. No upstream
commit was integrated merely because it existed.

## 3. Files changed

| File | Change |
|---|---|
| `tests/api/test_calendar_timezone_contract.py` | new — 13 tests: supported zones, the Phase 4.16.6 request shape, safe 400, DST, serialization |
| `deeptutor/learning/tests/test_draft_stale_approval.py` | new — 4 integration tests over the real `approve_draft` transaction |
| `web/tests/e2e-live/learning-live.live.ts` | extended — full practice lifecycle; UI guard moved to declaration time (see §11.1) |
| `docs-for-user/PHASE_4_16_7_LEARNING_JOURNEY_AND_WINDOWS_RELIABILITY.md` | new — this report |
| `docs-for-user/e2e-evidence/phase-4.16.7-practice-fa-IR.png` | new — RTL practice surface |

No production code changed. Nothing in `deeptutor/learning/practice.py`,
`practice_authoring.py`, `question_drafting.py` or the routers needed a change:
every behaviour the phase set out to verify already worked, and the two findings
that survived investigation are not products of those modules.

## 4. Adaptive Practice lifecycle

Real endpoints only (`/api/mastery-paths/practice/*`), no mocked API:

```
topic (no model)            POST /api/mastery-paths/topics           -> path_id
objective                   GET  .../practice/drafting/objectives    -> objective_id
authored item (published)   POST .../practice/items                  -> 201, inert
  bank admission            learning/practice.py::_bank admits a published item
start                       POST .../practice/start                  -> awaiting_answer
  question card             no answer key, no explanation, hints {available, revealed: []}
hint (level 1)              POST .../sessions/{path}/{sid}/hint      -> text, remaining 0
  hint is not an attempt    no evidence/mastery/schedule write; sets assistance_used
answer                      POST .../sessions/{path}/{sid}/answer    -> graded
  grade                     service.record_question_answer + grade_interaction
  feedback                  outcome=correct, hints_used=1, mastery.attempts=1,
                            review.next_review_at>0, explanation released *here*
retry                       POST .../answer again                    -> replayed=true,
                            attempts still 1 (no second attempt)
reload                      GET  .../sessions/{path}/{sid}           -> status=graded,
                            feedback replayed
other account               GET/POST the same session               -> 404
  learner overview          due[] contains no entry for that path
```

Evidence of the authorities being the existing ones: the attempt count rises only
through `grade_interaction`, the next-review instant appears only in `review` after
grading, and a hint changes no learning record (asserted by `attempts == 1` after
one hint and one answer).

**Not covered:** the approved-AI-draft origin (`learner_approved_ai_draft`) was
verified in Phase 4.16.6, not re-run here — this phase's lifecycle item is
`learner_authored`. Both reach the same `_bank` admission path, but the exact
approved-draft → practice-session hop was not re-executed (§11.3).

## 5. Question publication, hints, grading, attempts, mastery, review

| Requirement | Evidence |
|---|---|
| Publish only after explicit approval / authoring | item creation is an explicit learner action; nothing is published by generation |
| Answer key hidden before the permitted point | the presented session and the item listing contain neither the explanation nor a `correct` field; the key appears only in `feedback` |
| Progressive hints | one hint exists, `available: 1`, `revealed: []`; asking for level 1 twice re-reads it and discloses nothing new |
| Real grading | `outcome: correct` for the authored correct option |
| Attempt persisted once | `mastery.attempts: 1`; replay keeps it at 1 |
| Mastery updated via the authority | `mastery.value` non-null after grading only |
| Review scheduled via the review-queue authority | `review.next_review_at > 0` after grading |

## 6. Isolation and unauthorized access

Cross-account session `GET` and `answer` both return **404** (the learner's store has
no such path, so there is no account id to leak). The learner's `overview` never
references the admin's path. Reading isolation is re-verified in the same run
(detail, page text and position write all 404 for the other account).

## 7. Windows Calendar 500 — root cause and decision

**Not reproduced; no fix invented.**

| Step | Result |
|---|---|
| `tzdata` installed? | **yes**, `tzdata 2026.3`; `ZoneInfo("Europe/Berlin")` resolves (Python 3.12.0, win32) |
| Declared dependency? | yes — `pyproject.toml`, `requirements/core.txt`, `modules/manifests/core.json` all pin `tzdata>=2024.1` |
| Service layer, exact query | 200 for `UTC`, `Europe/Berlin`, `Europe/Vienna`; `Not/AZone` → 400 |
| Backend HTTP, authenticated | **200**, body `{"occurrences":[],"revision":0}` |
| Browser (real Next app, real session) | **200**; the Calendar page renders; `/api/calendar/layers` also 200 |
| Backend stopped, same request through Next | **500 `Internal Server Error`**, server log `ECONNREFUSED 127.0.0.1:<port>` |

So the Phase 4.16.6 observation was **an upstream disconnect surfaced by the Next
rewrite**, during a run that restarted backends several times: the proxy returns a
bare 500 with `ECONNREFUSED` when the API server is not listening, which is exactly
the recorded signature. The calendar module handles time zones correctly.

**Decision:** keep the finding closed as a *proxy error-reporting* observation, not
a calendar defect. Turning that 500 into a 502/503 is a behaviour change for every
proxied route, which is out of this phase's scope; it is listed in §11 as an open
item rather than silently changed. The regression guard in
`test_calendar_timezone_contract.py` replays the exact 4.16.6 request and fails if
it ever stops being a 200, so the finding can be reopened on evidence.

## 8. Revoked and inaccessible material semantics

Investigated, **not changed**. The distinctions are intentional and leak nothing:

| Case | Answer | Rationale |
|---|---|---|
| Revoked material, **owner** | 400 (`ReadingError` → `_http_error`) | a validation/state error on something the caller provably owned; no page text, no excerpt, no metadata |
| Another account's material | 404 on detail, page text, position, listing | ownership isolation; there is no path from 404 to the 400 branch, so existence is not revealed |
| Nonexistent material | 404 | same branch as "not yours" — indistinguishable by design |
| Page of an inaccessible material | 404 (page text never served) | material-level authorization runs before page resolution |

Because the 400 branch is reached only after the ownership check has passed, it
cannot be used to probe another account's library. Uniformly converting it to 404
would erase a real state distinction without adding a protection, so the existing
policy was kept and pinned by tests rather than rewritten.

## 9. Stale-source approval

`deeptutor/learning/tests/test_draft_stale_approval.py` — real `approve_draft`, real
`LearningStore`:

| Case | Result |
|---|---|
| Source deleted / not resolvable | refused, code `stale_source`, draft closed as `stale_source` |
| Page locator that cannot exist | refused, same code |
| Repeated approval attempt | refused again; still nothing published |
| Practice item published? | **no** — `practice_items == []`, `approved_item_id == ""` |
| Unrelated draft | unchanged (`needs_review`), no attempt or review record created |

This is the integration evidence Phase 4.16.6 lacked (it had unit-level refusals
only).

## 10. Dito and RTL coverage

**Manual evidence (packaged desktop Chromium), not an automated browser test**
— Playwright's own Chromium is still not installed and was not downloaded:

| Surface | `dir` | `lang` | Notes |
|---|---|---|---|
| Chat/workspace shell | `rtl` | `fa-IR` | Persian chrome; screenshot from Phase 4.16.6 |
| **Adaptive Practice** (`/learning/practice`) | `rtl` | `fa-IR` | `تمرین`, `مرور امروز`, `آمادهٔ مرور`, `آغاز مرور امروز`, `واردکردن پرسش‌ها`; screenshot `docs-for-user/e2e-evidence/phase-4.16.7-practice-fa-IR.png` |
| **Reading** (`/learning/reading`) | `rtl` | `fa-IR` | `خواندن`, `مجموعه‌ها`, `کتابخانهٔ منابع`, `مجموعهٔ تازه` |
| Question Draft review | — | — | **not verified** this phase |
| Dito selected-text hand-off | — | — | **not driven** this phase |

Visible untranslated English in `fa-IR` (recorded, not translated): `Home`,
`Learning`, `Resources`, `Partners`, `Shared by every workspace`, `New learning
activity`, `All learning`, `Your learning`, `Sort by`, `Search`, `New
conversation`, `Reviewed today`, `Scheduled for later`. No machine translation was
used and the six known Node catalog failures were left alone.

**Automated browser evidence:** none this phase. The one browser journey in the
live suite is declaration-time gated on `E2E_LIVE_BROWSER` and is reported as
skipped, never as passed.

## 11. Limitations and risks

1. **A defect in my own suite, fixed.** The UI journey used `test.skip()` *inside*
   the test body, but Playwright creates the `page` fixture (and launches the
   browser) before the body runs, so on a machine without Chromium it failed
   instead of skipping. The guard now gates the declaration
   (`const uiTest = SKIP || !E2E_LIVE_BROWSER ? test.skip : test`).
2. **One dev server per directory.** `next dev` refuses to start a second instance
   for `web/.next`, so the suite's `E2E_LIVE_WEB` target was unreachable while
   another dev server was running; the API journeys do not need it, and this is
   reported rather than worked around.
3. **Approved-draft → practice-session hop not re-executed** (§4). The drafting
   generator produced `0` valid drafts from a `pymupdf`-written PDF in this phase
   (`no_valid_drafts`) because its sentence extraction found nothing usable in that
   fixture; rather than tune a fixture until the generator agreed, the lifecycle
   item is `learner_authored` and the approved-draft origin is documented as
   Phase 4.16.6 evidence. This is a fixture limitation, not a product defect — but
   it means "AI draft → practised question" was not proven in one run.
4. **Draft review and Dito hand-off not verified in the browser** (§10).
5. **Calendar: keeps an open, non-defect finding** — a bare 500 on any proxied route
   when the backend is down; a 502/503 would be more honest, out of scope here.
6. Nothing was verified about live model quality: no provider, key, ASR, TTS, avatar
   or model download was involved anywhere in this phase.

## 12. Test commands and results

| Check | Command | Result |
|---|---|---|
| Calendar timezone contract | `.venv-e2e/Scripts/python.exe -m pytest -q tests/api/test_calendar_timezone_contract.py` | **13 passed** |
| Stale-source approval | `.venv-e2e/Scripts/python.exe -m pytest -q deeptutor/learning/tests/test_draft_stale_approval.py` | **4 passed** |
| Live E2E suite | `E2E_LIVE_API=http://127.0.0.1:8141 E2E_LIVE_WEB=http://127.0.0.1:3109 npx playwright test --project=live-e2e` | **7 passed, 1 skipped** |
| TypeScript | `cd web && npm run typecheck` (dev servers stopped) | **exit 0** |
| ESLint (changed files) | `npx eslint tests/e2e-live playwright.config.ts` | **exit 0**, no findings |

A first suite run reported **8 skipped**: that backend's data directory already had
the suite's accounts, and registration is bootstrap-only, so `beforeAll` skipped
everything — reported as skipped, never as passed. The counted run above used a
fresh isolated `DEEPTUTOR_HOME`.

## 13. Typecheck and lint

`npm run typecheck` → **exit 0**; `npx eslint tests/e2e-live playwright.config.ts`
→ **exit 0**, no findings. Both were run with every dev server stopped and the
generated `.next/dev/types` directory removed first (a running `next dev`
regenerates `.next/dev/types/routes.d.ts` mid-check and produces bogus parse
errors, as documented in Phase 4.16.6).

## 14. Not run, and why

| Suite | Reason |
|---|---|
| Full `pytest tests deeptutor/learning/tests` | not required by this phase's scope; the two focused suites cover every changed file |
| `vitest`, `npm run test:node`, production build | no frontend product code changed this phase |
| Automated browser E2E | Playwright Chromium not installed and not downloaded (no approval) |

## 15. No live provider, key or external call

Confirmed: no AI/ASR/TTS/avatar provider was configured or contacted, no credential
was read, no model or browser binary was downloaded, the egress allowlist and
provider approvals are untouched, and the only generator reachable in the test runs
is the test-only deterministic one that production refuses to boot with.
