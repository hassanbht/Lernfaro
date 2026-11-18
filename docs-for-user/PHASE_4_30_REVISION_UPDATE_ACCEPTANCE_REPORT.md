# Phase 4.30 — Learner-Controlled Revision Updates for Course-Linked Adaptive Paths

Acceptance report. All measurements below were produced on this checkout; commands, exit
codes and counts are copied from the actual runs.

- Date: 2026-11-06
- Branch: `feat/phase-4.19-visual-tutor-foundation`
- Reference HEAD: `159ca107d29c826783a3c9a8a64b9862471c1bdf` (unchanged — nothing committed, staged or pushed)
- Scope: implement Phase 4.30 only, reusing the existing continuity, identity, mastery and SRS machinery.

---

## 1. Requirement recap

1. A learner whose course is linked to a path must be able to **review** what a newer published
   revision would change, and **explicitly confirm** before anything in their path changes.
2. Publishing a revision, or merely opening the page, must never silently update a path.
3. The preview must have **zero** learning-state side effects.
4. Confirmation must be **atomic**, must reject a **stale** preview, and must be concurrency-safe.
5. Never fabricate assessments or PracticeItems; never delete historical assessment records; never
   transfer mastery unless the continuity policy allows it; ambiguous mappings fail closed; drafts
   can never be update targets.
6. Preserve exactly one `LearningProgress`, one `LearningStore`, one `grade_interaction()` write path,
   one mastery policy, one adaptive policy, and the existing SRS/assessment history.
7. i18n keys in `en`, `de-AT`, `fa-IR`, `zh`; inherited locale debt must not be hidden.
8. Report exact commands, exit codes and test counts, and separate introduced from inherited failures.

---

## 2. Design summary

### 2.1 Continuity is reused, not re-invented

`deeptutor/learning/course_factory/continuity.py` is **unchanged**. `map_revisions()` (policy
`continuity.v1`) is called through a *concept-as-objective view* of each revision: every course
concept is projected to an objective keyed by
`concept_key(module_id, concept_id) = "m1::c1"`. No new stable-ID scheme was introduced; the
existing stable `course_module_id` / `course_concept_id` identity that Phase 4.29 already writes onto
knowledge points is the only identity used.

Because of that, the outcome of a preview is exactly what the continuity policy already decides:

| Outcome | Meaning |
| --- | --- |
| `retained` | Same course identity **and** unchanged content — the learner keeps their KP id, mastery, SRS state and history. |
| `reset` | Same course identity, changed content — the objective starts over; history of the old KP id is preserved but live mastery/SRS state is not transferred. |
| `added` | New concept in the target revision. |
| `removed` | Concept no longer present in the target revision. |
| `unresolved` | The mapping is ambiguous or an objective carries no course identity — **fail closed**: the whole update is blocked, nothing is written. |

### 2.2 Identity application reuses the existing module-set replacement

Confirmation calls `LearningService._replace_module_set(..., identity_mode="explicit")` — the same
path Guided Learning already uses. Retained objectives keep their old KP id; reset and added
objectives get deterministic ids `f"{module_id}_kp{index}_rev{to}_g{generation}"`. The
`identity_map["preserved"]` set is asserted to equal the retained set, otherwise the whole
transaction rolls back.

`replace_modules()` gained one optional parameter, `preserve_history_ids`, so that attempts,
evidence and error records survive for reset objectives too (previously only removed ids were
preserved). Live state (mastery levels, SRS/repetition state, deferred objectives) is still pruned
by the pre-existing cleaner — no new cleaning rules were added.

### 2.3 Preview is stateless; the token is derived from the plan

The preview token is `SHA-256` over the canonical plan JSON **including `base_revision`**. No preview
row is written. At confirm the plan is recomputed from current state and the token is compared;
any drift yields `stale_preview` (or `published_revision_changed`), and the learner must review
again. Confirmation itself runs in a single transaction with an `update_id` recorded in
`LearningProgress.revision_updates`.

### 2.4 States and blockers

Plan states: `current` (path already on the published revision), `update_available`,
`update_blocked`. `update_in_progress` is request-scoped (the single confirm transaction), never
persisted. Blockers are returned as stable codes — `path_not_linked_to_course`,
`no_published_revision`, `unknown_source_revision`, `source_revision_missing`,
`target_revision_missing`, `target_revision_not_published`, `target_revision_not_newer`,
`published_revision_changed`, `ambiguous_continuity`, `objective_without_course_identity`,
`duplicate_course_identity`, `active_interaction`, `pending_question`, `stale_preview`,
`identity_conflict`, `course_not_found`, `path_not_found`.

