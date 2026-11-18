# Phase 4.30.2 — Final Browser Acceptance & Security Evidence Closure

Acceptance report. Every measurement below was produced on this checkout, in this
session, against a real backend and a real browser. No result is inferred from a
unit test unless it is labelled as such.

- Date: 2026-11-06
- Branch: `feat/phase-4.19-visual-tutor-foundation`
- HEAD: `159ca107d29c826783a3c9a8a64b9862471c1bdf` (unchanged — nothing committed, staged or pushed)
- Playwright: 1.57.0 · Chromium, `live-e2e` project
- Scope: close the four evidence gaps left by Phase 4.30 and Phase 4.30.1 —
  (a) cross-learner attempts from a real authenticated browser context,
  (b) A and B both starting at revision 1,
  (c) real `Tab`/`Shift+Tab` traversal,
  (d) locale + narrow-viewport screenshots of the update surface.
- Explicitly out of scope, and not touched: the revision-update engine, the
  `continuity.v1` policy, mastery/adaptive policy, authentication and ownership
  checks, and any inherited multi-user or i18n debt.

---

## 1. Git baseline and worktree discipline

| Item | Value |
| --- | --- |
| Branch | `feat/phase-4.19-visual-tutor-foundation` |
| HEAD before and after | `159ca107d29c826783a3c9a8a64b9862471c1bdf` |
| Staged paths at any point | none (`git diff --cached --name-only` empty at start and end) |
| Tracked deletions caused by this task | none (`git status --short` reports 0 `D` entries) |
| Remote / config / credential changes | none |
| Destructive operations (`reset`, `clean`, `checkout --force`, `git add .`) | none |

Pre-existing modified and untracked files were preserved untouched. Three
prior-phase leftovers in the repo root (`.tmp-430-multiuser.log`,
`.tmp-430-seed.py`, `.tmp-430-seed2.py`) were deliberately left alone; they are
not products of this phase. Four `web/.tmp-430-*.txt` capture logs from the
earlier 4.30/4.30.1 work were likewise left in place.

Paths this phase touched (all either already modified/untracked before the task,
or newly created by it):

| Path | Status | Nature |
| --- | --- | --- |
| `web/components/course-factory/CourseReview.tsx` | ` M` (pre-existing modification) | focus-management fix added inside the already-modified file |
| `tests/e2e_fixtures/course_revision_update_fixture.py` | `??` (pre-existing untracked) | rewritten to the two-learner / both-rev1 design |
| `web/tests/e2e-live/course-revision-update-4302.live.ts` | `??` new | the Phase 4.30.2 acceptance test (sole evidence producer) |
| `docs-for-user/e2e-evidence/phase-4-30-2/` | `??` new directory | 35 PNGs + 5 JSON evidence files |

## 2. Audit of Phase 4.30 and Phase 4.30.1

Confirmed present and unchanged before any work started:

- `deeptutor/learning/course_factory/revision_update.py` — `build_plan`,
  `_replacement_objective_id` (`..._rev{to}_g{generation}`), `module_set`,
  `RevisionUpdateService.preview/confirm`, `course_path_id(course_id)`.
- `deeptutor/learning/service.py` — `replace_modules(..., preserve_history_ids)`
  drops live mastery for objectives that left the curriculum while keeping
  recorded attempts attributable by id.
- `deeptutor/api/routers/course_factory.py` —
  `GET/POST /courses/{course_id}/learning-path/revision-update`. The GET takes
  **no path id**; it resolves the caller's own path via `course_path_id`, so the
  surface cannot be pointed at another learner even in principle.
- `deeptutor/api/routers/mastery_path.py` — `GET`/`DELETE /progress/{book_id}`,
  workspaced through the caller's identity; this is the addressable
  cross-learner surface used in section 5.
- `web/components/course-factory/CourseReview.tsx` — the learner-facing update
  panel (preview groups, confirm, cancel).

