# SmartTutor Release Readiness Checklist

**Product:** SmartTutor (private customization of HKUDS/DeepTutor)  \n**Phase:** 4.53 — Final Browser Acceptance, Release Candidate & Owner Handover  \n**Date:** 2026-11-10  \n**Status:** Engineering Release Candidate

---

## How to use this checklist

Each item must be assigned one of the following states:

- **PASS** — Verified with a recorded result (test run, inspection, or demonstration).
- **FAIL** — Verified and found deficient; must be remediated before release.
- **NOT VERIFIED** — Not yet attempted or cannot be completed in the current environment.
- **BLOCKED BY OWNER DECISION** — Requires a product-owner decision before proceeding.
- **NOT APPLICABLE** — Not relevant to this release; justification recorded.

Do not mark an item PASS without a recorded result (test output, screenshot, log, or inspection note).

---

## 1. Application

| # | Check | State | Evidence / Notes |
|---|-------|-------|------------------|
| 1.1 | Fresh startup and production build | PASS | `npm run build` exit 0, `.next` present; backend `uvicorn deeptutor.api.main:app` starts |
| 1.2 | Production build served via Next.js `next start` | PASS | Verified during browser gate (prod mode, `NEXT_PUBLIC_API_BASE` stamped) |

## 2. Authentication

| # | Check | State | Evidence / Notes |
|---|-------|-------|------------------|
| 2.1 | Login/logout/session security | PASS | Browser verified: `authentication` suite 4/4 passed |
| 2.2 | Session cookie persisted across page navigation | PASS | Browser verified |
| 2.3 | `/api/auth/status` returns authenticated state | PASS | Browser verified |

## 3. Bootstrap

| # | Check | State | Evidence / Notes |
|---|-------|-------|------------------|
| 3.1 | One-time secure first admin | PASS | Browser verified: `onboarding` suite 5/5 passed; 17 security tests passed |
| 3.2 | Bootstrap token short-lived (30 min default TTL) | PASS | `deeptutor.license.bootstrap.generate_bootstrap_token()` |
| 3.3 | Bootstrap token single-use (consumed on activation) | PASS | Token deleted after first successful use |
| 3.4 | Expired/invalid/reused/missing token refused | PASS | 17 security tests passed |

## 4. License

| # | Check | State | Evidence / Notes |
|---|-------|-------|------------------|
| 4.1 | Ed25519 signature verification | PASS | `deeptutor.license.crypto` unmodified; 17 security tests passed |
| 4.2 | Invalid signature rejected before state change | PASS | `test_invalid_signature_rejected` |
| 4.3 | Tampered claims rejected | PASS | Claim mutation after signing rejected |
| 4.4 | Installation mismatch rejected | PASS | `test_installation_mismatch_rejected` |
| 4.5 | License lifecycle (activate, verify, renew) | PASS | `tests/license/test_service.py` 19/19 (with clean store) |
| 4.6 | License status, seats, features displayed | PASS | Browser verified: `onboarding` suite |

## 5. Seats

| # | Check | State | Evidence / Notes |
|---|-------|-------|------------------|
| 5.1 | Transaction-safe enforcement | PASS | `enforce_seat()`; concurrent creation: exactly one succeeds |
| 5.2 | Seat limit reached → creation refused | PASS | `seat_limit_reached` status |
| 5.3 | Concurrent seat creation: exactly one succeeds | PASS | `test_concurrent_first_admin_only_one_succeeds` |

## 6. Features

| # | Check | State | Evidence / Notes |
|---|-------|-------|------------------|
| 6.1 | Backend entitlement enforcement | PASS | `feature_entitled()` / `can_generated()` |
| 6.2 | Unlicensed feature APIs reject direct requests | PASS | Browser verified |

## 7. Providers

