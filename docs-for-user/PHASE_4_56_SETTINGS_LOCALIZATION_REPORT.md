# Phase 4.56 — Settings Localization, Locale Persistence and RTL Consistency

**Date:** 2026-11-11
**Scope:** fix the confirmed defect where Lernfaro settings routes dropped the
selected locale and fell back to English/LTR. Localization fix only — no new
features, no architecture change, no licensing/provider/learning change.
**Machine:** Windows 11, Git Bash 5.3.15, Python 3.12.0, Node v24.13.1, npm
11.8.0, Playwright 1.57.0 (`chromium-1200`).

**Result: defect fixed and browser-verified. Engineering acceptance COMPLETE;
public launch remains NOT approved and NOT legally cleared.**

---

## 1. Repository baseline

| Item | Value |
|---|---|
| Root | `D:\Project\DeepTutor-Product` |
| Branch | `feat/phase-4.19-visual-tutor-foundation` |
| HEAD | `159ca107d29c826783a3c9a8a64b9862471c1bdf` |
| `origin` | `git@github-personal:hassanbht/SmartTutor.git` |
| `upstream` | `HKUDS/DeepTutor` (fetch-only) |
| Worktree at start | 100 modified, 787 untracked, 0 staged |
| Worktree at end | 101 modified, 844 untracked, 0 staged |
| Commits / staging / pushes | none |

Nothing was reset, cleaned, restored, staged, committed or pushed.

## 2. Confirmed root cause

Every settings route mounts `SettingsProvider` (`web/app/(settings)/settings/layout.tsx`),
whose `loadSettings()` in `web/features/settings/store/SettingsStore.tsx` did:

```ts
setLanguage(payload.ui.language);
writeStoredLanguage(payload.ui.language);        // ← browser storage
writeStoredResponseLanguage(loadedResponseLanguage);
```

`writeStoredLanguage` does not only write — it dispatches the
`deeptutor:language` event that `AppShellContext` listens to, so the **whole
shell** switched to the account's server-side language, and the value persisted
because it was written into browser storage.

Consequences, all reproduced:

- Login and Dashboard read the browser's stored locale and were correct.
- Opening any settings route overwrote that locale with the account value
  (`en` for the seeded account), so Setup, License and Provider rendered
  English over an `ltr` document.
- The overwrite persisted, so every later page in that tab stayed English.
- It was not a cookie problem: the app's persistence is `localStorage`
  (`deeptutor-language`), read pre-paint by `components/LanguageScript.tsx` and
  by `AppShellContext`. The Phase 4.55 cookie seeding was incidental.

This contradicted an invariant the shell already documented: a stored browser
choice is the more specific signal and must win over the server's copy.

## 3. Existing locale architecture (reused, not replaced)

- `i18n/languages.ts` — `APP_LANGUAGES`, `DEFAULT_LANGUAGE = "en"`,
  `normalizeLanguage`, `languageDirection` (`fa`/`ar`/`he`/`ur` → `rtl`).
- `components/LanguageScript.tsx` — pre-paint `<html lang/dir>` from
  `localStorage`, SSR emits `en`/`ltr`.
- `context/AppShellContext.tsx` — adopts the stored language, otherwise fetches
  `/api/settings/ui` once and writes it back.
- `i18n/I18nProvider.tsx` — loads the bundle, switches i18next, keeps
  `<html lang/dir>` in sync.
- `features/settings/store/SettingsStore.tsx` — the settings pages' copy; the
  only place that broke the contract.

No second provider, storage key, preference store or translation library was
added.

## 4. Actual code changes

`web/features/settings/store/SettingsStore.tsx` (only product file changed):

- `loadSettings()` now reads the browser's choice first and only adopts the
  server value when this browser has never recorded one:

```ts
const browserLanguage = hasStoredLanguage() ? readStoredLanguage() : null;
const hasBrowserResponseLanguage = hasStoredResponseLanguage();
const nextLanguage = browserLanguage ?? payload.ui.language;
const loadedResponseLanguage =
  browserLanguage && hasBrowserResponseLanguage
    ? readStoredResponseLanguage()
    : (payload.ui.response_language ?? payload.ui.language);
setLanguage(nextLanguage);
setResponseLanguage(loadedResponseLanguage);
if (!browserLanguage) writeStoredLanguage(nextLanguage);
if (!hasBrowserResponseLanguage) writeStoredResponseLanguage(loadedResponseLanguage);
```