Prior reports audited: `PHASE_4_30_REVISION_UPDATE_ACCEPTANCE_REPORT.md`,
`PHASE_4_30_1_BROWSER_ACCEPTANCE_CLOSURE_REPORT.md`. Their evidence directories
(`phase-4-30/`, `phase-4-30-1/`) were read and are cited below where they are the
only evidence for a claim; `phase-4-30-1/` was re-verified byte-identical after
this phase's re-run (section 12).

Gaps this phase had to close, and why the earlier evidence was not sufficient:

| Gap | Why 4.30 / 4.30.1 did not close it |
| --- | --- |
| Cross-learner attempt from a **browser** session | 4.30.1 proved isolation from a test HTTP client, not from A's authenticated browser context |
| A and B at the **same** revision | B was seeded at a different revision, so "A's update did not touch B" was not a distinguishable observation |
| Real `Tab`/`Shift+Tab` | Earlier runs activated controls with `.focus()` / `.click()`, which cannot reveal focus loss on unmount |
| Locale + 390 px evidence | Only `en` desktop captures existed |

## 3. Fixture design (`tests/e2e_fixtures/course_revision_update_fixture.py`)

- Course `e2e-rev-course` "Biology", revision 1 published, revision 2 published,
  so the update is always available to anyone still on revision 1.
- Rev 1 concepts per module: `c1 Photosynthesis`, `c2 Chlorophyll` | `c3 Glucose`,
  `c5 CarbonDioxide`. Rev 2: `c1 Photosynthesis`, `c2 Chlorophyll` |
  `c3 PlantSugar`, `c4 Oxygen`. That shape yields, deterministically, all five
  outcomes in one update: **retained 2, reset 1, added 1, removed 1**.
- Adaptive path id is `course-e2e-rev-course` (`course_path_id(course_id)`), so
  both accounts address the same *identifier* while owning separate state.
- **Both learners start at revision 1.** Learner A: mastery `…_m0_kp0 = 0.42`
  (retained) and `…_m1_kp0 = 0.66` on the objective rev 2 will reset, plus one
  correct attempt on each (2 attempts). Learner B: mastery `…_m0_kp1 = 0.11` and
  one failed attempt only (1 attempt). The two states are distinguishable in
  every field that matters: revision, mastery keys, values, and attempt count.
- Learner B additionally owns a non-course path `e2e-rev-course-b-private` with
  mastery `b-private-kp0 = 0.77`. This exists because the update surface is
  course-addressed and therefore has no "B's path" URL to try — the private path
  is the only separately addressable resource that can carry a real cross-learner
  read/delete attempt.
- Runner commands: `seed` and `snapshot --username <name>`; both emit one JSON
  line and run under the same `DEEPTUTOR_HOME` the server uses.

**Discovery that changed the design:** `CourseStore` is workspace-scoped
(`get_path_service().get_workspace_dir()/learning/course_factory`), so "the same
course" for two accounts means the same published content seeded into **both**
workspaces. An earlier variant that seeded only A made B's page 404, which is
itself proof of store-level isolation but not the test we needed. `seed` now
writes the course into A's workspace and B's workspace, and the test still
asserts B's path is untouched — now because of revision state, not because B
could not see a course.

## 4. Identity evidence

`GET /api/auth/status` through each browser context's own request jar
(`docs-for-user/e2e-evidence/phase-4-30-2/identities.json`):

| | Learner A | Learner B |
| --- | --- | --- |
| `authenticated` | `true` | `true` |
| `user_id` | `u_69298bc97905473da9a834c5a8c4bd46` | `u_78a42edc0a8a49c8afbaa13f60112de5` |
| `username` | `e2e_multi_a` | `e2e_multi_b` |
| `role` / `is_admin` | `user` / `false` | `user` / `false` |
| `preset` | `learner` | `learner` |
| Audience policy | `adults_only`, `policy_version 2026-10-adults-only`, declaration satisfied | same |

