# Phase 4.56.4 — Final Release Evidence Closure

Verification-only phase. It closes the three gaps Phase 4.56.3 left open: the
build that had timed out, the Playwright gate that was inherited rather than
re-run, and the de-AT browser audit that was not repeated from scratch.

**Status: PASS** — every required verification in this phase succeeded on a
fresh, sequentially executed run. One concrete product defect was found during
the browser audit and corrected minimally (§7). Product-owner acceptance is
still required and is not implied by this report.

---

## 1. Actual repository and Git baseline

| Item | Value |
| --- | --- |
| Repository | `D:\Project\DeepTutor-Product` (SmartTutor product checkout) |
| Branch | `feat/phase-4.19-visual-tutor-foundation` |
| HEAD | `159ca107d29c826783a3c9a8a64b9862471c1bdf` |
| HEAD date | 2026-11-03 13:34:53 +0100 |
| HEAD subject | `docs(phase-4.19.1): record production build success and final partial status` |
| `origin` | `git@github-personal:hassanbht/SmartTutor.git` (fetch + push) |
| `upstream` | fetch `https://github.com/HKUDS/DeepTutor.git`, push `https://invalid.invalid/DO-NOT-PUSH.git` (correct per `deeptutor-upstream-maintainer`) |

Working-tree baseline captured before any check ran:

| Baseline artifact | Content |
| --- | --- |
| `git-status-baseline.txt` | 1,090 lines = **109 modified (` M`) + 981 untracked (`??`)** |
| `git-diff-stat-baseline.txt` | 109 files changed, 16,540 insertions(+), 1,169 deletions(-) |
| `git-diff-name-only-baseline.txt` | 109 tracked files with unstaged modifications (+36 Git CRLF warnings captured from stderr) |
| `git-untracked-baseline.txt` | 981 untracked files (+3 Git CRLF warnings captured from stderr) |

All pre-existing modifications, untracked files and previous phase evidence were
preserved. No `git reset`, `git clean`, forced checkout, broad `git restore`,
staging, commit, amend, merge, rebase, cherry-pick or push was executed.
`git diff --cached --name-only` is empty at the end of the phase (nothing staged).

---

## 2. i18n coverage and checker output

`npm run i18n:check` (= `i18n:parity` + `i18n:audit`) — **exit code 0, 5 s**
(`i18n-check.log`).

| Locale | Translated | Coverage | Floor | Result |
| --- | ---: | ---: | ---: | --- |
| de-AT | 7,191 / 7,376 | **97.5 %** | 95.0 % | pass |
| de | 6,380 / 7,376 | 86.5 % | none | pass |
| zh | 6,936 / 7,376 | 94.0 % | none | pass |
| fa-IR | 3,913 / 7,376 | 53.1 % | 26.0 % | pass |

`[i18n:parity] OK`, and the strict audit line for the audited locale:
`[i18n:audit] de-AT: 5259/5259 used keys (100.0%), strict`. No threshold, floor or
exclusion was changed.

---

## 3. Typecheck and lint

| Check | Exit | Duration | Result |
| --- | ---: | ---: | --- |
| `npm run typecheck` | **0** | 35 s | pass (`typecheck.log`) |
| `npm run lint` | **0** | 80 s | pass, **56 warnings, 0 errors** (`lint.log`) |

The 56 warnings are the same pre-existing set recorded in Phase 4.56.3 (React
hook dependencies, `no-html-link-for-pages`, `no-literal-ui-text` advisories).
No warning was suppressed and no rule was disabled.

---

## 4. Complete successful build result

`npm run build` — **exit code 0, 94 s** (`build.log`, `build-result.txt`).

The build ran to completion with no timeout, no interrupted process, no lock
collision and no stale output:

```
✓ Compiled successfully in 20.5s
  Running TypeScript ...
✓ Generating static pages using 11 workers (56/56) in 2.0s
  Finalizing page optimization ...
  Collecting build traces ...
```

The route table was emitted in full (all `ƒ` dynamic and `○` static routes), and
`ƒ Proxy (Middleware)` was reported. This closes the Phase 4.56.3 gap where a
successful build exit code had never been established.