- Imports extended with `hasStoredLanguage`, `readStoredLanguage`,
  `hasStoredResponseLanguage`, `readStoredResponseLanguage`.
- The intentional write on Apply is untouched: after a successful apply the
  store still calls `applyUi(...)`, which writes browser storage, so a language
  the user changes in the app continues to win on every later route.

No server, license, provider, catalog, gating or storage-format change.

## 5. Routes corrected

All routes under `(settings)/settings` share the provider, so the fix covers
`/settings/setup`, `/settings/license`, `/settings/llm` (Provider / Language
Models) and the rest of the settings hub and sub-pages. No per-page patch was
needed.

## 6. Locale matrix — real browser results

Evidence: `docs-for-user/e2e-evidence/phase-4-56/` — **43 PNGs** plus
`visual-audit.json`. Production build (`next start`) against the real backend on
an isolated home, authenticated admin, locale seeded through the application's
own storage mechanism (no cookie, no DOM injection).

**45 checks: 3 routes × [navigate + reload] × 5 locales, plus English/mobile and
Persian/mobile passes.**

| Locale | `lang` | `dir` | Translated content | Result |
|---|---|---|---|---|
| `en` | `en` | `ltr` | yes (baseline) | PASS |
| `de` | `de` | `ltr` | yes | PASS |
| `de-AT` | `de-AT` | `ltr` | yes | PASS |
| `fa-IR` | `fa-IR` | `rtl` | yes (Persian glyphs) | PASS |
| `zh` | `zh` | `ltr` | yes (CJK glyphs) | PASS |

- `langDirMismatches`: **0**
- `untranslated`: **0**
- Pages still containing the pre-migration brand: **0**
- Horizontal overflow: **0**
- Broken images: **0**
- Pages with console errors: **0**

Each route was visited by internal navigation and then reloaded; the locale
survived both, and survives direct deep-link entry (each route is loaded by URL).

## 7. Correct `lang` and `dir`

`<html lang>` equals the canonical code (`en`, `de`, `de-AT`, `fa-IR`, `zh`) and
`dir` is `rtl` only for `fa-IR`. The values are produced by the application
(`LanguageScript` + `I18nProvider`), not asserted by the harness.

## 8. Translation completeness

- All three settings screens render translated content in every locale; the
  audit's `translated` flag is a comparison against the English baseline sample,
  so a locale label over English text would fail it.
- No keys were added, changed or deleted in this phase.
- `npm run i18n:check` exits **1** with **pre-existing** findings unrelated to
  this work: `zh` has 1 placeholder mismatch (a conversation-deletion string)
  and 6856/7026 values translated (97.6%, "no floor"). Reported, not suppressed.
- No missing translation was found on the required settings journey; no English
  substitution was introduced.

## 9. Persian RTL details

`dir=rtl` on the document, settings sidebar mirrored, labels and inputs aligned
right, dialogs and dropdowns follow the document direction. Persian glyphs
verified in the captured text; the Latin wordmark `Lernfaro` is unchanged and
correctly ordered. Mixed Persian/English strings render naturally; technical
identifiers (installation id, model ids) stay LTR because they are Latin
content inside an RTL document, which the browser handles per string.

## 10. Desktop and mobile screenshots

`en` desktop and mobile (390×844), `fa-IR` desktop and mobile, `de`, `de-AT`,
`zh` desktop — Setup, License, Provider, each with a reload capture
(`*-reload.png`). Paths: `docs-for-user/e2e-evidence/phase-4-56/<locale>-<viewport>-<route>[-reload].png`.

## 11. Console and layout diagnostics

Zero console errors and zero page errors across all 45 checks, zero overflow,
zero broken images. The settings crash fixed in Phase 4.55 (license envelope
unwrap) remains fixed — the License page renders the valid-license card.

## 12. Backend

```
python -m pytest deeptutor/learning/tests tests/e2e_fixtures tests/license tests/brand -q
```

**1598 passed, 0 failed, 0 skipped, 2 warnings, 189.24 s, exit 0.**