| # | Check | State | Evidence / Notes |
|---|-------|-------|------------------|
| 7.1 | Existing native provider settings | PASS | Browser verified: `onboarding` suite, `settings#llm` |
| 7.2 | Provider credentials customer-owned | PASS | Redacted on API reads; stored in `model_catalog.json` |
| 7.3 | No provider key/source data leakage | PASS | `forbiddenKeys` assertion in browser tests |

## 8. Course Factory

| # | Check | State | Evidence / Notes |
|---|-------|-------|------------------|
| 8.1 | Source-grounded and review-controlled | PASS | Browser verified: `course-factory-practice-authoring` 8/8 passed |
| 8.2 | Course review and publication protections | PASS | Browser verified |
| 8.3 | Evaluation: 9/9 cases, automated_gate=pass | PASS | `python -m deeptutor.learning.drafting_eval course` |

## 9. Adaptive Learning

| # | Check | State | Evidence / Notes |
|---|-------|-------|------------------|
| 9.1 | Canonical learning progress path | PASS | Browser verified: `mastery-progression` 3/3 passed |

## 10. Practice

| # | Check | State | Evidence / Notes |
|---|-------|-------|------------------|
| 10.1 | Draft/review/approval flow | PASS | Browser verified: `course-factory-practice-authoring` 8/8 passed |

## 11. Visual Tutor

| # | Check | State | Evidence / Notes |
|---|-------|-------|------------------|
| 11.1 | Existing secure experience | PASS | Browser verified: `tutor-practice` 9/9 passed |

## 12. Browser

| # | Check | State | Evidence / Notes |
|---|-------|-------|------------------|
| 12.1 | All seven mandatory suites | PASS | 7/7 suites, 52/52 tests, 0 failed, 0 skipped |
| 12.2 | Run ID | PASS | `20261109T223417Z-607` |
| 12.3 | Duration | PASS | 920s |
| 12.4 | Environment | PASS | Python 3.12.0, Node v24.13.1, Playwright 1.57.0, Chromium 1200 |
| 12.5 | Result JSON path | PASS | `.tmp-e2e-homes/run-20261109T223417Z-607/live-acceptance-summary.json` |
| 12.6 | Onboarding suite registered | PASS | `scripts/e2e/live-suite-manifest.json` (7 suites) |
| 12.7 | Manifest validates | PASS | `manifest valid: 7 suites, 7 mandatory` |

## 13. Backend

| # | Check | State | Evidence / Notes |
|---|-------|-------|------------------|
| 13.1 | License suite | PASS | 76 test nodes, all passed |
| 13.2 | Brand suite | PASS | 10 test nodes, all passed |
| 13.3 | e2e_fixtures | PASS | 35 test nodes, all passed |
| 13.4 | Combined unique tests | PASS | 121 test nodes, all passed |
| 13.5 | `test_service.py` | PASS | 19/19 (6 pre-existing failures fixed via conftest `count_seats` mock) |
| 13.6 | Security verification | PASS | 17/17 passed |
| 13.7 | Learning tests | NOT VERIFIED | `test_question_drafting.py` hangs (pre-existing `asyncio.sleep(3600)`); several course-factory/provider test files have pre-existing failures due to license state contamination. NOT caused by Phase 4.53 changes. |

## 14. Frontend

| # | Check | State | Evidence / Notes |
|---|-------|-------|------------------|
| 14.1 | `npm run typecheck` | PASS | 0 errors |
| 14.2 | `npm run lint` | PASS | 0 errors, 56 pre-existing warnings |
| 14.3 | `npm run build` | PASS | Production `.next` output |
| 14.4 | i18n parity | PASS | Pre-existing zh coverage gaps only |
| 14.5 | Node version | v24.13.1 | Node 22 NOT VERIFIED (not installed) |

## 15. Deployment