A second, independent build was required after the §7 correction and also
completed normally: **exit 0, 136 s** (`build-after-fix.log`,
`post-fix-checks.txt`). Checks were run strictly sequentially — no two Next.js
builds ever overlapped.

---

## 5. Fresh canonical Playwright run

`scripts/e2e/run_live_acceptance.sh --all` — **exit code 0** (`gate-run.log`,
`gate-summary.json`, `gate-summary.md`, `gate-suite-results.txt`).

* **Run ID: `20261113T161230Z-68`** — a new run executed after the Phase 4.56.3
  changes, not inherited from 4.56.2.
* Duration 1,155 s · Python 3.12.0 · Node v24.13.1 · Playwright 1.57.0.
* Gate `full`: 7 registered suites, 7 mandatory. Each suite received its own
  isolated `DEEPTUTOR_HOME`, its own backend and its own frontend.
* `--retries=0`, so a retried-green test could not be recorded as a pass.

| # | Suite | Tests | Passed | Failed | Skipped | Duration | Exit |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | Authentication (`authentication`) | 4 | 4 | 0 | 0 | 156 s | 0 |
| 2 | Tutor Practice (`tutor-practice`) | 9 | 9 | 0 | 0 | 124 s | 0 |
| 3 | Source-to-Course Adaptive (`source-to-course-adaptive`) | 14 | 14 | 0 | 0 | 309 s | 0 |
| 4 | Mastery Progression (`mastery-progression`) | 3 | 3 | 0 | 0 | 93 s | 0 |
| 5 | Course Factory Practice Authoring (`course-factory-practice-authoring`) | 8 | 8 | 0 | 0 | 227 s | 0 |
| 6 | Persisted Chat Practice Card (`chat-practice`) | 9 | 9 | 0 | 0 | 168 s | 0 |
| 7 | Customer onboarding and licensing (`onboarding`) | 5 | 5 | 0 | 0 | 77 s | 0 |

**7/7 suites passed · 52 tests: 52 passed, 0 failed, 0 skipped.** Counts were
re-read from each suite's own raw Playwright JSON (the seven `*-playwright.json`
files in this directory) rather than from the summary alone; all seven report
`failed=0, flaky=0, skipped=0`.

**Course Factory practice authoring:** passed 8/8 in its own fresh home, driving
the product UI (real PDF upload → structure → outline → lessons → publish →
practice draft → edit → approve → Guided Practice). The deterministic login
helper introduced in Phase 4.56.2 is preserved unchanged in
`web/tests/e2e-live/course-factory-practice-authoring.live.ts`: it races
`#username` visibility against a redirect, tolerates the post-paint redirect
window, and re-checks `/api/auth/status`. No timeout was increased, no test was
skipped and no assertion was weakened.

One earlier invocation of the same command aborted (exit 2) before running any
suite because two **stale E2E servers left over from a previous session**
(a `uvicorn ... --port 8331` and a `next start ... --port 3331`, both created
44 minutes before this phase started) still held the gate's ports. Those two
identified PIDs were stopped, the ports were verified free, and the gate was
then run once, cleanly, producing the run above. The abort was not reported as a
pass and produced no suite results.

---

## 6. Fresh de-AT browser audit

Executed from scratch after the 4.56.3 changes, against a clean isolated
instance: a fresh `DEEPTUTOR_HOME` (`.tmp-e2e-homes/audit-4564`), backend on
`127.0.0.1:8331`, production frontend on `127.0.0.1:3331`, accounts provisioned
through the repository's own `tests.e2e_fixtures.auth_fixture`. Real Chromium
(Playwright 1.57.0) drove every screen; nothing was inferred from JSON.

Harness: `audit-de-at-browser.mjs` (also kept as the runnable copy in `web/`
during the audit, then archived here). It signs in through the rendered form,
loads each screen in `en` and `de-AT` contexts, and captures the **rendered**
visible text plus user-facing attributes (`placeholder`, `aria-label`, `alt`,
`title`). Translation is proven by what the browser painted, not by reading
catalogs.