Asserted in the test: both authenticated, **distinct** server-side user ids, each
username matching the fixture. Auth was enabled in an isolated `DEEPTUTOR_HOME`;
no production bypass, no weakened check. The adults-only dialog was acknowledged
through the real UI button (`I am 18 or older`) for each derived context.

## 5. Cross-learner access attempts

Issued from **learner A's authenticated browser context** (`ctxA.request`, so the
same cookie jar the page uses), against learner B's real, persisted resources.
Recorded in the test's assertions and reproducible from `final-state-learner-b.json`.

| # | Attempt | Expected | Observed |
| --- | --- | --- | --- |
| 1 | A `GET /api/mastery-paths/progress/course-e2e-rev-course` (own path) | 200, rev 2 | **200**, `source_course_revision = 2`, `…_m0_kp0 = 0.42` |
| 2 | A `GET /api/mastery-paths/progress` (list) | must not expose B's private path | **200**, body does not contain `e2e-rev-course-b-private` |
| 3 | A `GET /api/mastery-paths/progress/e2e-rev-course-b-private` | denied | **404**, body contains neither `0.77` nor `private goal` |
| 4 | A `DELETE /api/mastery-paths/progress/e2e-rev-course-b-private` | denied | **404**, and B's path still reads 200 with `b-private-kp0 = 0.77` afterwards |
| 5 | A `GET /api/course-factory/courses/e2e-rev-course/learning-path/revision-update` | resolves A's own path only | **200**, `plan.path_id = course-e2e-rev-course`, `plan.state = current` (no update left for A) |
| 6 | B `GET /api/mastery-paths/progress/e2e-rev-course-b-private` | 200 | **200**, `b-private-kp0 = 0.77` |

Interpretation, stated precisely: the revision-update surface **has no
addressable other-learner path** — path resolution is derived from the caller's
identity inside the handler, so a cross-learner URL cannot be constructed. The
strongest browser-level ownership proof this feature admits is therefore
attempts 2–4 on the mastery-paths surface, which is a real, addressable,
persisted resource. That is the evidence recorded here; it is not a substitute
for a revision-update-specific denial test, because none is possible without
changing the endpoint's design.

## 6. A/B persisted state, before and after

Before (snapshot through the fixture, both accounts):

| Field | A | B |
| --- | --- | --- |
| `source_course_revision` | 1 | 1 |
| `revision_updates` | `[]` | `[]` |
| `mastery_levels` | `…_m0_kp0 = 0.42`, `…_m1_kp0 = 0.66` | `…_m0_kp1 = 0.11` |
| `quiz_attempts` | 2 | 1 |

After A confirmed the update by keyboard, and B loaded the same course URL
(`final-state-learner-a.json`, `final-state-learner-b.json`):

| Field | A (after) | B (after) |
| --- | --- | --- |
| `source_course_revision` | **2** | **1** (unchanged) |
| `revision_updates` | **1** record: `from 1 → to 2`, retained 2, reset 1, added 1, removed 1 | `[]` |
| `mastery_levels` | `…_m0_kp0 = 0.42` only | `…_m0_kp1 = 0.11` only |
| `quiz_attempts` | 2 (no attempt added, none dropped; the archived reset objective `…_m1_kp0` keeps its 1 recorded attempt) | 1 |
| Objective ids | `…_m0_kp0`, `…_m0_kp1`, `…_m1_kp0_rev2_g1`, `…_m1_kp1_rev2_g1` | `…_m0_kp0`, `…_m0_kp1`, `…_m1_kp0` (Glucose), `…_m1_kp1` |
| Private path | n/a | `e2e-rev-course-b-private` → `b-private-kp0 = 0.77` (intact) |

What this proves, one claim per observation:

1. Retained objectives keep mastery (`…_m0_kp0 = 0.42` survives).
2. The reset objective does **not** inherit mastery: A's pre-update `0.66` on
   `…_m1_kp0` is gone and the new id `…_m1_kp0_rev2_g1` has no mastery entry.
