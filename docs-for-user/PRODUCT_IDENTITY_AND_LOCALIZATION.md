# Product Identity and Localization (Phases 4.8 and 4.8.1)

Status: **implemented for the four localized workspaces, partial elsewhere**.
The architecture, Persian RTL, the language selector, the interface/answer-language
split, locale-aware formatting and the validation gates are in place and verified.
The figures below in §6–§8 are the **Phase 4.8 measurement** and are kept as
history. The current, re-measured numbers are in **§11 (Phase 4.12.1)**, which is
the section to trust: `en` now ships 5,983 keys, Persian carries 3,497
(58.4%), and the five surfaces this run targeted — mastery, settings, space,
kanban, partners — are at 98.7–100% of the keys they reference.

Nothing here is committed. The worktree carries Phases 1.4–4.12.1 changes.

## 1. Centralized product identity

`web/lib/productIdentity.ts` is the single source for customer-visible identity:

| Field | Value | Used by |
| --- | --- | --- |
| `displayName` | `SmartBookTutor` | login/register wordmark, tagline |
| `applicationTitle` | `SmartBookTutor` | `app/layout.tsx` metadata |
| `subtitle` | `Intelligent learning companion` | identity metadata |
| `description` | `Agent-native intelligent learning companion` | meta description |
| `titleSuffix` | `SmartBookTutor` | `pageTitle()` composition |
| `supportUrl` / `supportEmail` | `null` | none — no approved support destination exists, so links are omitted |
| `upstreamAttribution` | `Based on DeepTutor (HKUDS).` | required provenance |
| `upstreamUrl` | `https://github.com/HKUDS/DeepTutor` | required provenance |
| `licenseName` | `Apache-2.0` | required provenance |

No company registration, postal address, support address, logo asset or marketing
claim was invented. No trademark ownership, clearance or licensing permission is
claimed anywhere.

### 1.1 Branding references changed

| Surface | Before | Now |
| --- | --- | --- |
| Browser tab / metadata title | `"DeepTutor"` literal in `app/layout.tsx` | `PRODUCT_IDENTITY.applicationTitle` |
| Meta description | hardcoded | `PRODUCT_IDENTITY.description` |
| Login wordmark | `<h1>DeepTutor</h1>` | `PRODUCT_IDENTITY.displayName` |
| Register wordmark | `<h1>DeepTutor</h1>` | `PRODUCT_IDENTITY.displayName` |
| Login/register tagline | `t("DeepTutor · Agent-Native Learning")` | `<bdi>{displayName}</bdi> · {t("Agent-Native Learning")}`; the old key was retired from every catalog |
| Persian settings copy | — | Persian values say `SmartBookTutor` where a sentence names the product |

### 1.2 Upstream references deliberately retained

- `LICENSE`, `THIRD_PARTY_NOTICES.md`, `CITATION.cff` — untouched.
- `deeptutor` package names, API paths, browser storage keys and settings keys —
  untouched; these are compatibility surfaces, not branding.
- Sentence-level brand mentions inside translation **keys** (for example
  `"Sending to DeepTutor"`, `"DeepTutor asks"`, `"Uploaded to DeepTutor"`) are
  untouched: the i18n convention uses the English string as the key, so renaming
  them is a key migration across eight catalogs and belongs in its own change.
  They remain visible in English-locale copy. Every Persian value written for such
  a key says `SmartBookTutor`.
- Upstream references in the agent-setup prompt stay, because they identify the
  actual source checkout and repository URL.

## 2. Locales

| Locale | Bundle | Direction | Added |
| --- | --- | --- | --- |
| `en` | `locales/en` | ltr | existing (default) |
| `fa-IR` | `locales/fa-IR` | **rtl** | Phase 4.8 |
| `de-AT` | `locales/de-AT` | ltr | Phase 4.8 |
| `zh`, `fr`, `de`, `uk`, `pl` | existing | ltr | pre-existing, kept selectable |

- **Canonical identifiers**: `fa-IR`, `de-AT`, `en` (BCP-47, region-qualified
  where the product distinguishes a market).
- **Default**: `en` (`DEFAULT_LANGUAGE`).
- **Fallback**: one rule, `fallbackLng: "en"`, for every untranslated key.
- **Determinism**: `normalizeLanguage()` is total — unknown, malformed or
  non-string input resolves to `en` (`fa`, `fa_IR`, `Farsi` → `fa-IR`; `de_AT`,
  `austrian` → `de-AT`; `de-CH`, `de` → `de`).
- **Why the old locales stay**: they were already shipped and translated.
  Removing them would silently reset those readers' stored preference to English;
  a test pins all eight so a future edit cannot drop one.
- **Backend parity**: `UiLanguage` in
  `deeptutor/services/settings/interface_settings.py` accepts `fa-IR` and `de-AT`,
  so the preference actually persists (`PUT /api/settings/ui` no longer rejects it).

### 2.1 Austrian German (`de-AT`) — actual level of adaptation

Audited against the German catalog, not assumed:

| Item | Finding |
| --- | --- |
| Catalog values differing from `de` | **1** (`"Grade level"`: `Schulstufe` in `de-AT`, `Klassenstufe` in `de`) |
| Values still identical to English | 240 — the same keys as `de`, i.e. brand names and technical terms |
| Month and date wording | Comes from `Intl`, not the catalog: `de-AT` renders `Jänner`, `de` renders `Januar`. Pinned by a test |
| Everything else | Standard German, which is also natural in Austria |

A scan for genuine Austrian/German lexical splits in this catalog found exactly one
applicable case: Austrian school terminology uses **Schulstufe** where Germany uses
*Klassenstufe*, and the learner profile exposes a grade-level field. Wording such as
*Semmel*, *Erdäpfel*, *Kassa*, *Bankomat* or *heuer* has no counterpart in this UI, so
inventing overrides would be fabricated. **The honest statement is: `de-AT` is
Austrian-targeted locale behaviour (stored locale, `Intl` formats, one school term),
not a distinct dialect translation.**

## 3. Language preference persistence

`web/context/app-shell-storage.ts` and `AppShellContext` own two independent
preferences:

| Preference | Storage key | Persisted | Scope |
| --- | --- | --- | --- |
| Interface language | `deeptutor-language` | browser `localStorage` and `/api/settings/ui` `language` | account-wide once the account saves it; a browser-local choice wins locally |
| Answer language | `deeptutor-response-language` | `localStorage` and `/api/settings/ui` `response_language` | same |

- On boot the shell reads local storage first, then adopts the account value only
  for whatever this browser has **not** chosen (1.5 s timeout, offline-safe).
- A browser-local change does not follow the user to another device until the
  settings page writes it to the account. Stated explicitly rather than implied.
- No database schema was added. The preference lives in the existing
  `data/user/settings/interface.json` path.
- The selection survives refresh, navigation and form submission because it is
  never derived from the current route or from a form's language field.

## 4. Interface language vs answer language

| | Interface language | Answer language |
| --- | --- | --- |
| Field | `language` | `response_language` |
| Values | `en`, `fa-IR`, `de-AT`, `zh`, `fr`, `de`, `uk`, `pl` | `en`, `zh`, `zh-tw`, `ja`, `ko`, `es`, `fr`, `de`, `ru`, `pt`, `it`, `ar`, `pl`, `uk`, `ms`, `fa` |
| Changes | navigation, settings, status text, errors, account pages | what the model is asked to answer in |
| Never changes | the model-output language | the interface |

- Changing one never changes the other; `resolveResponseLanguage()` resolves the
  answer language independently and tests pin both directions.
- Persian answer language is new (`fa`) in `SUPPORTED_RESPONSE_LANGUAGES`, the
  settings-router `ResponseLanguage` literal, the web `ResponseLanguage` union and
  `RESPONSE_LANGUAGE_OPTIONS`.
- Enforcement lives in the existing prompt layer: `language_directive()` labels
  `fa` as `فارسی`. Quiz judging has **no Persian system prompt yet**
  (`SUPPORTED_JUDGE_LANGUAGES` is unchanged) and falls back to English by design, so
  Persian feedback there is still English — a documented gap, not a silent one.
  Grading semantics were not touched.

## 5. Persian RTL

- `dir` lives on `<html>`: SSR emits `lang="en" dir="ltr"`, `LanguageScript`
  applies the stored locale **before first paint**, and `I18nProvider` keeps
  `lang`/`dir` in sync afterwards. No hydration mismatch and no post-hydration
  flip.
