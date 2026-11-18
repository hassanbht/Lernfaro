# Phase 4.54 — Lernfaro Brand Migration, License Compatibility & Owner Acceptance Preparation

**Product:** Lernfaro (previously branded SmartTutor)
**Phase:** 4.54
**Date:** 2026-11-11
**Status:** Internal engineering rebrand complete and locally verified. Public
commercial launch remains blocked by trademark clearance and owner acceptance.

Status vocabulary used below: **Implemented**, **Locally verified**,
**Browser verified**, **Externally verified**, **Owner verified**, **NOT VERIFIED**.

---

## 1. Repository baseline (fresh, this phase)

| Item | Value |
|------|-------|
| Repository root | `D:/Project/DeepTutor-Product` |
| Branch | `feat/phase-4.19-visual-tutor-foundation` (unchanged) |
| HEAD | `159ca107d29c826783a3c9a8a64b9862471c1bdf` (unchanged) |
| `origin` | `git@github-personal:hassanbht/SmartTutor.git` (fetch + push, untouched) |
| `upstream` | fetch `https://github.com/HKUDS/DeepTutor.git`; push `https://invalid.invalid/DO-NOT-PUSH.git` |
| Worktree at start | 101 modified, 724 untracked (`--untracked-files=all`), **0 staged** |
| Worktree at end | 100 modified, 726 untracked, total 826 entries, **0 staged**, **0 committed**, **0 pushed** |
| `git diff --cached` | empty |

No `git reset`, `clean`, restore, checkout, add, commit, merge, rebase or push
was executed. All pre-existing modified and untracked files were preserved.

## 2. Occurrence inventory (before any change)

`SmartTutor` was classified explicitly before editing. A blind global
replacement was **not** used.

| Category | Where | Action |
|----------|-------|--------|
| Customer-facing product brand | 29 web files (app, components, features, lib, tests) and all 5 locales — 138 matches | Replaced with `Lernfaro` |
| Signed license claim | `deeptutor/license/models.py` `PRODUCT` | **Frozen**, not renamed |
| Internal compatibility identifiers | `deeptutor/` package, `DEEPTUTOR_*`, `dt_*`, storage paths, API routes | Untouched |
| Historical reports | `docs-for-user/PHASE_4_45`–`4_53`, `SMARTTUTOR_*` | Untouched, verified present |
| Upstream attribution | `LICENSE`, `THIRD_PARTY_NOTICES.md`, About page, `UPSTREAM_*.md` | Preserved |
| Developer-only references | `AGENTS.md`, `.claude/skills/...SKILL.md`, CI workflow display name | Updated to Lernfaro (fork origin kept) |
| Test-only / fixture names | `tests/license/*` docstrings, backup temp filename | Updated (no assertion depended on the old name; none weakened) |
| Owner tooling env vars | `SMARTTUTOR_LICENSE_PRIVATE_KEY(_FILE)` | Kept as compatibility fallback |

## 3. Canonical Lernfaro product identity

The Phase 4.51 centralized mechanism was reused and extended — no new
multi-brand/white-label system was built.

`web/lib/productIdentity.ts` now declares:

| Field | Value |
|-------|-------|
| `displayName` | `Lernfaro` |
| `subtitle` | `AI-Powered Personalized Learning Platform` |
| `applicationTitle` | `Lernfaro` |
| `description` | `AI-Powered Personalized Learning Platform` |
| `titleSuffix` | `Lernfaro` |
| `logoSrc` | `/brand/lernfaro-logo.svg` |
| `wordmarkSrc` | `/brand/lernfaro-wordmark.svg` |
| `faviconSrc` | `/brand/favicon.svg` |
| `upstreamAttribution` | `Based on DeepTutor (HKUDS).` |
| `upstreamUrl` | `https://github.com/HKUDS/DeepTutor` |
| `licenseName` | `Apache-2.0` |
| `supportUrl` / `supportEmail` | `null` (no invented contact details) |

The provisional tagline `Lernen. Verstehen. Weiterkommen.` is deliberately not
hardcoded as an identifier: it does not appear in the identity module, metadata,
manifest or any license value.

**Implemented / Locally verified.**

## 4. Customer-facing UI and metadata changes

- Login and register pages already consumed `PRODUCT_IDENTITY.displayName`; they
  now render *Lernfaro*.
- Sidebar (modern + classic), mobile app header and workspace glyph reference the
  Lernfaro logo; `alt`/`aria-label` read *Lernfaro*.
- Sidebar and mobile header use the new Lernfaro wordmark instead of the previous
  raster wordmark.