* Run result: **exit code 0**, `hard_failure_count: 0`, `failed_checks: []`
  (`de-at-audit-run-after-fix.log`, `de-at-browser-audit.json`).
* **17 screens × 2 locales = 34 renders**, desktop 1440×900 for all 17 and mobile
  390×844 for the 6 layout-critical ones.
* **37 screenshots** in `screenshots/`.

### Screens audited

| Screen | Route | Desktop | Mobile |
| --- | --- | :-: | :-: |
| Login | `/login` | ✓ | ✓ |
| Registration | `/register` | ✓ | — |
| Dashboard + navigation | `/` | ✓ | ✓ |
| Settings hub | `/settings` | ✓ | ✓ |
| Setup | `/settings/setup` | ✓ | — |
| License settings | `/settings/license` | ✓ | — |
| Provider settings | `/settings#connections` | ✓ | — |
| Course Factory | `/course-factory` | ✓ | ✓ |
| Learning | `/learning` | ✓ | ✓ |
| Practice (mastery) | `/learning/mastery` | ✓ | — |
| Adaptive practice | `/adaptive` | ✓ | ✓ |

Fully populated Learning/Practice UI in de-AT was additionally captured by the
fresh gate run in this same directory
(`desktop-1440-de-AT-guided-practice.png`, `chat-practice-de-AT-1440.png`): the
UI chrome is German ("Konzeptkarte", "Ablauf", "Vergleichsmatrix", "Praxis",
"Richtig", "Beherrschung", "Versuche") while the *practice item text* remains
English because that course was authored in `en` — content language is
independent of UI language by design, and is not a localization defect.

### Per-render results

All 34 renders: `document.documentElement.lang` equal to the selected locale
(`de-AT` or `en`), `dir="ltr"`, **0** raw translation keys, **0** broken images,
**0** horizontal overflow (`scrollWidth − innerWidth = 0`), **0** console
errors, **0** page errors, **0** failed or 5xx `/api/` requests.

No raw key, namespace key (`app:`/`settings:`), dotted key-shaped identifier or
uninterpolated `{{placeholder}}` appeared in any audited screen.

### Translation is real, not fallback

For every screen the de-AT token set differs from the en token set, which is the
positive proof that German was rendered:

| Screen | Differing tokens | Identical tokens |
| --- | ---: | ---: |
| Login | 7 | 2 |
| Registration | 9 | 2 |
| Dashboard | 51 | 2 |
| Settings hub | 83 | 5 |
| Setup | 113 | 8 |
| License | 85 | 5 |
| Providers | 64 | 4 |
| Course Factory | 30 | 1 |
| Learning | 35 | 0 |
| Practice | 26 | 0 |
| Adaptive | 31 | 1 |

### Product and technical names remain intact

The 40 identical tokens across all renders were each classified; none is an
unintended English *label*:

| Identical token | Classification |
| --- | --- |
| `Lernfaro` | Product name (intentionally untranslated) |
| `you@example.com` | Example address placeholder, same in every locale |
| `Chat`, `Layout`, `System`, `Plan`, `Installation` | German loanwords — verified present as identical values in `web/locales/de-AT/app.json` |
| `inst_23466a7fb43f4b3ab6d3d9a190949112` | Installation identifier (server value) |
| `permissive` | License enforcement-mode enum rendered as configuration data on Setup |
| 3 settings-navigation blurbs | Hover/`aria-label` tooltip copy only — see §8 |

### Language preference survival

* Navigation across all 11 screens kept `lang="de-AT"` and German copy.
* Hard reload on `/settings` kept `lang="de-AT"`, `localStorage["deeptutor-language"] = "de-AT"`, on **both** desktop and mobile
  (`persistence.desktop.ok = true`, `persistence.mobile.ok = true`,
  `de-AT-desktop-settings-after-reload.png`, `de-AT-mobile-settings-after-reload.png`).

### No stored preference

With no stored locale, an Austrian German browser locale
(`locale: de-AT`, `Accept-Language: de-AT,de;q=0.9`):