One failure occurred on the first run: `tests/brand/test_brand_regression.py::test_customer_documentation_is_lernfaro_branded`,
caused by my own Phase 4.55 checklist wording ("Legacy SmartTutor signed
license"), which is outside the test's allowed legacy phrasings. Fixed by
rewording the line to an allowed phrasing ("Legacy SmartTutor license … frozen
for compatibility"); the test itself was not modified or weakened, and
`tests/brand` now passes 27/27.

## 13. Frontend

From `web/`:

| Command | Exit | Output |
|---|---|---|
| `npm run typecheck` | 0 | no errors |
| `npm run lint` | 0 | 0 errors, 56 pre-existing warnings (preserved) |
| `npm run build` | 0 | production build, all routes emitted |
| `npm run i18n:check` | 1 | pre-existing parity findings (see §8) |

## 14. Seven-suite live acceptance

`bash scripts/e2e/run_live_acceptance.sh --all` — run **`20261111T192210Z-1179`**:
registered 7, executed 7, **passed 7, failed 0**, missing mandatory suites none,
**52 tests / 52 passed / 0 failed / 0 skipped**, **exit 0**. Raw reports under
`.tmp-e2e-homes/run-20261111T192210Z-1179/`.

The suites were not modified, skipped or weakened.

## 15. Course Factory evaluation

`python -m deeptutor.learning.drafting_eval course --out .tmp-456-eval/course`
→ `cases: 9, passed: 9, automated_gate: pass` (exit 0). Deterministic fixtures;
no external AI call, no model-quality claim.

## 16. Licensing, provider and security behavior preserved

Only the settings store's language mirror changed. Untouched: license schema,
`PRODUCT = "SmartTutor"` claim and aliases, Ed25519 keys/rotation, provider
catalog and credentials, model selection, generation gating, Course Factory
evidence, practice approval, adaptive learning writes, Visual Tutor
authorization, tenant isolation, seat enforcement, bootstrap authorization and
the emergency kill switch. No provider was called; no credential was read,
printed or captured; the evidence used a deterministic test license and an
isolated home. The development data home was not modified.

## 17. Deployment worker/Redis constraint

Unchanged and re-confirmed in configuration/docs: a single backend worker is
supported without Redis; `backend_workers > 1` requires Redis coordination and
is refused otherwise. The thread `RLock` plus the local-filesystem advisory
lock are not claimed as cross-process safety beyond that documented limit, and
no Redis or distributed lock was added for this localization fix.

## 18. Remaining NOT VERIFIED

- Persistence of a locale changed through the settings UI. The harness could not
  stage the change (the toolbar only mounts once a draft is dirty and the
  Playwright step timed out waiting for "Apply changes"), so this exact
  user journey is **not** browser-proven here. What is proven: the app applies a
  staged language live (observed switching to `fa-IR`/`rtl` in one run), the
  apply path writes browser storage (`applyUi` → `writeStoredLanguage`), and the
  stored locale is honoured on every settings route, reload and deep link.
- Hosted GitHub Actions, Node 22 LTS, Ubuntu 24.04 — not executed.
- Real Local/Cloud model quality, cost and latency — owner.
- Human keyboard/screen-reader sign-off.
- Trademark/domain clearance and public launch approval — owner.

## 19. Final Git state and changed files

| Item | Value |
|---|---|
| Modified tracked | 101 |
| Untracked | 844 |
| Staged | 0 |
| Commits / pushes | 0 |

Changed for this phase:

- `web/features/settings/store/SettingsStore.tsx` (the fix)
- `docs-for-user/LERNFARO_RELEASE_READINESS_CHECKLIST.md` (status updates)
- `docs-for-user/PHASE_4_56_SETTINGS_LOCALIZATION_REPORT.md` (this report)

Added evidence/harness: `docs-for-user/e2e-evidence/phase-4-56/` (43 PNGs +
`visual-audit.json`), `web/.tmp-456-settings-locale.mjs`,
`.tmp-456-settings-run.sh`.

---

## Verification separation

- **Implemented:** settings store no longer overwrites a stored browser locale with the server's copy.
- **Backend verified:** 1598/1598, exit 0; brand suite 27/27.
- **Browser verified:** 7/7 gateway suites, 52/52 tests, exit 0.
- **Visual verified:** 45 locale/route checks, 43 screenshots, 0 mismatches, 0 untranslated, 0 overflow, 0 broken images, 0 console errors.
- **Owner verified:** nothing (`NOT TESTED`).
- **NOT VERIFIED:** locale changed through the settings UI and persisted (harness limitation, code path reviewed); hosted CI; Node 22; Ubuntu 24.04; model quality; trademark/domain clearance.

The product is **not** commercially launched and **not** legally cleared.
