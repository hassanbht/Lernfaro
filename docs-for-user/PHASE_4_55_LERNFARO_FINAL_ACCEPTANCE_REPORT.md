# Phase 4.55 — Lernfaro Final Acceptance Report

**Date:** 2026-11-11
**Scope:** final visual + functional acceptance after the Phase 4.54 brand
migration, full unique backend regression, concurrency review, and owner
handover. **No new product features.**
**Machine:** Windows 11, Git Bash 5.3.15 (cygwin), Python 3.12.0, Node v24.13.1,
npm 11.8.0, Playwright 1.57.0 (`chromium-1200`).

**Result: engineering acceptance COMPLETE. Public launch NOT approved and NOT
legally cleared.**

---

## 1. Repository baseline

| Item | Value |
|---|---|
| Root | `D:\Project\DeepTutor-Product` |
| Branch | `feat/phase-4.19-visual-tutor-foundation` |
| HEAD | `159ca107d29c826783a3c9a8a64b9862471c1bdf` |
| `origin` | `git@github-personal:hassanbht/SmartTutor.git` |
| `upstream` | `HKUDS/DeepTutor` (fetch-only) |
| Working tree at start | 100 modified, 726 untracked, 0 staged |
| Working tree at end | 100 modified, 787 untracked, 0 staged (87 new evidence/artefact files) |
| Commits / staging / pushes | none |

Nothing was reset, cleaned, restored, staged, committed or pushed.

## 2. Phase 4.54 brand changes verified

`web/lib/productIdentity.ts` is the single source of truth
(`PRODUCT_DISPLAY_NAME = "Lernfaro"`, description
"AI-Powered Personalized Learning Platform"). Browser title, Open Graph,
Twitter metadata, PWA manifest, favicon and wordmark are identity-driven.
Verified in the browser, not only statically: **0 of 33 captured pages** contain
`SmartTutor`, and no page shows DeepTutor branding outside required attribution.

## 3. Legacy SmartTutor license compatibility

`PRODUCT = "SmartTutor"` remains the signed claim;
`PRODUCT_ALIASES = {"SmartTutor", "Lernfaro"}`. Covered by
`tests/license/test_brand_license_compatibility.py` (13 nodes) inside the full
run below: legacy artifacts verify and activate, tampered claims and unknown
`kid` are rejected, installation mismatch is rejected, expiry/grace/renewal and
entitlements are unchanged, `LERNFARO_*` issuers work with the `SMARTTUTOR_*`
fallback intact. No key, schema or canonical-signature change.

## 4. New Lernfaro alias

Accepted only through the documented alias list; an unrelated product claim is
rejected. No production key was created or installed.

## 5. Canonical browser gate

Runner: `bash scripts/e2e/run_live_acceptance.sh --all` (unmodified).

| Attempt | Run ID | Suites | Tests | Result |
|---|---|---|---|---|
| 1 | `20261111T174227Z-1890` | 6/7 | 51/52 | **exit 1** |
| 2 | `20261111T181503Z-376` | **7/7** | **52/52** | **exit 0** |

Attempt 1 failed on transport, not assertion: `onboarding` test "Enforcement mode
is controlled server-authoritatively" raised
`apiRequestContext.get: read ECONNRESET` on
`GET http://127.0.0.1:8331/api/settings/license/config`; the other four tests in
that suite passed, including the Lernfaro title assertion. Attempt 2 is a new
recorded run, not a retry of the same attempt.

Attempt 2 suite rows: authentication 4/4, tutor-practice 9/9,
source-to-course-adaptive 14/14, mastery-progression 3/3,
course-factory-practice-authoring 8/8, chat-practice 9/9, onboarding 5/5.
No missing Playwright reports; non-zero executed count; raw JSON at
`.tmp-e2e-homes/run-20261111T181503Z-376/live-acceptance-summary.json`.

## 6. Screenshots and visual evidence

Artifacts: `docs-for-user/e2e-evidence/phase-4-55/` — **33 PNGs** plus
`visual-audit.json`. Served by a prebuilt production frontend
(`next start`, port 3331) against the real FastAPI backend (port 8331) on an
isolated `DEEPTUTOR_HOME`; authenticated as a seeded admin.

Matrix: `en` desktop × 9 screens, `en` mobile 390×844 × 4 critical screens,
`de` / `de-AT` / `fa-IR` / `zh` desktop × 5 critical screens.

| Check | Result |
|---|---|
| Pages containing `SmartTutor` | 0 / 33 |
| Horizontal overflow | 0 / 33 |
| Broken images (incl. favicon) | 0 / 33 |
| Unhandled browser errors | 0 / 33 (final capture) |