* server HTML `<html lang="en">` — the documented SSR default;
* rendered `lang="en"` with English copy ("Sign in to your account", "Email or
  username", "Sign in", "Don't have an account? Create one").

This matches the intended behavior in `web/components/LanguageScript.tsx`
(SSR cannot know a browser-local preference) and `web/i18n/languages.ts`
(`DEFAULT_LANGUAGE = "en"`); the UI locale is a browser-stored preference, not a
server- or account-negotiated one.

---

## 7. Defect found and minimal correction

### Defect: License page printed an English sentence in every locale

`/settings/license` visibly rendered **"0 of 0 seats remain."** on the de-AT
screen (captured pre-fix in the first audit run and in the pre-fix screenshot).

Root cause — `web/features/settings/sections/LicenseSettingsSection.tsx` built
the sentence with a JavaScript template literal **inside the translation key**:

```tsx
description={t(
  `${license.seats_available} of ${license.max_users} seats remain.`,
)}
```

Interpolating the numbers into the key produces a string that exists in no
catalog, so i18next fell back to the English sentence for *every* locale. The
parameterized key already existed and was already translated:
`"{{remaining}} of {{max}} seats remain."` →
`"{{remaining}} von {{max}} Sitzplätzen verbleibend."` (de-AT), and the Setup
wizard already called it correctly.

Correction (the only product-code change in this phase — same call shape as
`SetupWizardSection.tsx`, no new keys, no new translations):

```tsx
description={t(
  '{{remaining}} of {{max}} seats remain.',
  { remaining: license.seats_available, max: license.max_users },
)}
```

Verification after the correction: rebuild (exit 0), re-run of the full audit
(exit 0, 0 failed checks). The de-AT screen now renders
**"0 von 0 Sitzplätzen verbleibend."** while `en` still renders
"0 of 0 seats remain.", and the token disappeared from the identical-token set
for that screen (`de-AT-desktop-license.png`).

No other product code, locale value, threshold, exclusion, provider, license,
auth, provisioning, schema or migration was touched.

---

## 8. Still unverified / known limitations

1. **Hosted GitHub Actions is NOT VERIFIED.** The canonical gate passed on this
   machine only; the CI live job has not been run in this phase.
2. **Settings-navigation tooltip blurbs stay English outside Chinese.**
   `web/components/settings/navigation/settings-nav.ts` stores only `{en, zh}`
   copy, and `web/components/settings/SettingsNav.tsx` resolves it with
   `t(label.en)`. Labels are translated because those English strings are
   catalog keys; the three blurbs that are not catalog keys fall back to English
   as `aria-label`/hover tooltip text. They are **not** visible page content (the
   Settings hub body renders fully in German, `de-AT-desktop-settings-hub.png`).
   This is a pre-existing gap affecting all 11 non-Chinese locales, not a 4.56.3
   regression; correcting it needs new catalog entries in every locale, which is
   outside this phase's permitted corrections, so it is reported, not changed.

   > **Resolved in the follow-up requested after this phase.** Those five English
   > strings are now catalog keys in all twelve catalogs (`en`, `de-AT`, `de`,
   > `fa-IR`, `fr`, `ja`, `pl`, `pt`, `tr`, `uk`, `vi`, `zh`), with Chinese reusing
   > the copy the data file already carried and no existing translation
   > overwritten. `npm run i18n:check` was re-run green (`[i18n:parity] OK`; de-AT
   > 97.5 %, fa-IR 53.1 %, every locale 104/104 nav strings present), followed by
   > typecheck, lint and build (all exit 0). A fresh de-AT browser audit reports
   > zero failed checks with the identical-token count down from 40 to 28: the
   > three blurbs now render as "Design, Lerntext und Codeblöcke", "Das Modell
   > hinter den Aufrufen, die DeepTutor selbst ausführt." and "Welcher
   > Sprachanbieter welche Sprache vorliest.". Evidence:
   > `i18n-check-nav-tooltips.log`, `de-at-audit-nav-tooltips.log`,
   > `nav-tooltips-checks.txt`, `de-at-browser-audit.json`,
   > `nav-tooltip-localization-apply.mjs`. The finding above is preserved as the
   > historical record of this phase.
3. **Account-level language.** No server- or account-negotiated locale exists to
   verify: the UI locale is browser-stored, and the server-rendered default is
   `en`. That intended behavior was verified (§6), but there is no account
   preference to test.
4. **Provider settings were audited as an empty configuration.** No real AI call
   was made and no production credential was used; authentication, licensing and
   provisioning were exercised against synthetic accounts only.
5. **Practice screens** were audited in de-AT both as an empty state and, via the
   gate's own screenshots, with a populated course. A long interactive practice
   session was not driven by hand in this phase.
6. **Accessibility beyond language attributes** (focus order, contrast, screen
   reader output) was not audited.

---

## 9. Final Git status

Captured after all work, with nothing staged (`git-status-final.txt`,
`git-diff-stat-final.txt`, `git-diff-name-only-final.txt`,
`git-untracked-final.txt`):

| Item | Baseline | Final |
| --- | ---: | ---: |
| `git status --short --untracked-files=all` entries | 1,090 | **1,194** |
| Tracked files with unstaged modifications (` M`) | 109 | **109** |
| Untracked files (`??`) | 981 | **1,085** |
| Staged files | 0 | **0** |
| `git diff --stat` | 109 files, +16,540 / −1,169 | 109 files, +16,540 / −1,169 |

(The baseline `*-baseline.txt` captures were written with `2>&1`, so 36 Git
"CRLF will be replaced by LF" warnings are interleaved in those two files; the
baseline figures above are counted from the `git status` porcelain codes
(`109 M` + `981 ??`), and the final captures were re-taken with stderr
suppressed so their line counts are exact.)

* The tracked-file modification set is **identical** to the baseline (109 files
  both times, same `+16,540 / −1,169` diffstat): the symmetric difference of
  `git diff --name-only` between baseline and final is empty, so no previously
  clean tracked file was modified by this phase.
* The growth is entirely new untracked evidence: this report, the audit harness,
  logs, gate artifacts, screenshots and the final Git captures.
* The §7 correction lives inside
  `web/features/settings/sections/LicenseSettingsSection.tsx`, which is itself an
  **untracked file** in this working tree (pre-existing uncommitted product
  work), so the edit is a content change inside an already-untracked file and
  correctly produces no diff hunk. Nothing was staged or committed.

All changes remain unstaged and uncommitted. Nothing was pushed.

---

## 10. Final status

| Requirement | Result |
| --- | --- |
| Git baseline and full status captured | PASS |
| `npm run i18n:check` exit 0, de-AT ≥ 95 % | PASS (97.5 %) |
| `npm run typecheck` exit 0 | PASS |
| `npm run lint` exit 0 | PASS (56 pre-existing warnings) |
| `npm run build` exit 0, completed normally | PASS (94 s) |
| Fresh canonical gate: 7/7 suites, 52/52 tests, 0 failures, 0 skipped, exit 0 | PASS (`20261113T161230Z-68`) |
| Course Factory practice-authoring suite, deterministic login helper preserved | PASS |
| Fresh de-AT browser audit: login/registration, dashboard/nav, setup, license, providers, course factory, learning, practice | PASS (34 renders, 0 failed checks) |
| German rendered, no raw keys, names intact, no unintended English labels | PASS |
| Language survives navigation and reload | PASS (desktop + mobile) |
| Desktop and mobile usable: no broken images, no overflow, no console errors, no failed API requests | PASS |
| Defect found and minimally corrected | 1 (License seats sentence) — fixed and re-verified |
| Nothing staged, committed or pushed | PASS |

**Status: PASS.**

A successful verification phase does not substitute for product-owner
acceptance.

---

*Report: `docs-for-user/PHASE_4_56_4_FINAL_RELEASE_EVIDENCE_REPORT.md`*
*Evidence: `docs-for-user/e2e-evidence/phase-4-56-4/`*