A pending question or an active interaction blocks the update; the learner can clear it through the
existing `POST /api/mastery-paths/progress/{book_id}/skip-question` — no new escape hatch was added.

### 2.5 Model change

One new dataclass `RevisionUpdateRecord` and one new field `LearningProgress.revision_updates`
(default empty, backward compatible). No second store, no parallel progress object.

---

## 3. Files changed (Phase 4.30 only)

| Path | Status | Change |
| --- | --- | --- |
| `deeptutor/learning/course_factory/revision_update.py` | new, 871 lines | Plan/apply engine: `build_plan`, `map_concept_continuity`, `concept_key`, `course_path_id`, `module_set`, `RevisionUpdateService.preview/confirm`, `RevisionUpdatePlan`, `PlannedObjective`, `RevisionUpdateError`. |
| `deeptutor/learning/tests/test_course_revision_update.py` | new, 1051 lines | 32 tests across planning, side-effect freedom, staleness, blocking, history preservation and concurrency. |
| `deeptutor/learning/models.py` | +119 | `RevisionUpdateRecord`, `LearningProgress.revision_updates`. |
| `deeptutor/learning/service.py` | +39/−8 | `replace_modules(..., preserve_history_ids=None)` and the `_replace_module_set` thread-through. |
| `deeptutor/api/routers/course_factory.py` | +212 | `GET`/`POST /courses/{course_id}/learning-path/revision-update`, `RevisionUpdateConfirmRequest`. |
| `web/lib/course-factory-api.ts` | +68 | `RevisionUpdatePlan` types, `previewRevisionUpdate`, `confirmRevisionUpdate`. |
| `web/components/course-factory/CourseReview.tsx` | +353 | Update status line, `Review update` action, preview panel, blocker/outcome i18n mapping. |
| `web/locales/{en,de-AT,fa-IR,zh}/app.json` | +37 keys each | All Phase 4.30 strings; CRLF preserved. |

`deeptutor/learning/course_factory/continuity.py` was **not** modified.

---

## 4. Task-by-task verdict

| # | Task | Verdict |
| --- | --- | --- |
| 1 | Revision identity/continuity mapping reusing `map_revisions` | PASS |
| 2 | Plan builder with retained/reset/added/removed/unresolved grouping | PASS |
| 3 | Zero-side-effect preview + derived state (`current`/`update_available`/`update_blocked`) | PASS |
| 4 | Stateless preview token, staleness rejection | PASS |
| 5 | Atomic confirm via existing `_replace_module_set(identity_mode="explicit")` | PASS |
| 6 | History preservation for retained **and** reset objectives | PASS |
| 7 | Backend API endpoints (`GET`/`POST`) with blocked-state codes | PASS |
| 8 | Frontend review/confirm/cancel flow in `CourseReview` | PASS |
| 9 | i18n keys in four locales | PASS (37 keys × 4, identical sets) |
| 10 | Backend unit + regression suites | PASS (see §5) |
| 11 | Frontend typecheck / lint / build / unit tests | PASS (see §6) |
| 12 | Live API verification against real stores | PASS (see §8) |
| 13 | Live browser journeys (current → review → cancel → confirm → reload) | PASS (see §9) |
| 14 | RTL (`fa-IR`) and narrow (390 px) layout of the new panel | PASS (see §9.4) |
| 15 | Multi-learner browser journey | NOT VERIFIED — auth is disabled in the isolated home, so both sessions would be the same local admin. Cross-learner ownership is covered at HTTP level instead (`test_a_learner_cannot_preview_another_learners_path` → 404). |
| 16 | Real pointer/keyboard input in the browser automation | NOT VERIFIED — the preview bridge delivered no DOM click/key for this page; journeys were driven with `element.click()`. See §11.1. |

---

## 5. Backend verification (commands, exit codes, counts)

```
python -m pytest deeptutor/learning/tests -q
  1287 passed, 2 warnings in 85.59s (0:01:25)                      exit 0

python -m pytest deeptutor/learning/tests/test_course_revision_update.py -q
  32 passed, 1 warning in 13.38s                                   exit 0

python -m pytest tests/api/test_mastery_path_reviews.py tests/api/test_mastery_path_turn_cancellation.py -q
  4 passed, 1 warning in 11.43s                                    exit 0

python -m pytest tests/multi_user -q
  10 failed, 932 passed, 5 warnings in 643.78s (0:10:43)           exit 1   [inherited — see §5.1]
```