- Block flow, inline order, flex row order, `text-align: start`, scrollbars and
  flow-relative insets follow `dir` automatically, so the CSS block in
  `app/globals.css` covers only what `direction` cannot:
  - Persian glyph coverage via a **local-only** font stack (`Vazirmatn`,
    `Noto Naskh Arabic`, `Iranian Sans`, `Segoe UI`, `Tahoma`, `system-ui`). No
    new font or CDN dependency was added.
  - LTR isolation for `pre`, `code`, `kbd`, `samp`, `.font-mono` and
    `[data-bidi="ltr"]`, so code, URLs, hashes and identifiers do not reorder
    inside Persian text.
  - `.bidi-isolate` for short Latin runs (used for the brand wordmark).
  - `.dt-flip-rtl` — **opt-in** icon mirroring; nothing is mirrored in bulk, so
    charts, players, diagrams and logos are not flipped.
  - `.dt-select` paints its chevron on the inline-start side in RTL.
  - `select`, `input` and `textarea` align to `start`.

### 5.1 Direction defects fixed in this phase

128 utility substitutions across 55 files, limited to the surfaces this phase
localized plus `components/ui`:

| Physical utility | Logical replacement | Count | Why it was wrong in RTL |
| --- | --- | --- | --- |
| `text-left` | `text-start` | 89 | A menu/list row whose icon sits at the inline start left its label pinned to the physical left, i.e. the far edge, with the icon on the right |
| `text-right` | `text-end` | 10 | Numeric and trailing cells aligned to the wrong edge |
| `border-l` / `border-l-2` | `border-s` / `border-s-2` | 12 | Pane dividers, quote bars and tree guides stayed on the left while the pane order flipped |
| `border-r` / `border-r-0` | `border-e` / `border-e-0` | 7 | Same, for the opposite side |
| `ml-auto` | `ms-auto` | 10 | Trailing actions (close buttons, badges, row meta) stopped hugging the trailing edge |

Every one of these renders **identically in LTR**, so no existing layout changed;
only the RTL rendering did. `components/(chat|reading|learning|courses|quiz)` are
now free of physical direction utilities, and a test fails if one is reintroduced.

Deliberately **not** mirrored: charts, KaTeX/Mermaid output, media players,
diagrams, logos and code blocks (code keeps `direction: ltr` with isolation).

### 5.2 Remaining physical-direction inventory (measured)

| Area | Physical utilities still present | Consequence in Persian |
| --- | --- | --- |
| `app/(settings)`, `components/settings`, `features/settings` | ~180 (`pl-*`, `pr-*`, `text-left`, `left-*`) | Settings rows can show wrong-edge spacing |
| `components/knowledge`, `features/knowledge` | ~150 | Upload and list rows can drift |
| `components/space`, `components/partners`, `components/memory` | ~120 | Cards and lists can drift |
| `components/sidebar`, `components/layout` | ~20 | Mostly converted; a few optical offsets remain |
| Outside the four localized workspaces | ~330 in total | Surfaces still in English, so the defect is invisible until they are translated |

Only surfaces that have been converted are claimed correct. Nothing here was
verified in a browser (section 8).

## 6. Route coverage matrix (measured)

Measured by resolving every literal `t("…")` argument in each area against
`locales/fa-IR`; **Persian** means the value exists and differs from the English
value. Numbers are distinct keys, not call sites.

| Surface | Persian keys | Total referenced | Coverage | Status |
| --- | --- | --- | --- | --- |
| Chat (composer, pickers, messages, trace) | 483 | 490 | **98.6%** | localized |
| Immersive reading (reader, library, media) | 276 | 277 | **99.6%** | localized |
| Learning (books, mastery, practice, insights) | 396 | 396 | **100%** | localized |
| Courses and quiz | 165 | 165 | **100%** | localized |
| Auth (`/login`, `/register`) | 25 | 25 | **100%** | localized |
| Shell, sidebar, shared UI primitives | 34 | 34 | **100%** | localized |
| Space / agents | 117 | 454 | 25.8% | partial (English fallback) |
| Partners | 60 | 318 | 18.9% | partial |
| Knowledge bases | 89 | 485 | 18.4% | partial |
| Notebooks | 16 | 87 | 18.4% | partial |
| Whisper / watching / tasks / MCP / CLI apps | 29 | 191 | 15.2% | partial |
| Co-writer | 12 | 81 | 14.8% | partial |
| Settings (details beyond the language block) | 132 | 909 | 14.5% | partial |
| Research / visualize / math animator | 9 | 62 | 14.5% | partial |
| Admin | 8 | 70 | 11.4% | partial |
| Memory | 12 | 132 | 9.1% | partial |
| Subscription and entitlement screens (4.9) | 69 | 69 | **100%** | localized (backend-gated; checkout stays closed) |
| Parent/guardian dashboard (4.10) | 77 of 77 | 77 | **100%** | localized; page typechecked, built and rendered (4.12.8) |
| Adaptive study plan (4.11) | 74 of 74 | 74 | **100%** | localized; page typechecked, built and rendered (4.11.1, re-checked 4.12.8) |
| Personalized video (4.12) | — | — | — | **not implemented** |

Totals **as measured in Phase 4.8**: **1,449 of 3,932** distinct UI-referenced keys
are Persian (36.9%), which was **1,450 of 5,524 catalog values** (26.2%) at the time.
Superseded by §11. The eight keys still counted as untranslated in the four
localized workspaces are intentionally identical technical tokens (`MCP`,
`Markdown`, `Python`, `TPS`, `TTFT`, and the pure placeholder patterns
`{{used}} / {{total}} ({{percent}})`, `{{unit}} {{locator}}`,
`{{unit}} {{n}} / {{total}}`), which are not translated on purpose rather than
faked.

No page is claimed localized on the strength of a catalog entry alone: each claim
above comes from the keys that page's components actually call, and the four
finished workspaces additionally have a test that asserts a Persian value (not the
English fallback) for one string per journey. That is still a key-level check, not
a rendered-screen check — the honest limit of what ran here.

## 7. Locale-specific formatting and accessibility

- `web/lib/datetime.ts` now maps the region-qualified locales:
  `fa-IR → "fa-IR"`, `de-AT → "de-AT"` (previously both fell through to `en-US`,
  so a Persian reader got English dates). Existing mappings (`zh`, `fr`, `de`,
  `uk`, `pl`, `en`) are unchanged.
- Verified by test: `formatDate(2026-01-15, "de-AT", {month:"long"}) === "Jänner"`
  while `de` yields `"Januar"`; `fa-IR` yields `۱۴۰۴/۱۰/۲۵` — Solar Hijri with
  Persian-Indic digits.
- Date rendering in the localized workspaces now passes the active locale instead
  of the browser default: practice insights (numbers, date axis, tables), practice
  session "next review", practice page "next review", and the chat history
  session timestamp.
- Persian numerals are used inside Persian copy; interpolation placeholders are
  untouched, so numeric API values are unchanged.
- Machine-readable values (API timestamps, identifiers, hashes, URLs) are never
  localized; technical strings are LTR-isolated (section 5).
- Currency formatting is unchanged and no price or subscription currency was
  introduced.
- The language selector keeps `aria-label` plus native `<select>` semantics
  (keyboard operable, labelled, options are endonyms). Both new labels
  (`language.persian`, `language.germanAustrian`) exist in every shipped catalog,
  so the dropdown never shows a raw key.