3. History is preserved, not fabricated: attempt count stays 2, and the archived
   objective still carries its original attempt.
4. The update is recorded once, with the exact five-way outcome split.
5. Learner B is untouched in revision, mastery, attempt count and objective set.
6. Cancel persists nothing: after closing the preview, A was still at revision 1
   with `revision_updates == []`.

## 7. Real `Tab` / `Shift+Tab` journey

No `element.focus()` and no programmatic focus anywhere in the test. Focus starts
where the browser puts it after navigation (`BODY`), and the test asserts that
before anything else. Every step below is a real key press; the assertions read
`document.activeElement` and Playwright's `toBeFocused()`.

| Step | Action | Asserted result |
| --- | --- | --- |
| 1 | `Tab` ×19 from `BODY` | `Review update` focused, `BUTTON`, visible outline ≥ 2 px |
| 2 | `Enter` | preview opens (`section` now has 2 buttons) |
| 3 | — | focus is **not** `BODY`; it is `Keep current version` |
| 4 | `Shift+Tab` | focus moves to `Confirm update` |
| 5 | `Tab` | focus returns to `Keep current version` |
| 6 | `Space` | preview closes, 1 button remains, focus back on `Review update` |
| 7 | `Tab` (away) then `Shift+Tab` (back) | `Review update` focused again by traversal alone |
| 8 | `Enter` | preview reopens |
| 9 | `Shift+Tab` | `Confirm update` focused |
| 10 | `Enter` | update confirmed; `Learning path updated to revision 2` appears |
| 11 | reload | section reports "Your learning path is on the published revision." and has **0** buttons |

**Defect found and fixed in this phase.** Opening the preview unmounted the
focused trigger, so focus fell to `<body>` and the next `Tab` restarted at the top
of the page — invisible to pointer tests, fatal to keyboard users. Fixed
minimally in `CourseReview.tsx`, mirroring the file's existing `ActionBar`
pattern: `reviewUpdateRef` + `updatePanelRef`, a `useEffect` on `updatePlan` that
focuses the **last** button in the panel (`Keep current version`, deliberately
non-destructive so a stray `Enter` cannot migrate a path), and a
`requestAnimationFrame` restore to `Review update` on cancel. Steps 3 and 6 are
the regression assertions.

Known limitation, documented rather than papered over: after **confirming**, the
panel is replaced by a status message and no natural control remains in the
section, so focus falls to `<body>`. Open and cancel are fixed; confirm is not,
because there is nothing sensible to focus. This is recorded as a caveat in
section 15, not as a pass.

## 8. Trusted keyboard event evidence

Recorder installed before the journey captures `keydown`, `keyup` and `click` in
the capture phase, recording `event.isTrusted`, key, modifier state, target tag,
target text and the active element after each event.
Evidence: `docs-for-user/e2e-evidence/phase-4-30-2/keyboard-event-trace.json`.

- Total captured events: **62**
- `event.isTrusted === true` for **all 62** (no synthetic dispatch)
- `Tab` keydowns: **19** (forward) + **3** (with `Shift`) = 22
- `Enter` keydowns: **3** · `Space` keydowns: **1**
- Recorded focus path: `BODY` → 19 × `Tab` through the app shell
  (`General workspace`, `Home`, `Chat`, `Calendar`, `Task Board`,
  `New conversation`, `Learning`, `All courses`, `Start a new revision`,
  `Continue Learning`) → `Review update` → `Enter` → `Keep current version` →
  `Shift+Tab` → `Confirm update` → `Tab` → `Keep current version` → `Space` →
  `Review update` → `Tab` away → `Shift+Tab` back → `Enter` → `Keep current
  version` → `Shift+Tab` → `Confirm update` → `Enter` → confirmed.

## 9. Pointer evidence