The 32 Phase 4.30 tests cover, among others: preview leaves `mastery_paths` byte-identical; the
token changes when `base_revision` changes; a forged token yields `stale_preview`; a draft target
yields `target_revision_not_published`; an ambiguous mapping writes nothing; retained mastery
survives while reset mastery does not; attempts/evidence survive for both; two concurrent confirms
apply exactly once; a path already on the published revision reports `current` and refuses a second
apply.

### 5.1 `tests/multi_user` — 10 failures are inherited, not introduced

Failing tests:

```
test_account_presets.py::test_auth_status_derives_learner_from_an_active_policy[standard|custom]
test_account_presets.py::test_assigning_a_material_copies_the_admin_material_once
test_audience.py::test_a_single_user_install_is_gated_by_its_own_acceptance
test_audience.py::test_an_undeclared_audience_asks_nothing_of_a_single_user_install
test_commerce_entitlements.py::test_renewal_extends_the_expiry_and_clears_a_pending_cancellation
test_learning_surface_map.py::test_put_restrictions_flips_standard_preset_to_learner
test_owner_path_service.py::test_no_active_scope_falls_back_to_the_current_path_service
test_owner_path_service.py::test_copilot_partner_uses_owner_secret_not_workspace
test_partner_access.py::test_admin_partner_summary_is_identity_only
```

Every one fails with the same exception, raised by identity binding — not by anything Phase 4.30
touches:

```
deeptutor/multi_user/context.py:94  MissingIdentityError: No authenticated identity is bound to
this operation; refusing to act as an administrator.
deeptutor/multi_user/paths.py:217   MissingIdentityError: No authenticated identity is bound to
this operation.
```

Evidence that these are pre-existing:

- `deeptutor/multi_user/context.py` and `deeptutor/multi_user/paths.py` are **byte-identical to HEAD**
  (`git show HEAD:<path> | diff -q - <path>` → identical), and neither is in this task's diff.
- No file under `tests/multi_user/` or `deeptutor/multi_user/` references `revision_update` or
  `revision-update` (`grep -rl` returns nothing).
- The same 10 tests fail in isolation in 3.74 s with the same tracebacks, so this is not ordering or
  timing flakiness.
- `deeptutor/multi_user/guardian_feedback.py` and `tests/multi_user/test_adaptive.py` differ from
  HEAD, but those are pre-existing Phase 4.18/4.19 working-tree changes, not this task's, and they do
  not appear in any of the tracebacks.

Conclusion: **10 inherited failures, 0 introduced failures** in this suite.

---

## 6. Frontend verification

```
npm run typecheck                                        exit 0
npx eslint components/course-factory/CourseReview.tsx lib/course-factory-api.ts
                                                         exit 0
npm run build                                            exit 0
npx vitest run    235 files / 1335 tests passed, 310.53s  exit 0
```

An earlier `vitest` run in this task ended with `[vitest-pool]: Worker forks emitted error. / Worker
exited unexpectedly` and had to be killed, so no exit code was captured. The clean re-run above —
same worktree, nothing changed in between — completed normally with exit 0 and no pool error, so the
earlier worker crash was a harness flake, not a test failure.

---

## 7. i18n

- 37 new keys per locale, added to `en`, `de-AT`, `fa-IR`, `zh`; the key sets are **identical across
  all four** (verified by diffing each locale file against `git show HEAD:` — 37 added, 0 removed,
  0 missing, 0 extra).
- `npm run i18n:parity` → exit 1 and `npm run i18n:audit` → exit 1, **both inherited**. Checked
  programmatically: none of the 37 new keys appears in either failure list. The parity failures are
  the pre-existing `visual.*` debt (77 keys present in `en`/`de-AT`/`fa-IR` but absent in `zh`), plus
  placeholder/empty-string debt; the audit failures are `jsxText` noise in unrelated files and
  contain no `CourseReview.tsx` entries. Not hidden, not silenced, not fixed here (out of scope).
- Live check: switching the isolated home to `fa-IR` renders the new section fully translated
  (`یادگیری تطبیقی`, `بررسی به‌روزرسانی`, `تأیید به‌روزرسانی`, `نگه‌داشتن نسخهٔ کنونی`, …) with
  `dir="rtl"` and no raw keys.

---

## 8. Live API verification (real stores, no mocks)