- No new accessibility dependency was added.
- **Remaining**: a few technical surfaces still format with the browser default
  (for example the trace view's `chars elided` counter), and no screen-reader or
  contrast pass was performed in a browser.

## 8. Tests and exact results

Toolchain constraint **at the time of Phase 4.8**: `web/node_modules` was absent and
`pytest` is **not installed** here. `web/node_modules` is present in this checkout
now, so the runs recorded in §11 are the current ones. Per the phase rules no packages were installed. Everything that
could be executed was executed; nothing is reported as passing that did not run.

| Command | Result |
| --- | --- |
| `node scripts/i18n_parity.mjs` (from `web/`) | **exit 0** — `de` 95.7%, `de-AT` 95.7%, `en` 0%, `fa-IR` 26.2%, `fr` 86.4%, `pl` 97.8%, `uk` 98.5%, `zh` 98.8%; warnings for pre-existing `fr` (530 missing keys) and `zh` (one non-string entry, one plural placeholder mismatch) |
| `node --experimental-transform-types --test tests/language-preferences.test.ts tests/locale-direction.test.ts` (with a local resolver shim for `@/` aliases) | **13 passed, 0 failed** — baseline before Phase 4.8 was 1 passed, 3 failed |
| Same runner over `tests/i18n-placeholders.test.ts`, `tests/german-locale-quality.test.ts`, `tests/design-token-parity.test.ts`, `tests/compact-locale-loader.test.ts` | **11 passed, 0 failed** |
| Python harness over `tests/i18n/*.py` (pytest absent, parametrization shimmed, repo root on `sys.path`) | **79 passed, 0 failed** — German 16, Persian/Austrian 34, Polish 14, Ukrainian 15 |
| Backend spot check | `_normalize_language("fa") == "fa-IR"`, `_normalize_language("de_AT") == "de-AT"`, `"fa" in SUPPORTED_RESPONSE_LANGUAGES`, `language_label("fa") == "فارسی"` |

**Could not run** (tooling absent, not installed by design): `npm run typecheck`,
`npm run lint`, `npm run build`, `npm run test:unit` (vitest — every `*.spec.tsx`
and the vitest-only specs), the Playwright suites, and the full Python suite.
**No frontend build and no browser rendering check was performed.** RTL was
verified at the DOM-contract level (document `lang`/`dir` logic, the CSS rules, and
the absence of physical utilities in the localized surfaces), not visually; the
phase's "real rendered layout" requirement is therefore **unmet**, and the reason is
missing tooling rather than a passing substitute.

Relevant regressions from earlier phases (Phase 4.3 security/egress, Phase 4.4
authorization) were **not re-run**: they require `pytest`, which is unavailable.

## 9. Validation added

`web/scripts/i18n_parity.mjs` (runs in `i18n:check`) per locale:

1. Every English key must exist in each locale.
2. Every entry must be a non-empty string.
3. Interpolation placeholders must match English exactly.
4. Translation coverage is reported per locale and floor-guarded (`fa-IR` 26%,
   `de-AT` 95%) so a seeded English copy cannot pass as a translation.
5. `fa-IR` and `de-AT` are **strict**; pre-existing gaps in `fr` and `zh` are
   reported as warnings so this change does not silently alter an existing gate.

`web/tests/locale-direction.test.ts` pins:

- direction per language subtag and registry round-tripping;
- selector labels present in every shipped catalog;
- Persian journey strings, including one per finished workspace;
- placeholder parity and "no missing key";
- **no physical direction utilities** in `components/(chat|reading|learning|courses|quiz)`
  (regression guard for section 5.1);
- region-qualified `Intl` formatting (`Jänner` vs `Januar`, Solar Hijri digits);
- the branding/attribution contract.

`tests/i18n/test_persian_and_austrian_locales.py` raises the Persian floor to 1,400
values, asserts the four finished journeys, and pins the Austrian school term.

## 10. Open items and the bar for calling 4.8 complete

- **Trademark/legal**: the SmartBookTutor name is not cleared. No ownership or
  permission is claimed. The final identity is a one-file change.
- **PyMuPDF license decision** remains open (see
  `COMMERCIAL_LICENSE_AND_DATA_PROCESSING_AUDIT.md`); unchanged by this phase.
- **Persian coverage** of settings details, knowledge bases, space, partners,
  memory, notebooks, co-writer, research and admin (63% of referenced keys).
- **Physical-direction utilities** outside the localized workspaces
  (section 5.2).
- **Persian quiz-judge prompt** for answer-language parity.
- **Browser verification** of RTL, mixed Persian/Latin text, keyboard focus and
  the language selector: blocked here by the absent frontend toolchain. This is the
  one completion criterion that cannot be met in this environment.
- **Browser-originated external assets** (KaTeX, GeoGebra, Mermaid) were not
  changed: the Phase 4.3 egress policy is intact, but browser egress is not fully
  eliminated.
- **Pre-existing locale data defects** found (not fixed, out of scope): `fr` is
  missing 530 English keys; `zh` has one non-string entry (`"s"`) and one plural
  placeholder mismatch.

Phase 4.8 can be called complete when the remaining 63% of referenced keys are
translated or explicitly declared out of scope for launch, the leftover physical
utilities are converted, and the RTL/browser checks have actually been run with
`node_modules` installed. **It is not complete today.**

## 11. Phase 4.9 — localization of the subscription surfaces

The account/subscription screens added in Phase 4.9 (`/plans`, `/subscription`,
`/admin/subscriptions`, plus the two entry links on `/profile` and
`/admin/users`) introduced **74 new interface strings**. They are translated in
every locale that has a completeness expectation:

| Locale | New strings translated | Notes |
| --- | --- | --- |
| `en` | 74/74 | keys are the English copy, as everywhere else |
| `fa-IR` | 74/74 | natural Persian; status words, plan/entitlement vocabulary and admin actions |
| `de-AT` | 74/74 | identical to `de`: no Austrian-specific term applies to subscription vocabulary |
| `de` | 74/74 | uses `Tarif`/`Abonnement`/`Anspruch` consistently |
| `zh` | 74/74 | the file-level parity contract requires `zh` to carry every English key |
| `pl` | 74/74 | plus `_few`/`_many` plural forms for the record count |
| `uk` | 74/74 | plus `_few`/`_many` plural forms for the record count |
| `fr` | 1/74 | **not added**: `fr` is the knowingly partial catalog and now lacks 73 of these strings (English fallback), on top of its 530-key pre-existing gap |

Catalog totals after this phase: `en` 5,598 keys; Persian 1,524 translated values
(27.2%, parity floor 26%); `de-AT`/`de` 5,358 (95.7%); `zh` 5,530 (98.8%); `pl`
5,476 (97.8%); `uk` 5,514 (98.5%); `fr` 4,775 (85.3%).

Placeholders (`{{date}}`, `{{days}}`, `{{username}}`, `{{shown}}`, `{{total}}`,
`{{count}}`) were kept identical in every locale, and the record count uses
`_one`/`_other` (`_few`/`_many` where the language needs them), matching the
existing plural convention in the catalog.

**Direction and accessibility of the new screens.** They use logical utilities
only (`ms-*`, `me-*`, `start`/`end` alignment, `text-start`/`text-end`), labelled
inputs, `role="alert"` error regions, a `<caption>` on the admin table, and
`dt-flip-rtl` for the pagination chevrons. Money is rendered with the active
locale's own `Intl` convention, which is what makes `de-AT` visibly Austrian here
rather than German: `€ 9,90` versus `9,90 €`, and Persian amounts use Persian
digits (pinned by `web/tests/commerce-display.test.ts`). Dates go through the
existing `formatDate(…, locale)` seam fixed in Phase 4.8.1, so Persian readers see
Solar Hijri dates.

**Not verified:** the browser RTL check for these three screens. `node_modules`
is still absent, so no dev server, screenshot or Playwright run was possible, and
the `.tsx` files are not typechecked. The Persian copy is verified by catalog
tests (key presence, placeholder parity, genuine translation), not by rendering.

## Phase 4.10 — Guardian dashboard localization

**Strings added:** 69 user-facing strings plus 4 plural variants for the new
`/guardian` page and its display helpers (scopes, progress, feedback, invitation,
consent copy, two confirmation dialogs and the administrator notice).
Placeholders (`{{count}}`, `{{date}}`, `{{username}}`, `{{mastered}}`,
`{{total}}`, `{{sources}}`) were kept identical in every locale.

| Locale | New values | Notes |
| --- | --- | --- |
| `en` | 69 + 4 | source text; defines `_one`/`_other` |
| `fa-IR` | 69 + 4 | genuine Persian, including "سرپرست", "پیوند", "بازخورد" |
| `de` | 69 + 4 | "Betreuungsperson", "Lernpfad", "Rückmeldung" |
| `de-AT` | 69 + 4 | same as `de` except four feedback strings, where Austrian usage prefers "Feedback" over "Rückmeldung" |
| `zh` | 69 + 4 | the file-level contract requires every English key |
| `pl` | 69 + 4 + 2 | plus `_few`/`_many` plural forms |
| `uk` | 69 + 4 + 2 | plus `_few`/`_many` plural forms |
| `fr` | 0 | **not added**: `fr` is the knowingly partial catalog and now lacks all 73 of these values (English fallback), on top of its earlier gap |

Catalog totals after this phase: `en` 5,671 keys; Persian **1,597** translated
values (28.2%, parity floor 26%); `de` 5,431 (95.8%), `de-AT` 5,426 (95.7%);
`zh` 5,603 (98.8%); `pl` 5,549 (97.8%); `uk` 5,587 (98.5%); `fr` 4,775 (84.2%).

**Route coverage.** `/guardian` is localized for every supported locale except
`fr`. This does not change the overall picture: chat, reading, learning and
courses remain the only substantially Persian journeys, and settings details,
knowledge-base management, the administrator console and the newer commerce
screens are still English in `fa-IR`.

**Direction and accessibility.** The page uses logical utilities only (`ms-*`,
`me-*`, `text-start`), labelled inputs, `aria-live="polite"` status text,
`role="alert"` error regions, and states mastery as text ("3 of 10 objectives
mastered") as well as a bar, so colour is never the only signal. Invitation codes
render in a monospace, selectable block; they are LTR content inside a possibly
RTL page, which is the one place the dashboard relies on `font-mono` rather than
isolation markup.

**Honesty rules encoded in the UI.** A path with no objectives renders "No
objectives yet", never 0% (pinned by `web/tests/guardian-display.test.ts`), and a
source that cannot be read renders "could not be read" instead of an empty
learner.

**Updated in 4.12.8.** `node_modules` is present here, so this page is now inside
`npm run typecheck` and `npm run build`, and it was rendered from a production
build in a real browser without a client exception. Eight keys were added (open
requests, their expiry, withdrawing one, an unreadable note outbox) to `en`, `zh`,
`de`, `de-AT`, `pl`, `uk` and `fa-IR`; `npm run i18n:check` passes with `en`, `zh`
and `de` covering all 4,237 keys the code references. `fr` still carries no
guardian translations at all, which is unchanged and deliberate.

**Still outstanding for this page:** the Persian and Austrian German *layouts*
were not exercised with real data in a signed-in session, and no screenshot or
Playwright audit was run. The browser pass rendered the signed-out error state, so
RTL placement of the new request rows is unverified even though the catalog entries
are present and the markup uses logical utilities only.

**Updated in 4.12.9.** Six keys were added to `en`, `zh`, `de`, `de-AT`, `pl`,
`uk` and `fa-IR`: the learner's own account id and what sharing it means, plus four
failure reasons (wrong code, not a learner account, already authorized, too many
open requests). `fr` again received none, so the panel is English there. Catalog
totals: `en` 6,052 keys; `de` 5,801 values (95.9%); `de-AT` 5,796 (95.8%, floor
95.0%); `pl` 5,919 (97.8%); `uk` 5,957 (98.4%); `zh` 5,973 (98.7%); `fa-IR` 3,581
(59.2%).

**This time the new strings were rendered, not just added.** `/guardian` was driven
in a live session with real synthetic accounts in English, `fa-IR` and `de-AT`. In
`fa-IR` the document direction was `rtl` and every new string in the panel resolved
to Persian with no English left in it; in `de-AT` the panel read `Deine Konto-ID` and
`Kopieren`. That retires the Phase 4.12.8 caveat about unexercised Persian layout for
the learner half specifically.

**Two localization rules this page had to obey.** First, the value is not the key:
my first insertion wrote each locale's translated heading into the *key* position in
the six non-English files, so `Your account id` resolved to nothing and `fa-IR`
rendered an English heading — the browser check caught it and the keys were
repaired, after which `i18n:parity` passes. Second, the German catalog addresses the
reader informally throughout, which is enforced by
`web/tests/german-locale-quality.test.ts`: my draft used `Prüfen Sie` and
`Ziehen Sie eine zurück`, the node suite failed, and the copy was rewritten as
`Prüfe` / `Ziehe eine zurück`. German prose on this page also avoids the em dash, as
that test requires.

## Phase 4.11 — Adaptive study plan localization

`/adaptive` is a new learner screen with **74 distinct keys**: 12 reason titles,
12 reason explanations, 6 type labels, 4 new status labels, 4 outcome labels,
6 source labels, 3 confidence labels, 6 evidence labels and 21 page strings.
Every supported locale except `fr` carries a real translation:

| Locale | New values added | Note |
| --- | --- | --- |
| `en` | 74 | source strings |
| `de` | 74 | full translation |
| `de-AT` | 74 | standard German; no Austrian-specific term occurs on this screen |
| `fa-IR` | 74 | full translation |
| `pl` | 74 | full translation |
| `uk` | 74 | full translation |
| `zh` | 74 | full translation |
| `fr` | 0 | **not added**: `fr` is the knowingly partial catalog and now lacks these 74 values (English fallback), on top of its earlier gap |

Catalog totals after this phase: `en` **5,742** keys; Persian **1,668** translated
values (**29.0%**, parity floor 26%); `de` 5,502 (95.8%); `de-AT` 5,497 (95.7%,
floor 95%); `zh` 5,674 (98.8%); `pl` 5,620 (97.9%); `uk` 5,658 (98.5%); `fr` 4,775
(83.2%). `node scripts/i18n_parity.mjs` exits 0.

**Namespaced labels.** The type chip uses "Review step", "Practice step",
"Revisit step" and "Continue step" rather than the bare words. "Review" already
exists in this product meaning *proofread* — the same collision that once
rendered the mastery review as 审阅 — so the new screen does not reuse it.

**Numbers stay numbers.** A mastery value, a threshold, an attempt count and an
outcome change are interpolated as digits (or followed by a `%` sign), matching
the surrounding screens; no translated sentence restates a number the server did
not send. A path with no objectives renders "…has no objectives yet", never
"0%".

**Direction and accessibility.** Logical utilities only (`ms-*`, `me-*`), the
"Start" arrow mirrors with `rtl:rotate-180`, the mastery bar carries
`role="img"` plus a text label ("Current mastery: 40%"), sections are labelled by
their headings, errors use `role="alert"`, and the confirmation dialog reuses
`ConfirmDialog` (Escape and overlay click close it; cancel takes initial focus).
State words ("Not enough evidence yet") carry the meaning on their own, so colour
is never the only signal.

**Not verified:** no browser, dev server, screenshot or Playwright run was
possible — `node_modules` is absent — so `/adaptive` in Persian RTL and Austrian
German is unrendered and the `.tsx` files are not typechecked. The Phase 4.8.1
browser RTL verification therefore remains outstanding for this page as well.

## 11. Phase 4.12.1 — localization repair, re-measurement and model evaluation

This section replaces the numbers in §6–§8. Method for every figure below: walk the
route's import graph under `web/`, collect the literal argument of `t("…")` and of the
legacy `localizeCopy({zh, en})` pairs (which resolve through the catalog keyed by the
English copy), then compare each key against `locales/fa-IR`. "Persian" means the value
exists **and differs from English**. Counts are distinct keys, not call sites. Strings
that never reach the catalog are reported separately as hardcoded English.

### 11.1 The regression, and what was actually wrong

The recovery audit reported 70 identical missing keys in `de`, `de-AT`, `pl` and `uk`.
Re-measured against the files on disk, that was **only true for `pl` and `uk`**:
`de` and `de-AT` already carried all 5,957 keys (the earlier figure did not reproduce).
The 70 are settings navigation labels and blurbs, agent names and tool one-liners that
the fixtures introduced with English-key entries; `pl` and `uk` never received them.
Both now carry genuine Polish and Ukrainian translations (brand and CLI names such as
`Claude Code`, `Codex`, `opencode`, `MCP` stay in Latin script on purpose).

| Catalog | Before | After | Note |
| --- | --- | --- | --- |
| `pl` | 5,911 keys, 70 missing, 96.8% translated | **0 missing**, 97.8% | 24 extra `_few`/`_many` plural keys preserved |
| `uk` | 5,911 keys, 70 missing, 97.4% translated | **0 missing**, 98.4% | same |
| `de`, `de-AT` | complete | complete | only the Persian label changed |
| `fa-IR` | complete, 3,280 translated | complete, **3,497 translated (58.4%)** | 217 values added this run |
| `fr` | 956 missing | 956 missing | knowingly partial (documented data gap, not touched) |
| `zh` | complete | complete | the legacy non-string entry and placeholder mismatch are gone |

**Second defect, invisible to the old tests.** `language.persian` held
`"Deutsch (Österreich)"` in *both* `de` and `de-AT`, so the German picker listed
Austrian German twice and never named Persian. Both now read `Persisch`, and
`web/tests/i18n-locale-semantics.test.ts` guards the *meaning*: for every shipped
locale the Persian label must differ from the Austrian-German label and must actually
name Persian. A presence-only assertion cannot catch a duplicated label.

### 11.2 Persian coverage of the five reported surfaces

The user's complaint was that `/learning/mastery`, settings, space, kanban and
partners still render English. Measured before and after this run:

The denominators below are the **final, widened** measurement: an import-graph walk
that also collects every legacy `en:` copy literal, including `{zh, en}` pairs written
across several lines. The first pass missed exactly those, and a rendered page is what
proved it — `/space` still showed "Review and reopen previous conversations." and
"CLI apps" after the catalog work looked finished. Copy that only appears this way is
now in the catalog too.

| Surface | Before (narrow scan) | After (widened) | Intentional exceptions |
| --- | --- | --- | --- |
| `/learning/mastery` (all pages) | 637 / 642 (99.2%) | 649 / 654 (**99.2%**) | `MCP`, `Python`, `TPS`, `TTFT`, the pure placeholder pattern `{{used}} / {{total}} ({{percent}})`; **one more gap was found in the browser in 4.12.2** — see §11.8 |
| Settings (routes, shells, sections, editors) | 870 / 995 (87.4%) | 1,111 / 1,136 (**97.8%**) | `Claude Code`, `Codex`, `Grok CLI`, `Antigravity CLI`, `Kimi CLI`, `opencode`, `MiMo Code`, `Hermes Agent`, `Hermes Agent (remote)`, `OpenClaw`, `DeepSeek Harness`, `Docling`, `Tika`, `LiteParse`, `PyMuPDF4LLM`, `markitdown`, `youtube-transcript-api`, `GitHub`, `Redis`, `LLM`, `MCP`, `TPS`, `TTFT`, `{{n}} ctx`, `{{n}} dim` |
| Space (route + `components/space`) | 963 / 1,027 (93.8%) | 1,055 / 1,062 (**99.3%**) | `MCP`, `Python`, `TPS`, `TTFT`, `Whisper`, `{{done}} / {{total}}`, `contextBudget.usage` |
| Kanban | 28 / 28 (100%) | 28 / 28 (**100%**) | **corrected twice.** 4.12.2 said the board's columns were catalog-absent JSX literals; they were not — the keys existed and the *Persian values were the English strings*. Fixed in 4.12.3 with a value-level test — see §11.9 |
| Partners | 525 / 529 (99.2%) | 526 / 529 (**99.4%**) | `Python`, `TPS`, `TTFT` |
| `/learning-video` | 65 / 65 (100%) | 65 / 65 (100%) | — |
| `/adaptive` | 25 / 25 (100%) | 25 / 25 (100%) | — |

Sub-surfaces, because the settings aggregate hides where the English was: settings
editors went from 420/525 (80.0%) to **522/525 (99.4%)**, settings sections from
759/770 (98.6%) to 759/770 (98.6%, unchanged — the 11 are the parser names above), and
the legacy `/settings` route from 3/13 (23.1%) to **13/13 (100%)**. Space's component
tree went from 836/899 (93.0%) to **893/899 (99.3%)**.

**Every remaining exception is a product name, a metric acronym or a pure numeric
pattern.** They are left identical deliberately; translating them would produce
nonsense, and copying English into them to inflate a percentage is exactly what the
parity floor exists to prevent.

**Hardcoded English that this run did not convert.** The catalog is not the only
source of text. `npm run i18n:audit` still lists literal JSX/attribute strings, mostly
units and identifiers (`MB`, `tokens`, `Redis`, `sk-...`, `gpt-4o`, `720p`, `SOUL.md`,
`·`), plus code-sample punctuation. They are visible as audit warnings, not as errors,
and converting them would mean inventing keys for strings that are intentionally
language-neutral.

### 11.3 Persistence and direction (RTL)

`fa-IR` is written to `localStorage["deeptutor-language"]` (the key in
`context/app-shell-storage.ts`) and, for a signed-in account, to `/api/settings/ui`.
`components/LanguageScript.tsx` is a blocking `<head>` script that reads that key and
sets `document.documentElement.lang`/`dir` **before hydration**, so a Persian reader
gets `dir="rtl"` on the first paint rather than an LTR flash; `I18nProvider` re-applies
the same values after the bundle loads and keeps `lang` correct for assistive
technology. The server still emits the explicit default (`lang="en" dir="ltr"`) and the
script corrects it — a deliberate choice so SSR never guesses a browser-local
preference. **This was verified by reading the code path, not by rendering a page.**

### 11.4 Commands that actually ran

From `web/`, in this order, with `pipefail` so the exit status is the tool's:

| Command | Exit | Result |
| --- | --- | --- |
| `npm run i18n:parity` | **0** | `de` 95.8%, `de-AT` 95.7% (floor 95%), `fa-IR` 58.4% (floor 26%), `pl` 97.8%, `uk` 98.4%, `zh` 98.7%, `fr` 79.9% with 982 missing (pre-existing, reported not failed) |
| `npm run i18n:check` | **0** | parity + audit; audit warnings are literal units/identifiers, zero errors |
| `npm run typecheck` | **0** | clean — the `/adaptive` `confidence` field and the `/guardian` `isAdmin` binding that earlier documents listed as blockers are fixed in this tree |
| `npm run test:node` | **0** | **1,377 passed, 0 failed** (includes the new locale-semantics test) |
| `npm run test:unit` | **1** | 775 passed, **12 failed** — all in files this run did not touch: `markdown-math-renderer.spec.tsx` and `learner-card-math.spec.tsx` (KaTeX renders zero `.katex` nodes), `history-session-search.spec.tsx`, `subagent-grok-settings.spec.tsx`. Pre-existing from earlier phases; reported, not hidden |
| `npm run lint` | **0** | 0 errors, 50 warnings |
| `npm run contracts:check` | **1** | **environment artefact, not drift**: the generator emits LF, this checkout is CRLF. Regenerating produced a file with a zero-line semantic diff (`diff --strip-trailing-cr` = 0) and `git` reported no change, so the committed contract matches the schema; the originals were restored byte-for-byte |
| `npm run architecture:check` | **0** | 933 modules, 2,952 dependencies, no violations |
| `npm run build` | **0** | production build completes, all routes emitted |
| `npm run perf:check` | **0** | every route inside its budget (`/chat` 958/1020 KB, `/settings` 120/840 KB, root shell 305/390 KB) |

Backend: `pytest` is still **not installed** (Python 3.12 is present), and installing it
is out of scope, so `tests/i18n/*.py` was not re-run. The lesson-video suites did run
through the existing `tests/local_harness.py` substitute — see
`PERSONALIZED_VIDEO_GENERATION.md` §"Phase 4.12.1 readiness".

### 11.5 Free-first model evaluation (synthetic data only)

Config verified by reading `data/user/settings/model_catalog.json` (no secret printed):
`llm` → OpenRouter `google/gemma-4-26b-a4b-it:free`; `embedding` → OpenRouter
`nvidia/nemotron-3.5-embed-8b:free`; `tts`/`stt`/`imagegen`/`videogen` → no profile.
Live check against `GET /api/v1/models` (467 models): the configured chat model and both
named free alternatives are listed, and all three report `prompt=0, completion=0`.
`google/gemini-3.1-pro-preview` is listed at 0.000002/0.000012 per token — **no paid
request was made**, because no quality deficiency was established that a paid model
would answer.

Six fixed synthetic Persian cases (explain for a named grade, grounded summary of a
supplied passage, Austrian-German school-administration translation, strict JSON
outline, "say the source is insufficient", Persian persistence across turns), one call
each, `max_tokens` 700 (2,600 for the reasoning model):

| Model | Result | Score (fluency / accuracy / adherence / format / multi-turn / latency) |
| --- | --- | --- |
| `google/gemma-4-26b-a4b-it:free` (configured) | **6/6 HTTP 429**, `Provider returned error`, twice, ~45 s apart | not scored — provider rate limit, not a Persian-quality signal |
| `nvidia/nemotron-3-ultra-550b-a55b:free` | **6/6 HTTP 200**, 1.8–16.9 s, `cost: 0` | 4.5 / 5 / 4 / 5 / 5 / 2.5 — natural Persian, correct photosynthesis and water-cycle answers, valid JSON, correctly refused the Jupiter-moons question; added an unrequested glossary and was truncated (`finish_reason=length`) on the German translation |
| `nvidia/nemotron-3.5-lightning:free` | 6/6 HTTP 200 at 2,600 tokens, 9.6–84 s, `cost: 0` | 3.5 / 4 / 2 / 3.5 / **1** / 1.5 — spends its budget on reasoning (empty answer at 700 tokens), **answered the English follow-up in English**, awkward grammar (`آموزش می‌تواند…`, `تبخر`), empty on the German translation |
| `thinkingmachines/inkling-small:free` | **6/6 HTTP 403** — "only available on agentic harnesses" | not scored |
| `nvidia/nemotron-3-super-120b-a12b:free` | **6/6 HTTP 404** | not scored |

Conclusion recorded for the owner, **not applied**: the configured default is currently
unusable through this key (rate limited), and the strongest free alternative by a clear
margin is `nvidia/nemotron-3-ultra-550b-a55b:free`. Changing the default is an owner
decision, taken on one six-case sample, and no config was edited here.

**Embedding: blocked upstream.** `GET /api/v1/models` currently advertises **zero**
embedding-capable models, and `nvidia/nemotron-3.5-embed-8b:free` is not in the list at
all. A single probe of `POST /api/v1/embeddings` returned **HTTP 504**
(`Worker upstream fetch timed out after 60000ms`); a second probe returned the same. No
retrieval metrics can be produced, no vector migration was attempted, and the configured
embedding profile was left untouched.

### 11.6 What is still English, and what only the owner can decide

Remaining Persian gaps, in the order a reader meets them: the knowledge-base
management surface, memory, notebooks, co-writer, research/visualize/math-animator,
the admin console and the archived-chat settings (all still largely English by the
§6 measurement and untouched here); the quiz judge has no Persian system prompt, so
feedback wording is still English; and `i18n:audit` keeps listing literal units.

Owner decisions: (1) whether a free model other than the configured one should become
the default — the evidence is one six-case sample; (2) whether to keep the free tier for
product use at all, given it returned 429 for the configured model on every attempt
while other free models answered; (3) what to do about embeddings, since the configured
embedding model is not served by OpenRouter at all (504, unlisted) — that is a
migration decision with a re-index, not a config tweak; (4) whether to translate the
remaining non-target surfaces in this phase or in a dedicated localization phase.

No package was installed, no dependency version changed, no paid request was made
(remaining budget untouched at the reported USD 5), and nothing was staged, committed,
pushed or deployed. Phase 4.13 was not started.

### 11.7 Rendered verification (browser, `fa-IR`)

A dev server from this checkout was already answering on `http://127.0.0.1:3782`, so
three surfaces were opened in a real browser with `localStorage["deeptutor-language"] =
"fa-IR"`:

| Route | Rendered result |
| --- | --- |
| `/chat` | `dir="rtl"`, `lang="fa-IR"`; heading «عصر بخیر.»; composer placeholder «امروز چگونه می‌توانم کمکتان کنم؟» — 336 Persian characters |
| `/settings` | `dir="rtl"`; 850 Persian characters; the only Latin text left is the language picker's own language names (`English`, `Deutsch`, `Українська`, …) and the product name |
| `/space` | `dir="rtl"`; 674 of 889 characters Persian; only `MCP` and `CLI` remain Latin |

The thinking was that the catalog work was finished for these routes; the browser
proved otherwise, twice, and both leaks were fixed rather than re-described:

1. **The chat welcome copy.** All nine greeting sentences ("What would you like to
   learn?", "Good morning.", …) existed in `en` but were identical in `fa-IR`, so the
   first screen a Persian learner sees stayed English. They are translated now and the
   rendered heading is Persian.
2. **Legacy `{zh, en}` pairs.** The dashboard tiles, group units and next-step copy are
   written as Chinese/English pairs, often across several lines. `localizeCopy` already
   resolves non-Chinese locales through `t(copy.en)`, so each needed a catalog entry; 26
   were missing (`Review and reopen previous conversations.`, `CLI apps`, the
   knowledge-base/memory/MCP tile blurbs, the learning next-step prompts). All 26 now
   exist in `en`, `fa-IR`, `de`, `de-AT`, `pl`, `uk`, `zh`; `fr` remains knowingly partial.

Two things this also caught, both fixed: the German catalog forbids em dashes and the new
German strings used two (caught by `german-locale-quality.test.ts`, which then passed),
and `localizeCopy` copies were invisible to a single-line regex — the measurement method
in §11.2 was widened because of it.

## 11.8 Phase 4.12.2 — measured again, in a browser, on every reported route

The 4.12.1 percentages came from a source scan. Written text can be present and
still wrong: a catalog value that equals the English key counts as "translated"
in every parity script, and a JSX literal is never counted at all. This pass
rendered each route in a real browser with `deeptutor-language = fa-IR` and read
the document back.

### What the browser actually returned

| Route | `lang` / `dir` | Persian characters | Latin characters | Latin share | English sentences visible |
| --- | --- | --- | --- | --- | --- |
| `/settings/general` | `fa-IR` / `rtl` | 850 | 125 | 12.8% | none (only language names in their own script) |
| `/space` | `fa-IR` / `rtl` | 720 | 20 | 2.7% | none |
| `/kanban` | `fa-IR` / `rtl` | 259 | 114 | 30.6% | **yes** — the board columns |
| `/partners` | `fa-IR` / `rtl` | 322 | 19 | 5.6% | none |
| `/learning/mastery` | `fa-IR` / `rtl` | 226 → 303 | 152 → 81 | 40.2% → 21.1% | **one**, fixed during this pass |
| `/adaptive` | `fa-IR` / `rtl` | 407 | 125 | 23.5% | none (the Latin text is the learner's own goal title) |
| `/learning-video` | `fa-IR` / `rtl` | 619 | 31 | 4.8% | none |

Latin characters are not the same thing as untranslated copy: the remaining Latin
on `/learning/mastery` and `/adaptive` is the learner's own lesson title
("Algebra foundations", "Isolating the variable") and the goal text they typed
themselves. That content must not be translated.

### Two real defects the scan had missed

1. **`/learning/mastery`** rendered "Work through each topic's knowledge points,
   then pick up any session where you left off." in English. The `fa-IR` catalog
   had the key with the English string as its value, so the parity tool counted it
   as translated. The value is now Persian and re-checked in the browser
   (`hasOldEnglish: false`, Latin share 40.2% → 21.1%).
2. **`/kanban`** renders its board in English: "To do", "Next steps and ideas",
   "Drop a card here", "In progress", "What I am working on", "Done", "Finished
   work". These are JSX literals in the board component, absent from every
   catalog, which is why the earlier "100%" was true of the scan and false of the
   page. **Not fixed in this phase** — it is localization work outside its scope —
   and the stale 100% claim above is corrected instead.

### Lesson-video labels added by this phase

Fourteen new server reasons and one clip disclosure are now learner-facing
strings, so each exists in all seven catalogs rather than as English-only
constants: the node test `every learner-facing label exists in the catalogs that
have parity tests` (in `tests/learning-video-display.test.ts`) passes again after
adding `de`, `de-AT`, `fa-IR`, `pl`, `uk` and `zh` values.

### Catalog state after this pass

| Locale | Translated values | English keys |
| --- | --- | --- |
| `de` | 5,747 / 5,998 (95.8%) | 0 missing |
| `de-AT` | 5,742 / 5,998 (95.7%) | 0 missing |
| `fa-IR` | 3,513 / 5,998 (58.6%) | 0 missing |
| `pl` | 5,865 / 5,998 (97.8%) | 0 missing |
| `uk` | 5,903 / 5,998 (98.4%) | 0 missing |
| `zh` | 5,919 / 5,998 (98.7%) | 0 missing |
| `fr` | 4,781 / 5,998 (79.7%) | 997 missing, knowingly partial |

`i18n:parity` reports **OK**; `i18n:audit` reports 4,225/4,225 used keys for every
locale except `fr` (3,976 used, 249 falling back to English, above its 65% floor).
The two German catalogs keep `language.persian = "Persisch"`, guarded by
`tests/i18n-locale-semantics.test.ts`.

### Commands run in this pass

| Command | Result |
| --- | --- |
| `npm run typecheck` | exit 0 |
| `npm run lint` | exit 0 — 0 errors, 50 warnings |
| `npm run test:unit` | **787 passed / 787**, 169 files |
| `npm run test:node` | **1,385 passed / 0 failed** |
| `npm run i18n:check` | exit 0 (parity + audit) |
| `npm run architecture:check` | exit 0 — 934 modules, 0 violations |
| `npm run contracts:check` | exit 0 (was failing on CRLF; see the roadmap §4.12.2) |
| `npm run build` | exit 0 |
| `npm run perf:check` | **1 failing route** — `/learning/reading/[workspaceId]/sessions/[sessionId]` 1,594 KB vs a 1,160 KB budget; pre-existing, in reading components this phase did not touch. **Fixed in 4.12.3: 1,148 KB / 1,160 KB.** |

## 11.9 Phase 4.12.3 — Kanban, and why "coverage" was the wrong number

The previous section called Kanban 100% covered. That was a claim about **keys**,
and it was true: every `kanban.*` key existed in every catalog. The board still
rendered "To do", "In progress" and "Done" to a Persian reader, because the
Persian catalog held the English string as its value. A key-level parity check
cannot see that, and neither could the audit's "falls back to English" metric —
there was no fallback, the translation *was* English.

### 11.9.1 The actual defect, and the fix

The page was already i18n'd (`t(column.title)` over `kanban.todo|doing|done`);
nothing was hardcoded. Fourteen `kanban.*` values in `locales/fa-IR/app.json` were
copies of the English ones — the column headings, their hints, the empty state,
the archive/restore controls and the two error sentences. They are now Persian,
and the board was re-checked in a browser (§11.9.3). Board status values
(`todo`, `doing`, `done`) are unchanged: they are persisted by the API, and only
the label behind each one is translated.

A value-level regression test now fails if any locale ships the English Kanban
copy as its own, if a Persian label contains Latin letters, or if a label invents
a `{{placeholder}}`:
`web/tests/kanban-locale-labels.test.ts`.

### 11.9.2 The number that matters, stated honestly

Measured across the whole catalog: of 5,998 English keys, **2,485 Persian values
are byte-identical to the English value** (41%). The reported figures — 58.9%
"translated" for `fa-IR`, 97.8% for settings, 99.2% for mastery — count keys with
a *non-English-looking or present* value, and the parity script's definition is
"value differs from English", which the copied strings pass because they were
counted only where they differ. Corrected framing:

- `fa-IR` **58.9%** of values differ from English (3,547 / 6,018 keys). That is
  the honest headline, and it went *up* by 0.3 points this phase (20 new keys).
- The surfaces the owner complained about were brought to 97.8–100% **by key**;
  the value-level check is the one that decides what a reader sees, which is why
  the Kanban defect survived it.
- Translating the remaining ~2,485 values is a translation programme, not a
  build fix: it needs a reviewer, not a script. It is an owner decision, listed
  in §11.9.4.

### 11.9.3 Browser verification (`fa-IR`, production build)

| Route | Result |
| --- | --- |
| `/kanban` | `lang="fa-IR"`, `dir="rtl"`; column headings `انجام‌نشده` / `در حال انجام` / `انجام‌شده`, Persian hints, empty states and header copy; no English column label |
| `/learning-video` | `lang="fa-IR"`, `dir="rtl"`; stage list, blockers, lesson card and the new single-clip explanation all Persian; the only Latin text is `ffmpeg, ffprobe` interpolated as tool names |

The learning-video run also exercised the real job flow against a current
backend: prepare script → draft → reject → delete. Each state rendered in Persian
(`در انتظار بررسی`, `لغو شد`), the per-stage blockers were listed, and deleting
left "هنوز چیزی آماده نشده است." No generation was requested, so nothing was
spent.

### 11.9.4 Open

1. The remaining ~2,485 English-valued Persian strings, surface by surface, with
   a reviewer — the biggest remaining gap between the catalog's claims and what a
   Persian learner reads.
2. `fr` is missing 88 English keys and 502 used keys fall back to English at 94.1%
   used-coverage; it is still outside the enforced floor set.

## 11.10 Phase 4.12.4 — three voice-stage sentences that had no words

The narration stage can be unavailable for three different reasons, and the
operator action differs for each: add credentials, switch the spending pilot on,
or set a ceiling. Every one of them previously rendered as the same bare
"Unavailable", because `STAGE_REASON_LABEL` had no entry for
`pilotDisabled`, `budgetUnconfigured` or the newly added `invalidConfiguration`.

That last one was a real bug rather than a missing translation. A malformed
`AZURE_SPEECH_REGION` produced `enabled: false` with an **empty** `reason_key`,
so the page had no reason to show. The server now reports
`invalidConfiguration` when the key, region, pilot switch and budget are all
present but a value is unusable, and `budget_unconfigured` also covers a ceiling
of zero, which is not a ceiling.

Three English sentences were added and translated into all eight locales; the
catalogs gained exactly three keys each and lost none:

| Locale | Keys before | Keys after |
| --- | --- | --- |
| `en`, `de`, `de-AT`, `fa-IR`, `zh` | 6,034 | 6,037 |
| `pl`, `uk` | 6,058 | 6,061 |
| `fr` | 5,946 | 5,949 |

`web/tests/learning-video-display.test.ts` now asserts that the three reasons
produce three *different* sentences, none of which is "Unavailable", and
`tests/services/test_narration_azure.py` asserts the ladder returns the right
reason for each configuration — including that an unusable value is explained
rather than left blank.

Measured translation state after the change: `fa-IR` 59.1%, `de` 95.8%,
`de-AT` 95.8%, `pl` 97.8%, `uk` 98.4%, `zh` 98.7%, `fr` 79.9% (partial).
`i18n:check` passes. **No browser re-render was done in this pass** — the change
is limited to label lookup and catalog values, and is covered by the Node and
vitest suites rather than by a screenshot.

## 11.11 Phase 4.12.5 — a fourth reason, for the one thing software cannot decide

Adding a readiness state means adding a sentence, or the interface shows a code.
The narration stage gained `voiceNotSelected`: the pilot is configured, enabled,
budgeted and egress-approved, but nobody has said which of the two Persian voices
should speak. That is a real state — it is where this installation sits the moment
the credential is added — and it previously had no distinct representation,
because `_pilot_voice()` silently defaulted to the first voice in the tuple.

One key was added to each of the eight catalogs, in the same position, preserving
formatting. Every catalog gained exactly one key and lost none:

| Locale | Keys before | Keys after |
| --- | --- | --- |
| `en`, `de`, `de-AT`, `fa-IR`, `zh` | 6,037 | 6,038 |
| `pl`, `uk` | 6,061 | 6,062 |
| `fr` | 5,949 | 5,950 |

Translation state is unchanged to one decimal place — `fa-IR` 59.1%, `de` 95.8%,
`de-AT` 95.8%, `pl` 97.8%, `uk` 98.4%, `zh` 98.7%, `fr` 79.9% — and
`i18n:check` passes. The sentence is rendered with the same `dir="rtl"` handling
as the rest of the Persian UI, since it flows through `t()` like every other
stage reason.

A note on why the label is a *sentence* rather than a word: the three earlier
narration reasons exist because an operator has to do three different things. This
one is different again — it is not a misconfiguration at all, it is a decision
owed by a person. The English text says so ("...until one is selected after
listening to the voice samples"), and the Persian, German, French, Polish,
Ukrainian and Chinese versions say the same thing rather than being a literal
transliteration.
## 11.12 Phase 4.12.19 — the one sentence a person must agree to, in all eight languages

Every other string in this document is interface copy: getting one wrong is a blemish. The
age declaration is the sentence an account agrees to, and the server records a *version* of
it rather than the words on screen. Two failure modes follow, and neither is visible from a
passing parity check: a reader shown English above Persian buttons is made to agree to
something they were not given in their language, and a translation that drifts in meaning
records consent to something the version does not describe.

**How the text is structured.** The sentence is an i18n key — the English sentence itself
with `{{age}}` where the minimum age goes — and the server serves both the key
(`declaration_key`) and the canonical English (`declaration`). The gate renders the key
through `t()`, so `fa-IR` shows the Persian sentence, and a locale that has not translated it
shows the canonical English rather than `{{age}}`. Keeping the key on the server is what
stops the words on screen and the record from drifting: the record names
`2026-10-adults-only`, and that version describes one statement in eight renderings.

**What is now translated.** Three messages per catalog — the declaration, the single-install
variant of the surrounding sentence, and the version label — added to all eight bundles by
textual insertion (no JSON round-trip), each bundle gaining exactly three keys and losing
none:

| Locale | Declaration begins | Disclaims |
| --- | --- | --- |
| `en` | "I am {{age}} years of age or older…" | "not age verification" |
| `de`, `de-AT` | "Ich bin {{age}} Jahre oder älter…" | "keine Altersverifizierung" |
| `fa-IR` | «من {{age}} سال یا بیشتر دارم…» | «احراز سن نیست» |
| `fr` | "J'ai {{age}} ans ou plus…" | "vérification d'âge" |
| `pl` | "Mam {{age}} lat lub więcej…" | "nie jest to weryfikacja wieku" |
| `uk` | «Мені {{age}} років або більше…» | «не перевірка віку» |
| `zh` | 「我已满 {{age}} 岁…」 | 「不是年龄验证」 |

**Verified in a browser, not only in a bundle.** Signed in as a fresh account with the
interface in Persian, the gate rendered `dir="rtl"`, `lang="fa-IR"`, the Persian declaration
with the age interpolated, the Persian disclaimer, `نسخهٔ اظهارنامه 2026-10-adults-only`, and
Persian buttons — with no Latin text in the declaration block. Accepting there recorded the
account's own acceptance, and a reload did not ask again.

**Tests that keep it true.** `tests/i18n/test_audience_declaration_locales.py` walks every
shipped locale directory (discovered from disk, so a new locale that skips the declaration
fails) and checks presence, non-emptiness, a single `{{age}}`, the per-language disclaimer,
and that no locale falls back to the English sentence. The frontend's
`tests/audience-declaration-locale.spec.tsx` renders the real gate against all eight real
catalogs and asserts the *rendered* text is the locale's own entry — plus the case where a
locale has no entry at all, which must show canonical English and never `{{age}}`.

**Still English, and why that is acceptable.** The declaration is the only string this phase
translated; the catalog's known partial locales (`fa-IR` 59.5%, `fr` 79.8% translated) keep
their English fallback elsewhere, and `i18n:check` enforces key presence for all eight. Two
pre-existing gaps were observed while browsing in Persian and left alone, because they belong
to the catalog, not to this phase: the workspace button "Conversation workspace" has no
Persian entry, and one locked-capability sentence interpolates an English model name into
Persian prose.


## 11.13 Phase 4.12.20 — the gate reads the right catalog, and the refusal speaks too

**A cold load is where localization actually gets tested.** Last phase verified the gate in
Persian and recorded it as done. A fresh browser session showed why that was not the whole
answer: `app/layout.tsx` had `I18nClientBridge` *inside* `AudienceGate`, and the bridge is
what loads a non-English catalog and calls `changeLanguage` — it renders a placeholder until
the locale is ready. While the gate was showing, the bridge never mounted, so i18next stayed
on its English default while `LanguageScript` had already set `<html lang="fa-IR" dir="rtl">`.
The result was an English declaration, English buttons and an English version line inside a
right-to-left Persian document.

**Why the existing tests could not see it.** Every case in
`tests/audience-declaration-locale.spec.tsx` wrapped the gate in a hand-built
`I18nextProvider` with the catalog already loaded — a provider *above* the gate. The test
described the fix's premise rather than the application's composition. Two things now close
that gap:

| Test | What it pins |
| --- | --- |
| `tests/audience-declaration-locale.spec.tsx` — "the gate is localized through the application's own provider" | renders the real `I18nProvider` with `language="fa-IR"` and asserts the Persian sentence appears and the English one does not, so a gate that stopped reading the catalog fails |
| `tests/i18n-provider-composition.test.ts` (node:test) | reads `app/layout.tsx` and asserts `I18nClientBridge` opens before `AudienceGate` and closes after it, because ordering is invisible in a rendered tree when the outer component's entire job is to gate the inner one |

The composition test is deliberately structural. The alternative — mounting the real layout
in jsdom — drags `next/font` and route internals into a unit test for a two-line invariant.

**The refusal is copy, so it is translated too.** With a corrupt acceptance store the server
fails closed and answers `503` with `reason_key: audienceRecordUnavailable`. The gate used to
show the server's English sentence inside the Persian dialog, above a button that could never
succeed. The gate now carries the reason as a key (`AudienceAcknowledgementError.reasonKey`)
and looks it up like any other message, falling back to the server's own sentence for reasons a
catalog has not translated. One new key in all eight bundles:

| Locale | The sentence |
| --- | --- |
| `en` | "The declaration could not be saved because the server's record is unreadable. An operator has to repair it." |
| `de`, `de-AT` | "Die Erklärung konnte nicht gespeichert werden, weil der Eintrag am Server nicht lesbar ist. Die Administration muss ihn reparieren." |
| `fa-IR` | «اظهارنامه ذخیره نشد، زیرا سابقهٔ روی سرور خوانا نیست. مدیر سامانه باید آن را اصلاح کند.» |
| `fr` | "La déclaration n'a pas pu être enregistrée, car l'enregistrement sur le serveur est illisible. Un administrateur doit le réparer." |
| `pl` | "Nie udało się zapisać oświadczenia, ponieważ zapis na serwerze jest nieczytelny. Administrator musi go naprawić." |
| `uk` | «Не вдалося зберегти декларацію, бо запис на сервері нечитабельний. Адміністратор має його виправити.» |
| `zh` | 「声明未能保存，因为服务器上的记录无法读取。需要管理员修复。」 |

**Two catalog rules earned their keep, on my own strings.** `npm run test:node` was red at
the start of this phase: `de` and `de-AT` carried a formal imperative ("Wählen Sie…") and the
off-glossary "Erziehungsberechtigte" for guardian, both from the previous phase's routing
caption and guardian refusal. The catalog uses `Betreuungsperson` and addresses the reader
informally; the strings now do too. The checks that found them are unchanged — the fix was the
copy, not the rule.

**Verified in the browser, per locale and per state.** `fa-IR` at `AUTH_ENABLED=false`: the
install sentence, the declaration with the age interpolated, the disclaimer, the version line
and the accept button all in Persian with `dir="rtl"`, and the install sentence rather than the
account sentence. `en` in the account deployment: the account sentence plus "Sign out". The
corrupt-store refusal in Persian. The German strings are pinned by the catalog-quality tests
rather than by a browser run, which is a narrower claim and stated as such.

## 11.14 Phase 4.13.1 — key presence was not translation, on the page a learner starts from

The Persian catalog carried every key the learning hub asked for, and the hub still rendered in
two languages. Nineteen of the 24 strings in `components/learning/surfaces.ts` were *English
copies* in `fa-IR`: the surface descriptions ("Learn through a living mastery map", "Your question
bank, mistakes and daily reviews.", "Read your materials with a tutor by your side."), the four
introductions, and most of the twelve highlights. Parity passed because parity asks whether a key
is present, not whether it says anything different from English.

The comparison that found it is the one worth repeating: for each locale, count keys whose value is
byte-identical to `en`. `de`, `de-AT`, `pl`, `uk` and `zh` scored 0 of 24 — real translations —
while `fa-IR` scored 19. That ratio is what makes an untranslated catalog visible without reading
Persian; a single locale cannot be judged that way, but a set of locales can.

All 19 are now Persian. Verified in the browser, not in the catalog: the hub in `fa-IR` renders
`مسیر تسلط / با یک نقشهٔ زندهٔ تسلط یاد بگیرید` and `تمرین / بانک پرسش‌های شما، اشتباه‌ها و مرورهای روزانه.`
with `dir="rtl"`, and the reading library reports progress as `33٪ خوانده‌شده` while `de` reports
`33 % gelesen` (with the German space before the percent sign) and `en` reports `33% read` — one
key `{{percent}}% read`, three correct presentations, no new catalog entries.

Still English inside the Persian reading library and not fixed here: the plural labels
`1 material`, `3 pages`, `PDF · 3 pages`. Those belong to the plural-form surface rather than to
the learning hub, and they need Persian plural rules rather than a sentence translation. Recorded
so the next localization pass starts from a true count.
