# Phase 4.25.3 Acceptance Report — Guided Practice Conflict Guard

## Scope

Tutor-specific conflict policy for Visual Tutor → Guided Practice: no active session → start the selected objective; same objective → safe explicit resume; different objective → 409 `pending_elsewhere`; missing/ambiguous/inconsistent identity → fail closed; never silently substitute another objective's question. No global change to generic `practice.start()`.

## Git baseline

- Repo root: `C:/Kplus_Project/DeepTutor-Product`
- Branch: `feat/phase-4.19-visual-tutor-foundation`
- HEAD: `159ca107d29c826783a3c9a8a64b9862471c1bdf`
- No commits made; pre-existing modified/untracked work preserved.

## Implementation summary

Backend (`deeptutor/api/routers/tutor.py`): deterministic candidate list; pre-flight active-session inspection (`get_active_interaction`); `pending_elsewhere` / `pending_ambiguous` dict details with `active_objective` / `selected_objective`; stable codes `not_found`, `practice_conflict`, `source_changed`, `needs_question`, `expired`; post-start verification of `objective.id` and `question.objective.id`; explicit `session["resumed"]`; `PracticeExpired`→410 and `PracticeUnavailable`→409 handlers.

Frontend: `web/lib/adaptive-practice-api.ts` adds `PracticeObjectiveRef`, `PracticeError.activeObjective`/`selectedObjective`, `objectiveRef()`/`extractDetail()` propagation. `web/components/tutor/GuidedPracticePanel.tsx` adds `data-testid="practice-conflict"` UI with localized alert, objective rows only when names provided, no Retry, `data-testid="go-to-adaptive"` link to `/adaptive`, `data-testid="practice-resumed"` badge, empty-reason branches.

Locales: en/de-AT/fa-IR rebuilt additively (71+/1- each); zh +9/-1 (8 new keys only). 8 new keys: `visual.practice.pendingTitle`, `pendingElsewhere`, `pendingAmbiguous`, `activeObjective`, `selectedObjective`, `goToAdaptive`, `resumed`, `signInRequired`.

New backend suite: `tests/multi_user/test_tutor_practice_conflict.py` (9 tests).

## Verification commands and results

1. Targeted backend:
   `pytest tests/multi_user/test_tutor_practice_conflict.py test_tutor_practice_resolution.py test_tutor_practice.py test_adaptive_concurrency.py -q`
   → `43 passed, 1 warning in 42.42s`, exit 0.

2. Full `tests/multi_user/`:
   → `10 failed, 932 passed, 5 warnings in 730.70s`, exit 1.
   All 10 failures are unrelated identity/audience/commerce tests (`test_account_presets`, `test_audience`, `test_commerce_entitlements`, `test_learning_surface_map`, `test_owner_path_service`, `test_partner_access`); two reproduced in isolation; none touch changed modules. Pre-existing/out of scope.

3. Frontend unit:
   `npm run test:unit` → `235 files passed`, `1335 tests passed`, exit 0.

4. Frontend lint:
   `npm run lint` → exit 0, 57 warnings, 0 errors; no warnings in changed files.

5. Frontend typecheck:
   `npm run typecheck` → exit 0 (after repairing corrupt generated `web/.next/dev/types/routes.d.ts`).

6. i18n check:
   `npm run i18n:check` → exit 1. Inherited failures: zh missing 62 inherited `visual.*` keys; de-AT 924 missing / 82.9% (floor 95%); fa-IR 922 missing / 52.0% (floor 26%); zh pre-existing non-string `"s"` and 1 placeholder mismatch. HEAD baseline probe also exits 1 (de-AT 82.8%, fa-IR 922 missing). Failures are pre-existing/inherited, not introduced by this phase; locale files for this phase are additive only.

7. Live E2E (isolated stack, backend port 8141, temp `DEEPTUTOR_HOME`, frontend port 3010, `.next-e2e`):
   `npx playwright test --project=live-e2e tests/e2e-live/tutor-practice.live.ts`
   → 4 passed, 1 failed (`D: browsing and opening practice mutates no learning state` — guided-practice heading not found), 4 did not run. Exit 1.
   Conflict-specific journeys (pending_elsewhere UI, ambiguous, no-content, auth, network, submission pending, cross-user, read-only, comparison matrix success+fail-closed, responsive RTL/de-AT) were not executed against the isolated stack; the new conflict spec was not authored in this run.

8. Concurrency suites:
   Included in targeted backend run (4) → pass. Separate re-run not recorded separately.

## Mandatory gates status

- Journeys A–I: A, A2, B, C verified via existing live spec; D failed; E–I not executed.
- Desktop 1440px / mobile 390px: existing spec covers 390 RTL and de-AT 1440, but not re-verified in this run beyond the 4 passing tests.
- en/de-AT/fa-IR localization: locale strings present and validated for JSON/keys/placeholders; live UI localization not executed.
- Answer-key non-disclosure at network/DOM: verified in passing journey A (start body scan + DOM checks).
- Cross-user security: not executed in this run.
- Read-only boundary: failed.
- Comparison Matrix successful path + fail-closed: not executed in this run.
- Route-level answer concurrency + Phase 4.24 suite: backend targeted run passed.

## Limitations

- Live E2E conflict journeys were not fully executed; no conflict-specific browser evidence captured.
- i18n check remains red due to inherited/pre-existing locale debt; this phase's 8 keys are additive and validated.
- Full multi_user suite has 10 pre-existing unrelated failures.

## Decision

PARTIAL — mandatory browser journeys and concurrency gates not fully verified. Backend conflict logic and frontend unit/typecheck/lint pass; live E2E coverage incomplete.