- Setup Wizard, License page, Admin > Users, About/Legal, Memory, Knowledge,
  Chat (attachment status, subagent transcript, consultation, answer mode),
  Registry/Modules/Document-parsing settings, chat trace fallback and the
  session loading view all read *Lernfaro*.
- `web/app/layout.tsx`: title template, `applicationName`, description, Open
  Graph and Twitter metadata, and favicon/apple icons all derive from
  `PRODUCT_IDENTITY`.
- `web/app/manifest.ts` (new): web app manifest with `name`/`short_name`/
  `description`/icons from the identity.

**Implemented; typecheck + build verified.** Browser-visible confirmation:
**NOT VERIFIED** (live gate not executed — see §13).

## 5. Assets

| Asset | Change |
|-------|--------|
| `web/public/brand/lernfaro-logo.svg` | New. Reuses the existing *independent* book+spark symbol (the Phase 4.51 symbol did not encode the wordmark), `aria-label="Lernfaro"` |
| `web/public/brand/lernfaro-wordmark.svg` | New. Symbol + Lernfaro wordmark |
| `web/public/brand/favicon.svg` | Content updated, stable URL kept |
| `web/public/brand/smarttutor-logo.svg` | Kept as a compatibility alias of the same Lernfaro symbol (path preserved, no stale name in its content) |

No upstream DeepTutor logo was copied, and no animation or heavy component was
added.

## 6. Locale changes

All five maintained locales were updated in place; no key was added or removed.

| Locale | Keys | Brand token | RTL |
|--------|------|-------------|-----|
| `en` | 7026 | `Lernfaro` | n/a |
| `de` | 6906 | `Lernfaro` | n/a |
| `de-AT` | 6752 | `Lernfaro` | n/a |
| `fa-IR` | 6656 | `Lernfaro` (Latin script kept inside Persian text) | RTL preserved |
| `zh` | 6949 | `Lernfaro` | n/a |

Two German strings used the genitive "Lernfaros"; they were reworded to keep the
canonical token exact. Pre-existing locale key-count differences are unchanged
and were not "fixed" in this phase.

## 7. Technical identifiers intentionally preserved

`deeptutor` package and source directory, `deeptutor` CLI, `DEEPTUTOR_*`
environment variables, `DEEPTUTOR_HOME`, `dt_token` and other cookie/session
identifiers, API paths, database tables and migration identifiers, `data/system`
/ `data/user` / `data/users` / `data/knowledge_bases` / `data/memory` /
`data/partners` paths, `model_catalog.json`, browser settings keys, installation
identifier, provider configuration storage, and license storage structure.

## 8. Existing license compatibility — mechanism

The signed `product` claim is a cryptographic surface, not branding. It is
therefore **frozen**:

```python
PRODUCT = "SmartTutor"            # canonical signed value, never changed
PRODUCT_DISPLAY_NAME = "Lernfaro" # display only, never signed
PRODUCT_ALIASES = frozenset({"SmartTutor", "Lernfaro"})  # verifier accepts both
```

`build_claims` still writes `PRODUCT`, so pre- and post-migration artifacts are
byte-identical in their signed claims. `LicenseClaims.__post_init__` accepts the
alias set, so a future issuer may move to the display identity without a schema
bump; any other product value is rejected. Canonical serialization, `kid`
handling, Ed25519 keys and rotation are unchanged.

## 9. License verification results

`tests/license/test_brand_license_compatibility.py` (new, 13 nodes) proves:

1. A pre-migration artifact — built from a literal Phase 4.49 claim record
   (`product: "SmartTutor"`) and signed outside `build_claims` — verifies and
   activates. **PASS**
2. A newly issued license verifies under Lernfaro branding and its signed claim
   is unchanged. **PASS**
3. A signed artifact claiming `Lernfaro` verifies additively. **PASS**
4. A license for another product is rejected (`LicenseValidationError`). **PASS**
5. Tampered claims are rejected. **PASS**
6. Unknown `kid` is rejected. **PASS**
7. Installation mismatch is rejected and cannot be activated. **PASS**
8. Expiration, grace and entitlement behavior is unchanged. **PASS**
9. Replacement and renewal work; an invalid replacement never destroys a valid
   license. **PASS**
10. Key rotation preserves the original `kid`. **PASS**
11. Verification does not rewrite the installed artifact bytes. **PASS**

Observed pre-existing behavior retained (not changed in this phase): an expired
license inside its grace window reports `expired_grace_period` but
`feature_entitled()` still returns `False`, because `grants()` remains time-gated.

No production signing key and no customer production license were created.

## 10. Backend and provider compatibility