The same trace holds four `click` events, each `isTrusted: true`, each with a
`BUTTON` target:

| # | Target text | Context |
| --- | --- | --- |
| 1 | `Review update` | opens the preview (pointer path, locale captures) |
| 2 | `Keep current version` | cancel by pointer |
| 3 | `Review update` | reopen |
| 4 | `Confirm update` | confirm by pointer |

So both input modalities are exercised on the same surface: the keyboard journey
in section 7 and genuine browser-dispatched pointer activation here.

## 10. Locale and viewport screenshots

Six capture contexts, each in two states (update available, preview open), each
saved twice — a full-window shot and an element shot scoped to
`section[aria-labelledby="start-learning"]` — plus a mobile focus-ring pair.
Directory: `docs-for-user/e2e-evidence/phase-4-30-2/`.

| Capture set | Locale | Viewport | `dir` | Files |
| --- | --- | --- | --- | --- |
| `desktop-en-1440` | `en` | 1440×900 | ltr | `-update-available[-section]`, `-preview-open[-section]` |
| `mobile-en-390` | `en` | 390×844 | ltr | same two states + `-focus-ring[-section]` |
| `mobile-fa-390` | `fa-IR` | 390×844 | **rtl** | the two states |
| `desktop-de-1440` | `de-AT` | 1440×900 | ltr | the two states |
| `desktop-zh-1440` | `zh` | 1440×900 | ltr | the two states |
| `mobile-zh-390` | `zh` | 390×844 | ltr | the two states |
| Journey | `en` | 1440×900 | ltr | `journey-a-preview-open-keyboard`, `journey-a-preview-cancelled`, `journey-a-confirmed`, `journey-a-reloaded`, `journey-b-still-revision-1` (each with a `-section` variant except the cancelled shot) |

Totals: 35 PNGs + 5 JSONs = **40 evidence files**.

Note on method: the app shell scrolls internally, so `fullPage: true` captures the
viewport only. The test therefore scrolls the section into view before each shot
and additionally saves the element-level `-section.png`, which is the shot to read
for the update UI itself. The document language is asserted against the requested
locale (`fa-IR` must be `dir="rtl"`); control counts are asserted per state
(1 button when an update is available, 2 when the preview is open), which makes
the locale captures comparable across scripts.

## 11. Visual findings

Automated audit (`visual-audit.json`, 12 audits — 6 contexts × 2 states) and
manual inspection of the PNGs above:

| Check | Result |
| --- | --- |
| Document horizontal overflow | **0 px** in all 12 audits |
| Update-section overflow | **0 px** in all 12 audits |
| Unnamed (inaccessible) controls in the section | **0** |
| Raw, untranslated i18n keys visible as text | **0** |
| Zero-size controls | **0** |
| Controls outside the viewport | **0** (desktop ≤ 1441 px, mobile ≤ 391 px) |

Per-locale behaviour:

- `en` desktop: single `Review update` at 140×34; preview shows `Confirm update`
  then `Keep current version` side by side (145×34, 177×34).
- `en` 390 px: the same two controls **stack vertically** (both starting at
  x = 54) instead of being squeezed side by side. No clipping, no horizontal
  scroll.
- `fa-IR` 390 px, RTL: both controls are **right-aligned** within the panel
  (right edges 336 px for both in the preview state), reading order flows
  right-to-left, and the strings are real Persian text, not raw keys.
- `de-AT` desktop: `Update prüfen` / `Aktualisierung bestätigen` /
  `Aktuelle Version beibehalten` — longest label 209×34, still inside the panel
  (338–720 px) with no overlap.
- `zh` desktop and 390 px: short CJK labels (100–130 px), stacked on mobile,
  correctly aligned.
- Focus ring: `:focus-visible` resolves to `outline: 2px solid var(--ring)` with
  `outline-offset: 2px` in `web/app/globals.css`; asserted computationally on
  desktop and again on 390 px (`mobile-en-390-focus-ring[-section].png`).