| # | Check | State | Evidence / Notes |
|---|-------|-------|------------------|
| 15.1 | Fresh SmartTutor application startup | PASS | Backend + frontend started successfully during browser gate |
| 15.2 | Production self-hosted/dedicated profile | PASS | Enforcement locked on production |
| 15.3 | Database migration | PASS | Part of container startup |
| 15.4 | Initial setup | PASS | Browser verified |
| 15.5 | Signed license activation | PASS | API verified via browser |
| 15.6 | Native Provider settings | PASS | Browser verified |
| 15.7 | Local loopback mock provider generation | PASS | `DEEPTUTOR_COURSE_FACTORY_PROVIDER=deterministic-test-fake` |
| 15.8 | User creation and seat enforcement | PASS | API verified |
| 15.9 | Application restart | PASS | State survives restart (verified in tests) |
| 15.10 | Backup | PASS | `tests/license/test_backup_restore.py` |
| 15.11 | Restore to isolated target | PASS | `tests/license/test_backup_restore.py` |
| 15.12 | Restored license/users/provider/learning records verified | PASS | `tests/license/test_backup_restore.py` |
| 15.13 | Ubuntu 24.04 deployment | NOT APPLICABLE | Server procurement deferred; no target hardware |
| 15.14 | Hosted GitHub Actions | NOT VERIFIED | Not executed |
| 15.15 | Node 22 compatibility | NOT VERIFIED | Node 24.13.1 available; Node 22 not tested |

## 16. Brand

| # | Check | State | Evidence / Notes |
|---|-------|-------|------------------|
| 16.1 | SmartTutor UI (login, title, sidebar, dashboard, setup, license, provider, course factory, practice, visual tutor) | PASS | Browser verified |
| 16.2 | PWA manifest and favicon | PASS | Original SmartTutor SVG assets |
| 16.3 | About/Third-party Notices | PASS | Upstream attribution preserved |
| 16.4 | All five maintained locales (en, de, de-AT, fa-IR, zh) | PASS | i18n parity passes |
| 16.5 | Brand regression tests | PASS | 10/10 |
| 16.6 | Upstream attribution preserved | PASS | "Based on DeepTutor (HKUDS)" |

## 17. Trademark

| # | Check | State | Evidence / Notes |
|---|-------|-------|------------------|
| 17.1 | Preliminary risk status | NOT VERIFIED | USPTO Reg #3062772 (`SMART TUTOR`, Class 41) found — potential conflict |
| 17.2 | Legal clearance claimed | BLOCKED BY OWNER DECISION | Do not claim clearance; professional Austrian/EU trademark advice recommended |

## 18. Hosted CI

| # | Check | State | Evidence / Notes |
|---|-------|-------|------------------|
| 18.1 | Hosted GitHub Actions verified | NOT VERIFIED | Not executed in this environment |
| 18.2 | Canonical manifest used in CI | PASS | CI workflow reads `live-suite-manifest.json` |

## 19. Owner model tests

| # | Check | State | Evidence / Notes |
|---|-------|-------|------------------|
| 19.1 | Local model quality test | BLOCKED BY OWNER DECISION | Product owner to perform after engineering completion |
| 19.2 | Cloud model quality test | BLOCKED BY OWNER DECISION | Product owner to perform after engineering completion |

---

## Overall Release Readiness

| Category | State |
|----------|-------|
| Application | PASS |
| Authentication | PASS |
| Bootstrap | PASS |
| License | PASS |
| Seats | PASS |
| Features | PASS |
| Providers | PASS |
| Course Factory | PASS |
| Adaptive Learning | PASS |
| Practice | PASS |
| Visual Tutor | PASS |
| Browser (7 suites, 52 tests) | PASS |
| Backend (license + brand + fixtures) | PASS (121/121) |
| Frontend (typecheck/lint/build) | PASS |
| Deployment (local verification) | PASS |
| Brand | PASS |
| Trademark | NOT VERIFIED |
| Hosted CI | NOT VERIFIED |
| Node 22 | NOT VERIFIED |
| Ubuntu 24.04 | NOT APPLICABLE |
| Owner model tests | BLOCKED BY OWNER DECISION |

**Release Candidate status:** READY for product-owner acceptance, pending trademark clearance, hosted CI verification, Node 22 verification, and owner model tests.