Isolated `DEEPTUTOR_HOME=$(pwd)/.tmp-430-home`, seeded with a real `CourseStore` + `LearningStore`:
course "Photosynthesis" with revisions 1 and 2 published and revision 3 in draft, and a learner path
`course-course-e2e` pinned to revision 1 with mastery 0.85 on one objective and one quiz attempt.

Backend: `python -m deeptutor serve --host 127.0.0.1 --port 8123`.

| Check | Result |
| --- | --- |
| `GET /api/course-factory/courses/course-e2e/learning-path/revision-update` | 200, `state=update_available`, `from_revision=1`, `to_revision=2`, counts `{retained: 2, reset: 1, added: 1, removed: 0, unresolved: 0}`, reset reason `statement_changed` |
| `POST` with `target_revision=3` (draft) | 409 `target_revision_not_published` |
| `POST` with a forged `preview_token` | 409 `stale_preview` |
| `mastery_paths` after all previews | still `[('course-course-e2e', 1)]` — no side effects |

---

## 9. Live browser verification

Next dev server (`npm run dev -- --port 3782`, `NEXT_PUBLIC_API_BASE=http://127.0.0.1:8123`,
`DEEPTUTOR_AUTH_ENABLED=false`), page `/course-factory/course-e2e` on the seeded stores.

### 9.1 Current state

Section "Adaptive Learning" renders the status
“Course updated — your learning path keeps the earlier revision until you review the update.”, with
`Continue Learning` (link to the path) and an enabled `Review update` button.

### 9.2 Preview (read-only)

`Review update` → panel renders:

```
Update to revision 2
Revision 1 → 2
Progress is kept only for objectives whose content did not change. Anything else starts over, so
some mastery may not transfer.
Kept with your progress · 2      Photosynthesis, Glucose
Starts over · 1                  Chlorophyll and light (was: Chlorophyll)
New objectives · 1               Stomata
[Confirm update]  [Keep current version]
```

Counts and grouping match the API plan (2/1/1), and the rename is shown as `new name (was: old)`.

### 9.3 Cancel, confirm, persistence

- `Keep current version` → panel closes, `Review update` still available. Re-checked after cancel:
  `GET …/revision-update` still `update_available`, DB row still `revision 1` — cancel is inert.
- `Confirm update` → panel closes, status becomes
  “Your learning path is on the published revision.” with the transient notice
  “Learning path updated to revision 2.”; the `Review update` button disappears.
- Reload → status still "on the published revision", no `Review update` button (state is persisted,
  and the notice does not linger).
- Persisted SQLite state after confirm (`mastery_paths` row for `course-course-e2e`):
  - row `revision = 2`, `state.source_course_revision = 2`
  - `revision_updates[0]`: `update_id=revision-update-8b6ed946…`, `from_revision=1`, `to_revision=2`,
    `continuity_policy_version="continuity.v1"`, `retained=["course-e2e_m0_kp0","course-e2e_m1_kp0"]`,
    `reset=["course-e2e_m0_kp1_rev2_g1"]`, `added=["course-e2e_m1_kp1_rev2_g1"]`, `removed=[]`,
    `unresolved=[]`, `applied_at` set
  - knowledge points: `Photosynthesis (m1::c1)`, `Chlorophyll and light (m1::c2, new id …_rev2_g1)`,
    `Glucose (m2::c1)`, `Stomata (m2::c3, new id …_rev2_g1)`
  - `mastery_levels = {"course-e2e_m0_kp0": 0.85}` — mastery survived **only** for the retained
    objective, nothing was transferred to the reset objective
  - the pre-existing `quiz_attempts` entry (`q-e2e-1 → course-e2e_m0_kp0`, correct) and its
    `learning_evidence` row are still present
  - `practice_items = []` — no assessment or PracticeItem was fabricated

### 9.4 RTL and narrow layout

Second seeded path (`course-course-e2e2`, revision 1) at a 390 × 844 viewport with `fa-IR`: the
section and the open preview panel render fully translated, `dir="rtl"`, and
`document.documentElement.scrollWidth − clientWidth = 0` with no descendant wider than the viewport.

---

## 10. Invariant audit