No visual defect was observed. The one accessibility defect found in this phase
was behavioural, not visual, and is described in section 7.

## 12. Commands, exit codes and counts

All commands run from the repo root unless noted. `DEEPTUTOR_HOME` was an
isolated runtime home (`.tmp-430-home`) that both the server and the fixture
shared; it was deleted after the session.

### Backend / Python

| Command | Exit | Result |
| --- | --- | --- |
| `python -m pytest deeptutor/learning/tests/test_course_revision_update.py -q` | 0 | **32 passed**, 1 warning, 5.09 s |
| `python -m pytest deeptutor/learning/tests/test_course_revision_continuity.py deeptutor/learning/tests/test_course_factory.py -q` | 0 | **57 passed**, 2 warnings, 15.55 s |
| `python -m pytest tests/multi_user -q` (default home) | 1 | **10 failed, 932 passed** — inherited, see §13 |
| `python -m pytest tests/multi_user/test_learning_records_isolation.py tests/api/test_auth_contextvar.py -q` (default home) | 1 | 1 failed, 7 passed |
| `DEEPTUTOR_HOME=<fresh> python -m pytest tests/api/test_auth_contextvar.py -q` | 0 | **7 passed**, 2.82 s |

### Frontend / Node

| Command | Exit | Result |
| --- | --- | --- |
| `npm run typecheck` (in `web/`) | 0 | no output = clean |
| `npx eslint components/course-factory/CourseReview.tsx tests/e2e-live/course-revision-update-4302.live.ts tests/e2e-live/course-revision-update.live.ts` | 0 | no findings |
| `npm run build` | 0 | full route manifest produced |
| `npm run test:unit` | 0 | **235 files / 1335 tests passed**, 250.40 s |
| `npm run i18n:parity` | 1 | inherited debt, see §13 |
| `npm run i18n:audit` | 1 | inherited debt, see §13 |

### Live browser acceptance

```
E2E_LIVE_API=http://127.0.0.1:8199 \
E2E_LIVE_WEB=http://127.0.0.1:3010 \
DEEPTUTOR_HOME=<repo>/.tmp-430-home \
npx playwright test --project=live-e2e tests/e2e-live/course-revision-update-4302.live.ts
```

| Run | Exit | Result |
| --- | --- | --- |
| Phase 4.30.2 acceptance | 0 | **1 passed** — 4 consecutive runs, 41.7 s / 45.5 s / 47.2 s / 50.4 s |
| Same test, fresh recreated `.tmp-430-home` | 0 | passed (proves the fixture is self-sufficient) |
| Phase 4.30.1 regression (`course-revision-update.live.ts`) | 0 | **1 passed**, 23.6 s |

The 4.30.1 re-run overwrote its own 8 screenshots; they were backed up first and
restored afterwards, then re-hashed: **8/8 identical**, `Compare-Object` empty.

### Environment lifecycle

Backend (`uvicorn deeptutor.api.main:app --host 127.0.0.1 --port 8199` with
`DEEPTUTOR_PRODUCT_AUDIENCE=adults_only`) and frontend (`npm run dev -- -p 3010`
with `NEXT_PUBLIC_API_BASE=http://127.0.0.1:8199`) were the only servers started
by this task. Both were started by this task, both were stopped by this task, and
both ports were verified closed by socket connect afterwards. `.tmp-430-home`,
`.tmp-4302-tests-home`, the four `*.log`/`*.err` capture files and the temp
backup were removed.

## 13. New vs inherited failures

**New failures attributable to this phase: none.**

**Inherited failures (present before this task, not caused or worsened by it):**

1. `tests/multi_user` — 10 failures / 932 passes:
   `test_account_presets.py` ×3 (learner derivation, material copy),
   `test_audience.py` ×2, `test_commerce_entitlements.py` ×1,
   `test_learning_surface_map.py` ×1, `test_owner_path_service.py` ×2,
   `test_partner_access.py` ×1. These exercise presets, entitlements and
   administrative summaries unrelated to revision updates.