Provider/model resolution (`deeptutor/learning/generation_provider.py`),
`model_catalog.json`, provider adapters, error mapping, auth cookies and the
account store were not renamed or restructured. Only docstrings changed. No
provider was activated and no credential was added.

## 11. Isolated seat-count integration test

`tests/license/test_seat_count_integration.py` (new, 5 nodes) uses a temporary
`data/system` tree, real accounts written through the canonical identity store,
and the **real** `count_seats()` (no mock):

- count reads real accounts (**PASS**),
- below / at / above the ceiling: seat available → `seat_limit_reached` → creation
  refused and store unchanged (**PASS**),
- disabling an account frees a seat; re-enabling consumes it (**PASS**),
- 6 concurrent creations against `max_users=1`: exactly 1 success, 5
  `SeatLimitReached`, count stays 1 (**PASS**),
- no license → no seat limit (**PASS**).

**Defect found and fixed:** `services.auth.add_user` holds
`identity._USERS_WRITE_LOCK` and then calls `save_user`, which re-acquires the
same lock. With a non-reentrant `threading.Lock` this **deadlocked**, so account
creation with seat enforcement never returned. The lock is now
`threading.RLock()` (one-line change, comment added); the concurrency test above
covers the regression. This is the only behavioral code change outside the
rebrand.

## 12. Brand regression results

`tests/brand/test_brand_regression.py` was rewritten for the new invariant
(27 nodes, **27 passed**). It asserts:

- no customer-facing file presents the pre-migration brand as the current name,
- the canonical spelling only (`Lernfaro`), no camel-case/spaced/hyphenated/
  plural variants,
- product identity, browser metadata, PWA manifest, 9 required surfaces, brand
  assets and About/Legal notices,
- every maintained locale,
- the frozen-and-separate license machine identity,
- the 12 required Lernfaro documents exist and are brand-consistent,
- the 6 historical documents are still present **and still contain the old
  brand** (proving they were not rewritten),
- no customer-facing code references the old asset path.

Allowlists are explicit (historical reports, upstream attribution, technical
identifiers, frozen license claim, owner-tooling env vars, developer config).
The test does **not** reject every `DeepTutor` occurrence and does not scan the
whole repository blindly.

## 13. Browser acceptance

| Item | Status |
|------|--------|
| `bash scripts/e2e/run_live_acceptance.sh --all` | **NOT VERIFIED — not executed in this session** |
| 7 mandatory suites / 52 baseline tests | **NOT VERIFIED** |
| Desktop + mobile screenshots (Login, Dashboard, Setup, License, Provider, Course Factory, Practice, Visual Tutor, About) | **NOT VERIFIED** |
| en / de / de-AT / fa-IR RTL / zh visual pass | **NOT VERIFIED** |

No browser result is claimed. The rebrand is verified statically (regression
tests, typecheck, lint, production build) but **not visually**.

## 14. Backend, frontend and Course Factory results

| Check | Command | Result |
|-------|---------|--------|
| License suite | `pytest tests/license` | 94 nodes collected |
| Brand suite | `pytest tests/brand` | 27 passed |
| E2E fixture suite | `pytest tests/e2e_fixtures` | 35 collected |
| Unique nodes (license + brand + e2e_fixtures) | combined single run | **156 passed**, exit 0 |
| Fresh full learning suite (~1,476) | not re-run | **NOT VERIFIED** (historical figure not reused) |
| Typecheck | `npm run typecheck` (in `web/`) | PASS (exit 0) |
| Lint | `npm run lint` | PASS (exit 0, **0 errors**, 56 warnings) |
| Production build | `npm run build` | PASS (exit 0, compiled in 52 s) |
| Course evaluation | `python -m deeptutor.learning.drafting_eval course --out .tmp-454-eval/course` | **9/9 passed**, `automated_gate: pass`, no real AI calls |

Lint warnings reported (not suppressed, not weakened): 56 pre-existing
`i18n/no-literal-ui-text`, `no-img-element`, hook-dependency and
unused-eslint-disable warnings. The rebrand added no new rule suppression; the
new `alt`/`aria-label` strings are literal brand names and appear in that count
as they did before the change.

## 15. Trademark preliminary research

Method and limits: automated web search plus attempts against registry
front-ends from this environment.