| Invariant | Evidence |
| --- | --- |
| One `LearningProgress`, one `LearningStore` | The update rewrites the existing path in place through `LearningService._replace_module_set`; no new store, file or table was created. |
| One `grade_interaction()` write path | Untouched; the update writes no assessment of its own. |
| One mastery policy / one adaptive policy | Neither was modified; mastery is only *kept* or *dropped* per the continuity grouping. |
| No fabricated assessments/PracticeItems | `practice_items = []` after a real confirm; no item is synthesized by the update. |
| Historical records never deleted | `preserve_history_ids` keeps attempts/evidence/error records for retained **and** reset objectives; verified in tests and in the seeded DB. |
| Mastery transfer only where the policy allows | 0.85 transferred to the retained objective only; the reset objective starts with no mastery. |
| Ambiguity fails closed | `ambiguous_continuity`, `objective_without_course_identity`, `duplicate_course_identity` block the update and write nothing (tests). |
| Drafts can never be targets | 409 `target_revision_not_published` (test + live API). |
| Publishing/opening never updates a path | Preview is stateless and cancel is inert; both verified against the live DB. |
| Atomic, stale-safe, concurrency-safe confirm | Single-transaction apply with `identity_map["preserved"]` assertion; token recomputed at confirm; two concurrent confirms apply exactly once (tests). |

---

## 11. Known limitations / not verified

1. **Browser input delivery.** In this automation session the preview bridge computed correct
   coordinates (and `document.elementFromPoint` at those coordinates returned the button) but
   dispatched no DOM `click`/key event — no `click` was observed on the document, and no network call
   followed. All journeys in §9 were therefore driven with `element.click()`, which dispatches a real
   `click` event and runs the real React handlers, real fetches and real backend transactions (the
   network log shows the resulting API calls and the DB assertions above confirm the effects). The
   rendering, logic, API calls and persistence are verified; *trusted* pointer/keyboard delivery is
   not.
2. **Multi-learner browser journey** was not possible: the isolated home runs with auth disabled, so
   every session is the same local admin. Cross-learner ownership is proven at HTTP test level
   (`test_a_learner_cannot_preview_another_learners_path` → 404).
3. **`tests/multi_user` 10 failures** are inherited (evidence in §5.1) and were not fixed here.
4. **i18n parity/audit exit 1** is inherited (`visual.*` gaps in `zh`, placeholder/empty-string debt,
   `jsxText` audit noise); none of the 37 new keys is implicated.
5. No screenshot was captured; the visual checks above are DOM/text/geometry measurements, not a
   human visual review.

---

## 13. Final decision

**PARTIAL** — implementation and all automated gates are complete; two verification
gates remain NOT VERIFIED and are not implementation defects:

- Multi-learner browser journey: not possible in the isolated home because auth is
  disabled (every session is the same local admin). Cross-learner ownership is
  proven at HTTP level (`test_a_learner_cannot_preview_another_learners_path` -> 404).
- Trusted pointer/keyboard delivery in the browser automation: the preview bridge
  computed correct coordinates but dispatched no DOM event; journeys were driven
  with `element.click()`, which runs the real React handlers, real fetches and
  real backend transactions. Rendering, logic, API calls and persistence are
  verified; only trusted pointer delivery is not.

All backend regression gates pass (1287 learning tests, 32 revision-update tests,
typecheck exit 0, production build exit 0). Inherited failures: 10 `tests/multi_user`
identity-binding failures (pre-existing, reproducible in isolation) and i18n
parity/audit exit 1 (pre-existing `visual.*`/placeholder debt; none of the 37 new
keys is implicated).

**Promotion note (Phase 4.30.1):** the two NOT VERIFIED gates (multi-learner browser
journey and trusted pointer/keyboard delivery) are now closed — see
`PHASE_4_30_1_BROWSER_ACCEPTANCE_CLOSURE_REPORT.md`. Phase 4.30 may be promoted from
PARTIAL to COMPLETE on the strength of that evidence, with the residual caveat that
responsive/RTL/locale-specific screenshots were not separately captured.

## 12. Final state

- Branch and HEAD unchanged: `feat/phase-4.19-visual-tutor-foundation` @ `159ca107d29c826783a3c9a8a64b9862471c1bdf`.
- Nothing staged (`git diff --cached --name-only` → 0 files), nothing committed, nothing pushed.
- `git status --porcelain` → 141 entries; 11 of them belong to Phase 4.30 (5 modified source files,
  4 locale files, 2 new Python files). The remainder are the pre-existing Phase 4.18/4.19
  working-tree changes that were already present when this task started.
- No `develop/` file was touched, no global git configuration was changed, and no existing work was
  reset, cleaned, force-checked-out or overwritten.
- Scratch artifacts from this verification (`.tmp-430-*`, the isolated `.tmp-430-home`) are local,
  untracked and removed after the run; the two servers started for it were stopped by PID.
