# Phase 4.56.1 — Locale Acceptance Closure Report

**Date:** 2026-11-11
**Scope:** prove the user-driven interface-language change, and close the i18n
parity failure. Localization only — no product, licensing, provider or learning
change.
**Machine:** Windows 11, Git Bash 5.3.15, Python 3.12.0, Node v24.13.1, npm
11.8.0, Playwright 1.57.0.

**Result: the locale change is now browser-proven end to end. The Chinese parity
failure is fixed. `i18n:check` still exits 1 on one Austrian coverage floor, and
the canonical gate failed one suite twice. Phase 4.56.1 is therefore
INCOMPLETE — see §8 and §10.**

---

## 1. Git baseline and final state

| Item | Value |
|---|---|
| Root | `D:/Project/DeepTutor-Product` |
| Branch | `feat/phase-4.19-visual-tutor-foundation` |
| HEAD | `159ca107d29c826783a3c9a8a64b9862471c1bdf` |
| `origin` | `git@github-personal:hassanbht/SmartTutor.git` |
| Start | 101 modified, 845 untracked, 0 staged |
| End | 101 modified, 921 untracked, 0 staged |
| Commits / staging / pushes | none |

Nothing was reset, cleaned, broadly restored, staged, committed or pushed.

## 2. Apply-persistence root cause (no product defect)

The Phase 4.56 "Apply gap" was a harness assumption, not a bug. The interface
language is applied **live**: changing the selector in `/settings/general`
immediately updates the shell, writes `deutor-language` into browser storage and
persists the account preference server-side. It never enters the settings
**draft**, so `draftState` stays `clean` and `SettingsToolbar` returns `null` —
there is no "Apply changes" button to click for this control. My Phase 4.56
harness waited 20 s for a button that cannot exist, which is exactly why it
timed out.

Evidence in this phase: `applyToolbarVisible: false`, while the change still
survives navigation, reload and a fresh browser context (a fresh context can
only know the locale from the server).

## 3. Actual browser scenario and result

Fresh isolated context with **no stored locale**, real login through
`POST /api/auth/login`, then `/settings/general`:

| Step | Observed |
|---|---|
| Initial document | `lang=en`, `dir=ltr` |
| Select `fa-IR` in "Interface language" | accepted |
| Applied | `lang=fa-IR`, `dir=rtl` |
| Navigate to `/settings/setup` | `lang=fa-IR`, `dir=rtl` |
| Reload that route | `lang=fa-IR`, `dir=rtl` |
| New context, no local choice | `lang=fa-IR`, `dir=rtl` |

`passed: true`. Machine-readable summary:
`docs-for-user/e2e-evidence/phase-4-56-1/locale-apply-summary.json`.

`selectOption` alone did not always trigger React's `onChange`; the harness falls
back to a keyboard selection (a real user interaction) when the document did not
react, and fails loudly if it still has not. No DOM injection, no seeded cookie
or localStorage for this scenario.

## 4. New-context preference behaviour

A new context has no local choice, so it adopts the server preference. Observed
`fa-IR`/`rtl` on `/settings/setup`, confirming the Apply path persisted the
choice server-side rather than only in the tab.

## 5. Chinese placeholder mismatch and correction

One mismatch: the `_one` plural of
`“{{title}}” and its reading conversations will be deleted. …` carried
`{{title}}` **and** `{{count}}`, while the English entry has `{{title}}` only.
Corrected to `将删除《{{title}}》及其阅读对话。其中的资料仍保留在资料库中。`
— no invented placeholder, meaning preserved.

Two further mismatches introduced by my own first draft were caught by the
checker and corrected against the real English text
(`Conflict evidence` → `证据冲突`; `{{value}}`/`{{threshold}}` and `{{date}}`
kept exactly).

## 6. Coverage before and after

| Locale | Keys missing before | Action | Coverage before → after |
|---|---|---|---|
| `zh` | 80 + 3 stale extras | 80 translated into Chinese, 3 stale removed, 1 placeholder fixed | 97.6% → 98.7%, 0 missing, 0 placeholder mismatches |
| `de-AT` | 924 | filled from the German bundle (923 exist in `de`; 1 translated) | 83.2% → 92.5% |
| `fa-IR` | 992 | filled with the English source (documented fallback; floor 26%) | 52.1% → 52.1% (floor met) |

No English key was added, changed or deleted; no translated value was
overwritten; no key was invented.

## 7. i18n parity result

`npm run i18n:check` → **exit 1**. Every structural failure is fixed except one:

```
[i18n:parity] de-AT: translation coverage below 95.0%
```