Two real defects were found and fixed while capturing:

1. **Setup page crashed** ("This page couldn't load"): the page typed
   `GET /api/settings/license` — which returns `{"license": {...}}` — as the
   license itself, so `license.features.join(...)` threw. Fixed by unwrapping
   the envelope in `SetupWizardSection.tsx` and `LicenseSettingsSection.tsx`
   and guarding the join. Setup now renders the license card correctly
   (verified in the final screenshot).
2. **Persian/German/Chinese settings routes fall back to English**:
   `dir`/`lang` on Setup, License and Provider are `ltr`/`en` even with the
   language cookie set, while Login and Dashboard are correctly `rtl`/`fa-IR`.
   This is pre-existing i18n behavior, unrelated to branding, and was **not**
   changed in this phase. Consequence: Persian RTL is visually verified for
   Login and Dashboard only; Persian coverage of Setup/License/Provider is
   **NOT VERIFIED**. Recorded as item 5.12 in the checklist.

## 7. Backend regression (fresh, unique)

```
python -m pytest deeptutor/learning/tests tests/e2e_fixtures tests/license tests/brand -q
```

**1598 unique nodes — 1598 passed, 0 failed, 0 skipped, 2 warnings, 193.51 s,
exit 0.** The historical 1,476 count was not reused.

The first run of this command produced a large failure block (all
`DraftingUnavailable: The license was issued for a different installation`).
Root cause was test-environment leakage, not product code: the developer data
home holds license `ST-JOURNEY-002` bound to installation
`inst_0f403680a0944616b83ed235b5552710`, while `data/system/license/installation.json`
had been regenerated to `inst_b9a446892a52473791b01af0ecb4a841` by
`tests/license/test_security_verification.py`, which calls
`reset_installation_id()` without isolation. Learning drafting tests then
inherited an enforced, mismatched license.

Fixed by making both collections hermetic:

- `tests/license/conftest.py`: autouse fixture binding every test to the
  isolated license root (previously only tests that requested it were isolated).
- `deeptutor/learning/tests/conftest.py`: autouse fixture pointing the license
  store at an empty temporary tree (no license, no trusted keys, permissive
  default), so drafting tests no longer depend on whose machine they run on.

Re-running the full command gave the green result above; the previously failing
conformance test and the whole `tests/license` package pass (116 nodes verified
in isolation before the full run).

## 8. Resolution of backend failures

See §7. No assertion was weakened, no test skipped, no error swallowed; the
leak was removed at its source and both suites re-run in full.

## 9. RLock and seat concurrency

`deeptutor/multi_user/identity.py` keeps `_USERS_WRITE_LOCK` as
`threading.RLock()` and adds `users_store_lock()`: the thread RLock plus a
reentrancy depth guard and an OS advisory lock on `.users.json.lock`
(`msvcrt.locking` / `fcntl.flock`). `auth.add_user` holds it across
seat-check + write; all store writes use it; exceptions release it via context
manager exit.

Evidence: `tests/license/test_seat_cross_process.py` (new) spawns **6 real
subprocesses** against an isolated home with `max_users=2`; exactly the ceiling
is admitted and the persisted user count matches. `test_seat_count_integration.py`
covers below/at/above limit, disable/re-enable, and concurrent creation with a
real store.

## 10. Single-process vs multi-process

Supported model: **one backend process** by default
(`system.json` → `backend_workers`, default 1). `launcher.py` passes it to
uvicorn. `turn_coordination.backend_workers > 1` requires Redis coordination and
is refused otherwise, so production configuration cannot silently run
unsupported multi-worker mode.

Consequence: the seat ceiling is safe across *threads* in the one process and
across *processes sharing a local filesystem* thanks to the advisory lock. A
multi-process deployment without Redis coordination is unsupported; network
filesystems (NFS/SMB) are **NOT VERIFIED** because the advisory lock is only
proven on local volumes. No distributed lock service was introduced.

## 11. Frontend verification

Run in `web/` on Node v24.13.1 / npm 11.8.0.

| Command | Exit | Output |
|---|---|---|
| `npm run typecheck` | 0 | no errors |
| `npm run lint` | 0 | 0 errors, **56 warnings** (pre-existing, not suppressed) |
| `npm run build` | 0 | production build, all routes emitted |

## 12. Course Factory and practice evaluation