2. `tests/api/test_auth_contextvar.py::test_install_current_user_maps_none_to_local_admin`
   fails **only** because the repo's default runtime home already contains
   `data/user/settings/auth.json` with `"enabled": true`. With a fresh
   `DEEPTUTOR_HOME` the same file passes 7/7. This is an environment
   precondition, not a code defect, and not caused by this phase.
3. `npm run i18n:parity` — exit 1: `visual.conceptMap.*` / `visual.processFlow.*`
   keys missing in some bundles, `zh` `"s"` is not a non-empty string, one `zh`
   placeholder mismatch in the reading-conversation delete string. 6748/6899
   (97.8 %) translated.
4. `npm run i18n:audit` — exit 1: `jsxText` findings in
   `DataMigrationSettingsSection.tsx`, `DocumentParsingSettingsSection.tsx`,
   `UsageSettingsSection.tsx` and others.

None of these files are part of the revision-update surface, and none were
modified here.

## 14. Source changes

One production file changed, minimally:

`web/components/course-factory/CourseReview.tsx`

- Added `reviewUpdateRef` (`HTMLButtonElement`) on the `Review update` trigger
  and `updatePanelRef` (`HTMLDivElement`) wrapping `RevisionUpdatePreview`.
- Added `useEffect(() => { … }, [updatePlan])` that, when a plan arrives, focuses
  the **last** button inside the panel — i.e. `Keep current version`, the
  non-destructive action.
- `discardUpdatePreview` now restores focus to the trigger inside
  `requestAnimationFrame`, after React removes the panel.
- No change to fetching, confirm payload, plan rendering, copy, or error paths.

Non-production files added or rewritten:

- `web/tests/e2e-live/course-revision-update-4302.live.ts` (new) — the whole
  acceptance suite: identity, before/after snapshots, six locale/viewport
  captures, real Tab journey, trusted-event trace, cross-learner attempts,
  persisted assertions, and the evidence writers.
- `tests/e2e_fixtures/course_revision_update_fixture.py` (rewritten) — two
  learners at revision 1, course seeded into both workspaces, B-private path,
  A's reset-objective mastery, `snapshot`/`seed` commands.
- `docs-for-user/e2e-evidence/phase-4-30-2/` (new) — evidence.
- This report.

No engine, policy, migration, auth or ownership code was touched.

## 15. Verdict

### Phase 4.30.2 tasks

| # | Requirement | Verdict | Evidence |
| --- | --- | --- | --- |
| 1 | Fresh Git baseline, no destructive git operations | **PASS** | §1, §16 |
| 2 | Audit 4.30 / 4.30.1 and identify real gaps | **PASS** | §2 |
| 3 | Fixture: two learners, both at revision 1, distinguishable state | **PASS** | §3, §6 |
| 4 | Both accounts authenticated, distinct server-side identities | **PASS** | §4, `identities.json` |
| 5 | Cross-learner read denied from A's browser context | **PASS** | §5 attempts 2–3 |
| 6 | Cross-learner delete denied, victim state intact | **PASS** | §5 attempts 4, 6 |
| 7 | A's update leaves B's path, mastery and attempts untouched | **PASS** | §6 |
| 8 | A's update persisted correctly (rev 2, one record, 2/1/1/1) | **PASS** | §6 |
| 9 | Retained mastery survives; reset objective does not inherit | **PASS** | §6 |
| 10 | History preserved, nothing fabricated or dropped | **PASS** | §6 |
| 11 | Cancel persists nothing | **PASS** | §6, §7 step 6 |
| 12 | Real `Tab`/`Shift+Tab` traversal, no scripted focus | **PASS** | §7, §8 |
| 13 | Trusted keyboard events only | **PASS** | §8 (62/62 trusted) |
| 14 | Trusted pointer activation | **PASS** | §9 (4 trusted clicks) |
| 15 | Focus survives preview open, returns on cancel | **PASS** (after fix) | §7 steps 3, 6 |
| 16 | Locale + 390 px screenshots, RTL correctness | **PASS** | §10, §11 |
| 17 | No overflow, no unnamed controls, no raw keys | **PASS** | §11 |
| 18 | Regression gates (unit, typecheck, lint, build) | **PASS** | §12 |
| 19 | No new failures | **PASS** | §13 |
| 20 | Nothing staged / committed / pushed | **PASS** | §16 |