| Date | Database | Query | Result |
|------|----------|-------|--------|
| 2026-11-11 | Web index | `Lernfaro trademark`, `Lernfaro Marke Register`, `"Lernfaro" Software Bildung` | No exact `Lernfaro` mark record surfaced. **Absence of a hit is not evidence of availability.** |
| 2026-11-11 | SeeIP (Austrian Patent Office, `seeip.patentamt.at/markesuche`) | `Lernfaro`, `Lern Faro`, `Lern-Faro` | **NOT VERIFIED** — interactive register not queryable from this environment; no result recorded |
| 2026-11-11 | DPMAregister | national DE + EU/IR with effect in DE | **NOT VERIFIED** — interactive register |
| 2026-11-11 | EUIPO eSearch / TMview | exact, spaced, hyphenated, phonetic, similar | **NOT VERIFIED** — interactive register |
| 2026-11-11 | WIPO Global Brand Database / Madrid Monitor | international registrations | **NOT VERIFIED** — interactive register |

No record could be independently verified, so no mark number, owner, status or
class list is reported. Classes 9, 41 and 42 remain the candidates for the
intended offering, pending professional review.

**Recommendation:** obtain professional Austrian/EU trademark similarity
clearance before public commercial launch. No trademark was filed, no fee paid,
no mark owner contacted, and no clearance is claimed.

## 16. Domain research

Checked 2026-11-11 with RDAP (authoritative registry protocol) and DNS.

| Domain | Evidence | Finding |
|--------|----------|---------|
| `lernfaro.com` | Verisign RDAP → HTTP 404; DNS → NXDOMAIN | No registry record found (supports "not registered"; not a purchase quote) |
| `lernfaro.at` | No RDAP service for `.at`; DNS → NXDOMAIN | **NOT VERIFIED** |
| `lernfaro.eu` | No RDAP service for `.eu`; DNS → NXDOMAIN | **NOT VERIFIED** |
| `lernfaro.de` | DNS resolves (Cloudflare nameservers: `dilbert.ns.cloudflare.com`, `joan.ns.cloudflare.com`) | **Registered / in use** |

No domain was purchased or registered. No availability claim is made for `.at`,
`.eu` or `.com`; `.de` is demonstrably taken.

## 17. Apache and third-party attribution

- `LICENSE` (Apache License 2.0) and `THIRD_PARTY_NOTICES.md` are untouched.
- Upstream provenance is preserved in `productIdentity.ts`, the About page and
  the new customer documents: "Lernfaro is an independently branded educational
  software product derived from HKUDS/DeepTutor… not affiliated with or endorsed
  by HKUDS or The University of Hong Kong."
- The About page keeps the Apache-2.0 link and the upstream attribution line.
- No upstream trademark or logo is used as Lernfaro branding.
- No upstream copyright notice was removed and no proprietary license replaced
  the upstream license.

## 18. Owner acceptance pack

`docs-for-user/LERNFARO_OWNER_ACCEPTANCE_PACK.md` — 17 numbered owner steps
(install, provision, activate, local/OpenAI/Anthropic providers, purpose models,
Course Factory outline/lesson, practice drafting, evidence + invalid citation,
4 languages, Adaptive Learning, Visual Tutor, seats/entitlements, customer-owned
credentials, backup/restore) plus a deferred model-quality matrix. **Every field
is `NOT TESTED`.** No owner acceptance was performed and no model quality was
scored on the owner's behalf.

## 19. Release readiness checklist

`docs-for-user/LERNFARO_RELEASE_READINESS_CHECKLIST.md` — uses only `PASS`,
`FAIL`, `NOT VERIFIED`, `BLOCKED BY OWNER DECISION`, `NOT APPLICABLE`, and tracks
brand, license, backend, frontend, browser E2E, providers, security,
backup/restore, deployment, trademark, domain, hosted CI, Node 22, Ubuntu,
owner model testing and commercial approval separately.

## 20. Remaining blockers

| Blocker | Owner | Status |
|---------|-------|--------|
| Trademark similarity clearance (AT/EU) | Product owner + counsel | **NOT VERIFIED** — blocks public launch |
| Domain strategy (`.de` taken; others unconfirmed) | Product owner | **NOT VERIFIED** |
| Canonical browser gate (7 suites) | Engineering | **NOT VERIFIED** — not run this session |
| Full learning suite re-run | Engineering | **NOT VERIFIED** |
| Ubuntu 24.04 target deployment | Engineering/owner | **NOT VERIFIED** |
| Node 22 LTS (local Node is v24.13.1) | Engineering | **NOT VERIFIED** |
| Hosted GitHub Actions | Engineering | **NOT VERIFIED** — not executed |
| Owner acceptance (17 steps) and model testing | Product owner | **BLOCKED BY OWNER DECISION** |

## 21. Files changed in this phase

**Added (phase-owned):**