`python -m deeptutor.learning.drafting_eval course --out .tmp-455-eval/course`
→ `cases: 9, passed: 9, automated_gate: pass` (exit 0). Deterministic fixtures;
no external AI call was made and no model-quality claim is derived from this.
Practice drafting is covered by its own evaluation inside the backend suite.

## 13. Brand regression

`tests/brand/test_brand_regression.py` (27 nodes) plus the visual matrix: one
customer-facing name, canonical spelling, upstream attribution preserved,
historical reports untouched.

## 14. Provider configuration and credential privacy

Provider/model configuration is unchanged: DeepTutor native catalog and storage
keys untouched, no new framework, no credential handling change. No real
provider was called, no key was read, printed or captured; the capture used a
deterministic test license only.

## 15. Owner Acceptance Pack

`docs-for-user/LERNFARO_OWNER_ACCEPTANCE_PACK.md` — 21 required tests (A–E),
model-quality record table, credential-privacy rules. **Every owner field is
`NOT TESTED`**; no result was filled in on the owner's behalf.

## 16. Release Readiness Checklist

`docs-for-user/LERNFARO_RELEASE_READINESS_CHECKLIST.md`, statuses limited to
`PASS` / `FAIL` / `NOT VERIFIED` / `BLOCKED BY OWNER DECISION` /
`NOT APPLICABLE`.

## 17. Trademark and domain

Trademark clearance **NOT VERIFIED** — the Austrian, DPMA, EUIPO, TMview and
WIPO registers are not queryable from this environment; no filing, contact or
purchase was made. Domains: `lernfaro.de` is registered/in use; `lernfaro.com`,
`.at`, `.eu` are **NOT VERIFIED** (RDAP/DNS observations only, not availability
quotes). No domain is hardcoded in metadata. Professional Austrian/EU clearance
remains an owner prerequisite for public launch.

## 18. Hosted CI, Node 22, Ubuntu

**NOT VERIFIED.** No GitHub Actions run was executed; Node 22 LTS and Ubuntu
24.04 were not exercised (local Node is 24.13.1; no target server exists).

## 19. Remaining NOT VERIFIED / owner-blocked

- Persian/German/Chinese localization of Setup, License, Provider (English fallback).
- Human keyboard/screen-reader sign-off.
- Owner acceptance (21 tests), real Local/Cloud model quality, cost and latency.
- Trademark clearance, domain strategy, public launch approval.
- Ubuntu 24.04, Node 22 LTS, hosted CI.
- NFS/SMB user store.

One environment note for the owner: the development data home
(`data/system/license/`) still contains the `ST-JOURNEY-002` test license bound
to `inst_0f40…` while `installation.json` now reads `inst_b9a4…`, and config is
`enforced` / `production_self_hosted`. That mismatch predates the fix in §7 and
makes generation refuse in that home; re-activating the license or clearing the
test license resolves it. It is scratch data, not a shipping artifact, and was
deliberately left untouched.

## 20. Final Git state

| Item | Value |
|---|---|
| Modified tracked | 100 |
| Untracked | 787 |
| Staged | 0 |
| Commits / pushes | 0 |

Modified by this phase: `deeptutor/multi_user/identity.py`,
`deeptutor/services/auth.py`, `deeptutor/license/provisioning.py`,
`web/features/settings/sections/SetupWizardSection.tsx`,
`web/features/settings/sections/LicenseSettingsSection.tsx`,
`tests/license/conftest.py`, `deeptutor/learning/tests/conftest.py`,
`docs-for-user/LERNFARO_RELEASE_READINESS_CHECKLIST.md`.
Added: `tests/license/test_seat_cross_process.py`,
`docs-for-user/e2e-evidence/phase-4-55/*` (33 PNGs + `visual-audit.json`),
this report, and `.tmp-455-*` harness scripts/logs.

---

## Verification separation

- **Implemented:** envelope unwrap + guard in Setup/License settings, `users_store_lock()`, cross-process seat test, license/learning test isolation.
- **Locally verified:** 1598 backend tests, typecheck, lint, build, course evaluation 9/9.
- **Browser verified:** 7/7 gateway suites (52 tests, exit 0), 33 screenshots with 0 legacy brand, 0 overflow, 0 broken images, 0 console errors.
- **Isolated deployment verified:** single-process uvicorn + `next start` on loopback ports with an isolated home.
- **Externally verified:** nothing.
- **Owner verified:** nothing (`NOT TESTED`).
- **NOT VERIFIED:** trademark/domain clearance, Ubuntu 24.04, Node 22, hosted CI, NFS/SMB store, human accessibility sign-off, settings-route localization.

The product is **not** commercially launched and **not** legally cleared.