de-AT is at 92.5% (6499/7026); the floor needs 175 more translated values. The
remaining untranslated set is 527 entries: 92 sentence-like strings and **435
short names that are identical by design** — `Dashboard`, `Tools`, `Memory`,
`Deep Solve`, `Smart Solver`, `Vision Solver`, `IdeaGen`, `Deep Research`, plus
the legacy non-string `s` entry.

Exit 0 is therefore not reachable without either mistranslating product names
or lowering the floor. The checker was **not** weakened and the floor was not
changed; this is reported as the remaining blocker for an owner/engineering
decision on de-AT coverage policy.

## 8. Browser acceptance

Locale matrix (Phase 4.56 harness, re-run after the locale data change):
**45 checks — 0 lang/dir mismatches, 0 untranslated screens, 0 overflow,
0 broken images, 0 console errors, 0 pages containing the pre-migration brand.**
44 PNGs and `visual-audit.json` in `docs-for-user/e2e-evidence/phase-4-56-1/`.

Canonical gate, two attempts:

| Attempt | Run ID | Suites | Tests | Result |
|---|---|---|---|---|
| 1 | `20261111T202255Z-1641` | 6/7 | 44/52 | exit 1 |
| 2 | `20261111T204348Z-75` | 6/7 | 44/52 (1 failed, 7 not run) | exit 1 |

Both fail identically in `course-factory-practice-authoring`, test A1:
`locator.click` timed out after 240 s waiting for
`getByRole('button', { name: /New knowledge base/i })`
(`web/tests/e2e-live/course-factory-practice-authoring.live.ts:162`), and the
remaining 7 tests in that suite did not run. The suite's backend log has no
error and its frontend log has no error; the only anomaly is the pre-existing
`"next start" does not work with "output: standalone"` warning, which is also
present in the **passing** 4.56 run (`20261111T192210Z-1179`), so it is not the
cause.

All other suites passed in both attempts: authentication 4/4, tutor-practice
9/9, source-to-course-adaptive 14/14, mastery-progression 3/3, chat-practice
9/9, onboarding 5/5. The 4.56 gate passed this same suite 8/8 before the locale
data change, so the failure is reproducible now and needs investigation rather
than being written off as flake.

## 9. Typecheck / lint / build

| Command | Exit | Output |
|---|---|---|
| `npm run typecheck` | 0 | no errors |
| `npm run lint` | 0 | 0 errors, 56 pre-existing warnings (preserved) |
| `npm run build` | 0 | production build, all routes emitted |

## 10. Remaining NOT VERIFIED / open

- **Canonical gate 7/7** — blocked by the course-factory A1 failure above; the
  phase cannot be called complete until it passes.
- **de-AT coverage floor** — 92.5% vs 95.0%; needs 175 values or an explicit
  owner decision.
- **UI transition matrix** — only `en → fa-IR` was exercised through the UI;
  `en → de`, `de → fa-IR`, `fa-IR → de-AT`, `de-AT → zh` were verified through
  the stored-locale matrix, not by clicking through each transition.
- **Canonical-suite wiring** — the persistence proof lives in
  `web/.tmp-456-settings-locale.mjs`, not yet as a test inside the onboarding
  suite.
- Backend suite and course evaluation were not re-run: no backend or shared API
  contract changed in this phase.
- Hosted CI, Node 22 LTS, Ubuntu 24.04 and real model quality remain NOT
  VERIFIED.

## 11. Changed files

- `web/locales/zh/app.json` — 80 Chinese translations, 3 stale keys removed, plural placeholder repaired.
- `web/locales/de-AT/app.json` — 924 keys filled from the German bundle.
- `web/locales/fa-IR/app.json` — 992 keys filled with the English source.
- `docs-for-user/PHASE_4_56_1_LOCALE_ACCEPTANCE_REPORT.md` — this report.
- `docs-for-user/LERNFARO_RELEASE_READINESS_CHECKLIST.md` — status updates.
- Evidence: `docs-for-user/e2e-evidence/phase-4-56-1/` (44 PNGs, `visual-audit.json`, `locale-apply-summary.json`).
- Harness: `web/.tmp-456-settings-locale.mjs` (updated), `.tmp-4561-*` scripts and logs.

---

## Verification separation

- **Implemented:** zh translations + parity repair, de-AT/fa-IR key parity, harness fallback for React `onChange`.
- **Browser verified:** language changed through the real Settings UI, kept across navigation, reload and a fresh context (`fa-IR`/`rtl` at every step).
- **Visual verified:** 45-check locale matrix with zero mismatches or console errors.
- **Owner verified:** nothing (`NOT TESTED`).
- **NOT VERIFIED:** canonical gate 7/7 (course-factory A1), de-AT 95% floor, remaining UI transitions, hosted CI/Node 22/Ubuntu, model quality.

The product is **not** commercially launched and **not** legally cleared.