- `web/app/manifest.ts`
- `web/public/brand/lernfaro-logo.svg`
- `web/public/brand/lernfaro-wordmark.svg`
- `tests/license/test_brand_license_compatibility.py`
- `tests/license/test_seat_count_integration.py`
- `docs-for-user/LERNFARO_PRODUCT_OVERVIEW.md`
- `docs-for-user/LERNFARO_INSTALLATION_GUIDE.md`
- `docs-for-user/LERNFARO_SELF_HOSTED_DEPLOYMENT_GUIDE.md`
- `docs-for-user/LERNFARO_DEDICATED_DEPLOYMENT_GUIDE.md`
- `docs-for-user/LERNFARO_FIRST_RUN_SETUP_GUIDE.md`
- `docs-for-user/LERNFARO_LICENSE_ACTIVATION_GUIDE.md`
- `docs-for-user/LERNFARO_ADMINISTRATOR_GUIDE.md`
- `docs-for-user/LERNFARO_PROVIDER_MODEL_CONFIGURATION_GUIDE.md`
- `docs-for-user/LERNFARO_BACKUP_RESTORE_GUIDE.md`
- `docs-for-user/LERNFARO_OWNER_ACCEPTANCE_PACK.md`
- `docs-for-user/LERNFARO_RELEASE_READINESS_CHECKLIST.md`
- `docs-for-user/PHASE_4_54_LERNFARO_BRAND_MIGRATION_REPORT.md`

**Modified by this phase:**

- Identity/metadata: `web/lib/productIdentity.ts`, `web/app/layout.tsx`
- Brand assets: `web/public/brand/favicon.svg`, `web/public/brand/smarttutor-logo.svg` (compat alias)
- UI surfaces (12): `web/app/(admin)/admin/users/page.tsx`,
  `web/app/(auth)/login/page.tsx`, `web/app/(auth)/register/page.tsx`,
  `web/components/layout/AppShell.tsx`, `web/components/sidebar/SidebarShell.tsx`,
  `web/components/sidebar/WorkspaceMenu.tsx`,
  `web/features/ui-layout/classic/ClassicSidebarShell.tsx`,
  `web/features/settings/sections/AboutSettingsSection.tsx`,
  `web/features/settings/sections/LicenseSettingsSection.tsx`,
  `web/features/settings/sections/SetupWizardSection.tsx`,
  `web/components/chat/home/SessionLoadingView.tsx`,
  `web/features/chat/components/ChatWorkspace.tsx`
- Chat/learning copy (8): `AttachmentProcessingStatus`, `AnswerModeMenu`,
  `SubagentRunTranscript`, `ConsultationTabBody`, `MemoryHub`,
  `ConnectKiwixModal`, `KbKiwixArticlesSection`, `TracePresentation`,
  `RegistryControls`, `ModulesPanel`, `DocumentParsingSettingsSection`,
  `CalendarRail` (as reported in §2)
- Locales: `web/locales/{en,de,de-AT,fa-IR,zh}/app.json`
- Web tests: `web/tests/attachment-processing-status.spec.tsx`,
  `web/tests/chat-streaming-status.spec.tsx`,
  `web/tests/e2e-live/onboarding.live.ts`
- Backend: `deeptutor/license/models.py` (frozen claim + aliases + docstrings),
  `deeptutor/license/{__init__,bootstrap,paths,profiles,provisioning,service}.py`
  (docstrings/labels), `deeptutor/learning/generation_provider.py` (docstrings),
  `deeptutor/multi_user/identity.py` (**reentrant users lock — deadlock fix**)
- Tooling/tests: `scripts/issue_license.py` (brand copy + dual env-var support),
  `tests/license/{conftest,test_onboarding_journey,test_backup_restore}.py`
  (docstrings/fixture name), `tests/e2e_fixtures/journey_fixture.py` (comment),
  `.github/workflows/smarttutor-learning-journey.yml` (display name only; file
  name kept), `AGENTS.md`, `.claude/skills/deeptutor-upstream-maintainer/SKILL.md`

**Exact end-state worktree:** 100 modified, 726 untracked (826 entries), 0 staged,
0 committed, 0 pushed, HEAD `159ca107d`, branch unchanged. No file was deleted or
reverted; every pre-existing modified and untracked path is still present, plus
the phase-owned additions listed above.

## 22. Explicit non-goals honored

No package rename, no database/migration/env/cookie/path rename, no license
schema change, no invalidation of previous licenses, no upstream attribution
removal, no historical report rewrite, no domain purchase, no trademark filing,
no legal clearance claim, no real cloud provider activation, no real API
credentials, no model download/benchmark, no server purchase, no new learning
capability, no avatar/voice/video/classroom feature, no shared SaaS, and nothing
staged, committed or pushed.