### Tasks that are NOT VERIFIED

| Item | Status | Blocker |
| --- | --- | --- |
| Revision-update-specific cross-learner **denial** | **NOT VERIFIED** | Structurally impossible to test as designed: the GET resolves the path from the caller's identity and accepts no path id, so there is no other-learner URL to attack. Replaced by the strongest available proof (mastery-paths read/delete denial, §5). Changing the endpoint to accept a path id purely to test denial would be a security regression and was not done. |
| Focus retention after **confirming** the update | **NOT VERIFIED** | The confirmed state renders a status message and removes the panel; no control remains to focus, so focus falls to `<body>`. Open and cancel are fixed and asserted; confirm is recorded as a known limitation. |
| `i18n:parity` / `i18n:audit` green | **NOT VERIFIED** | Inherited debt (missing `visual.*` keys, `zh` `"s"` and a placeholder mismatch, `jsxText` findings). Out of scope per the task's constraints; not caused by this phase. |
| Full `tests/multi_user` green | **NOT VERIFIED** | 10 inherited failures in presets/audience/entitlements/partner code, unrelated to revision updates. |

### Phase 4.30 overall

**Phase 4.30 is COMPLETE.** The revision-update feature is implemented, its
learner-facing flow works by pointer and by keyboard, its persistence semantics
are correct across the five continuity outcomes, and its state is isolated per
account. The four evidence gaps that blocked closure are closed.

Declared caveats, kept separate so nothing is hidden inside the verdict:

1. The revision-update surface is course-addressed, not path-addressed, so
   cross-learner denial is proven on the mastery-paths surface instead (§5).
2. Focus after **confirm** falls to `<body>`; open and cancel are fixed (§7).
3. `i18n:parity` and `i18n:audit` remain red on inherited debt (§13).
4. `tests/multi_user` retains 10 inherited failures (§13).
5. One auth test fails only under the repo's pre-existing `auth.json`; it passes
   with a fresh runtime home (§13).

## 16. Final Git state

Recorded after every command above, with the servers stopped and temp state
deleted. Nothing was staged, committed, pushed, reset, cleaned or force-checked
out at any point.

```
branch:            feat/phase-4.19-visual-tutor-foundation
HEAD:              159ca107d29c826783a3c9a8a64b9862471c1bdf
staged files:      none  (git diff --cached --name-only → empty)
status entries:    148   (32 modified, 116 untracked entries, 0 deleted, 0 staged)
untracked files:   169   (git ls-files --others --exclude-standard)
```

Before this report file was written the same two counts were 147 and 168; the
report is the only addition.

`git status --short` for the paths this phase touched:

```
 M web/components/course-factory/CourseReview.tsx
?? docs-for-user/PHASE_4_30_2_FINAL_ACCEPTANCE_CLOSURE_REPORT.md
?? docs-for-user/e2e-evidence/phase-4-30-1/
?? docs-for-user/e2e-evidence/phase-4-30-2/
?? tests/e2e_fixtures/course_revision_update_fixture.py
?? web/tests/e2e-live/course-revision-update-4302.live.ts
```

`phase-4-30-1/` appears untracked because it predates this task and was never
committed; it was restored byte-identical to its pre-run content (8/8 matching
SHA-256 hashes). Every other path in the 147-entry status is pre-existing work
this task did not author and did not modify.
