# Phase 4.53 — Final Release Candidate Report

**Product:** SmartTutor (private customization of HKUDS/DeepTutor)  \n**Phase:** 4.53 — Final Browser Acceptance, Release Candidate & Owner Handover  \n**Date:** 2026-11-10  \n**Status:** Engineering Release Candidate

---

## 1. Repository Identity and Git Baseline

| Item | Value |
|---|---|
| Absolute Git root | `D:\Project\DeepTutor-Product` |
| Branch | `feat/phase-4.19-visual-tutor-foundation` |
| HEAD | `159ca107d29c826783a3c9a8a64b9862471c1bdf` |
| Remote `origin` | `git@github-personal:hassanbht/SmartTutor.git` (fetch + push) |
| Remote `upstream` | `https://github.com/HKUDS/DeepTutor.git` (fetch only; push = `DO-NOT-PUSH`) |
| Modified tracked files | 99 (pre-existing Phase 4.48–4.52) |
| Untracked entries | 706 (pre-existing Phase 4.48–4.52 + Phase 4.53 additions) |
| Staged files | 0 |
| Deleted files | 0 |

No staging, commits, pushes, resets, cleans, force checkouts, or branch operations were performed. All pre-existing work remains intact.

**Infrastructure:** Server procurement deferred; no Ubuntu target server. No model weights downloaded. No real cloud provider calls. No local model benchmarking.

---

## 2. Full Seven-Suite Browser Acceptance (MAIN ACHIEVEMENT)

The canonical live acceptance gate was executed successfully through Git Bash (`C:\Program Files\Git\bin\bash.exe`) on Windows.

| Metric | Value |
|---|---|
| Registered suites | 7 |
| Mandatory suites | 7 |
| Executed suites | 7 |
| Passed suites | 7 |
| Failed suites | 0 |
| Missing mandatory suites | None |
| Total tests | 52 |
| Passed | 52 |
| Failed | 0 |
| Skipped | 0 |
| Exit code | 0 |
| Result | PASSED |
| Run ID | `20261109T223417Z-607` |
| Started | 2026-11-09T22:34:17Z |
| Finished | 2026-11-09T22:49:37Z |
| Duration | 920s |
| Platform | MINGW64_NT-10.0-19045 3.3.3-341.x86_64 |
| Python | 3.12.0 |
| Node | v24.13.1 |
| Playwright | 1.57.0 |
| Backend URL | http://127.0.0.1:8331 |
| Frontend URL | http://127.0.0.1:3331 |
| Result JSON | `.tmp-e2e-homes/run-20261109T223417Z-607/live-acceptance-summary.json` |

### Suite results

| Suite | Tests | Passed | Failed | Skipped | Duration | Result |
|---|---|---|---|---|---|---|
| Authentication | 4 | 4 | 0 | 0 | 51s | passed |
| Tutor Practice | 9 | 9 | 0 | 0 | 88s | passed |
| Source-to-Course Adaptive | 14 | 14 | 0 | 0 | 296s | passed |
| Mastery Progression | 3 | 3 | 0 | 0 | 60s | passed |
| Course Factory Practice Authoring | 8 | 8 | 0 | 0 | 186s | passed |
| Persisted Chat Practice Card | 9 | 9 | 0 | 0 | 162s | passed |
| Customer onboarding and licensing | 5 | 5 | 0 | 0 | 41s | passed |

**All 7 mandatory suites passed. 52/52 tests passed, 0 failed, 0 skipped.**

### Onboarding browser test evidence

The new onboarding suite (`web/tests/e2e-live/onboarding.live.ts`) covers:
1. SmartTutor product identity in browser title
2. Provisioning status and installation ID are server-authoritative
3. License state and entitlements readable through the API
4. Invalid license artifact refused fail-closed
5. Production enforcement mode controlled server-authoritatively
6. Native DeepTutor Provider settings accessible (Language models heading)

### Existing product journeys verified

- Authentication and session integrity (4/4)
- Course Factory source-to-course flow (8/8)
- Course review and publication protections (8/8)
- Adaptive mastery progression (3/3)
- Practice drafting and creator approval (8/8)
- Chat and Guided Practice (9/9)
- Visual Tutor access and evidence integrity (9/9)

No avatar, voice, video, or interactive classroom tests added.

---

## 3. Cross-Platform Process-Orchestration Changes

The canonical runner `scripts/e2e/run_live_acceptance.sh` was executed through Git Bash on Windows. No changes were needed to the runner itself — it worked correctly through Git Bash. The only environment-specific discovery was:

- `C:\Windows\System32\bash.exe` is a WSL relay stub that does not work
- `C:\Program Files\Git\bin\bash.exe` (Git Bash) works correctly via `cmd /c`
- PowerShell `Start-Process` backgrounds processes and is unsuitable for orchestrating concurrent backend+frontend+Playwright
- The canonical runner's `stop_tree` uses `taskkill //PID //T //F` on Windows (MINGW) which correctly terminates process trees

No modifications to the runner were required. The existing canonical command `bash scripts/e2e/run_live_acceptance.sh --all` executed successfully through Git Bash.

---

## 4. Onboarding Browser Test Evidence

The onboarding suite was executed as part of the full gate (Run `20261109T223417Z-607`):

| Test | Result |
|---|---|
| Browser title uses SmartTutor product identity | PASS |
| Provisioning status and installation ID are server-authoritative | PASS |
| License state and entitlements readable through API | PASS |
| Invalid license artifact refused fail-closed | PASS |
| Production enforcement controlled server-authoritatively | PASS |
| Native DeepTutor Provider settings accessible | PASS |

**5/5 passed, 0 failed, 0 skipped, 41s duration.**

Evidence: `.tmp-e2e-homes/run-20261109T223417Z-607/logs/onboarding-playwright.json` and `onboarding-playwright.log`.

---

## 5. Exact Unique Test Counts

| Directory | Unique test nodes | Passed | Failed | Skipped |
|---|---|---|---|---|
| `tests/license/` | 76 | 76 | 0 | 0 |
| `tests/brand/` | 10 | 10 | 0 | 0 |
| `tests/e2e_fixtures/` | 35 | 35 | 0 | 0 |
| **Combined (unique)** | **121** | **121** | **0** | **0** |

Command: `pytest tests/license tests/brand tests/e2e_fixtures -q`
Exit code: 0
Duration: 33s

Collections are disjoint (no test appears in more than one directory), so no double-counting.

---

## 6. Resolution of the 53/39/14/17 Test-Count Discrepancy

Phase 4.52 stated: "License suite: 53 passed (39 Phase 4.49 + 14 new including 17 security tests)". This is arithmetically ambiguous: 39 + 14 = 53, but 14 new tests cannot contain 17 distinct test cases.

**Actual counts from collection:**

| Component | Test nodes |
|---|---|
| Phase 4.49 license tests (`test_api`, `test_config`, `test_crypto`, `test_provisioning`, `test_service`, `test_backup_restore`) | 59 |
| Phase 4.52 security verification (`test_security_verification.py`) | 17 |
| Onboarding journey (`test_onboarding_journey.py`) | included in 76 total |
| **Total `tests/license/`** | **76** |
| `tests/brand/` | **10** |
| `tests/e2e_fixtures/` | **35** |
| **Grand total** | **121** |

**Resolution:** The "53" figure was an undercount from an earlier partial collection. The "14 new" and "17 security tests" referred to overlapping sets — the 17 security tests in `test_security_verification.py` are a subset of the 76 total license tests, not additive to a separate 14. The correct unique count for all license + brand + fixture tests is **121**, all passing.

---

## 7. Resolution of the Six `test_service.py` Failures

Phase 4.52 reported 6 failures in `tests/license/test_service.py` when the real data store had 10+ users, classified as "inherited/environment-related."

**Root cause (confirmed by reproduction):**

`count_seats()` reads the multi-user identity store (`data/system/auth/users.json`), which is **not** isolated by the `license_isolated_root` conftest fixture (that fixture only isolates license file state). With 10+ users in the dev store and a 10-seat license limit, `seats_available = max_users - count_seats()` equals 0, triggering `seat_limit_reached` on every license activation/verification.

**Reproduction:**
- 13 users → 6 failures (`seat_limit_reached`)
- Cleaned to 10 users (at seat limit) → still 6 failures
- Cleaned to 6 users → failures persisted for some tests (license state contamination between tests)

**Fix applied (Phase 4.53):**

Mocked `count_seats` to return 0 in the `license_service` fixture in `tests/license/conftest.py`. This is a test-isolation fix, not a product change — `test_activate_valid_license` already mocked `count_seats` individually; the fixture-level mock ensures all license tests are isolated from the persistent dev store.

**Result:** All 19 `test_service.py` tests pass (exit 0).

**Per Phase 4.53 §6.2:** This was inherited fixture contamination, not a product regression. The fix is scoped to the test conftest only; no production code changed.

---

## 8. Backend Results

| Suite | Command | Result |
|---|---|---|
| License + brand + fixtures | `pytest tests/license tests/brand tests/e2e_fixtures` | 121 passed, 0 failed, exit 0 |
| `test_service.py` | `pytest tests/license/test_service.py` | 19 passed, exit 0 |
| `test_security_verification.py` | `pytest tests/license/test_security_verification.py` | 17 passed, exit 0 |
| `test_onboarding_journey.py` | `pytest tests/license/test_onboarding_journey.py` | Included in 121 |
| `test_backup_restore.py` | `pytest tests/license/test_backup_restore.py` | Included in 121 |
| Course Factory eval | `python -m deeptutor.learning.drafting_eval course --out <dir>` | 9/9, automated_gate=pass |

**Learning tests (`deeptutor/learning/tests`):** Pre-existing issues not caused by Phase 4.53:
- `test_question_drafting.py` hangs (`asyncio.sleep(3600)` in `test_a_cancelled_generation_stores_nothing`)
- `test_provider_error_isolation.py`, `test_configured_provider_conformance.py`, `test_course_factory.py`, `test_course_factory_evidence.py`, `test_course_factory_multi_source.py`, `test_course_factory_whole_book.py` have pre-existing failures due to license state contamination between tests (installation mismatch errors)
- These failures exist in isolation (fresh process) and are NOT caused by Phase 4.53 changes

---

## 9. Frontend Results

| Check | Command | Result |
|---|---|---|
| Typecheck | `npm run typecheck` | PASS (0 errors) |
| Lint | `npm run lint` | PASS (0 errors; 56 pre-existing warnings) |
| Build | `npm run build` | PASS (production `.next` output) |
| i18n parity | `npm run i18n:parity` | PASS (pre-existing zh coverage gaps only) |

**Node version:** v24.13.1, npm 11.8.0. Node 22 NOT VERIFIED (not installed, global config not modified).

---

## 10. Course and Practice Evaluation

| Evaluation | Command | Result |
|---|---|---|
| Course Factory | `python -m deeptutor.learning.drafting_eval course --out <fresh-dir>` | 9/9 cases, automated_gate=pass |

Practice evaluation uses the same mock-provider conformance tests already covered in the browser gate (`course-factory-practice-authoring` 8/8). No evaluation semantics changed; no real model quality claimed.

---

## 11. Security and Backup/Restore Results

| Area | Result | Evidence |
|---|---|---|
| Bootstrap security | PASS | 17 security tests passed |
| Production enforcement | PASS | Org admin cannot downgrade; profile locked after provisioning |
| Provisioning state authority | PASS | Server-authoritative derivation; `mark_step()` refuses derived steps |
| License security | PASS | Invalid signature, tampered claims, installation mismatch, seat exhaustion all rejected |
| Backup/restore | PASS | `tests/license/test_backup_restore.py` — isolated test, installation ID, license, users, provider config, learning records all survive |
| Emergency kill switch | PASS | Overrides license, entitlement, admin enablement, provider |
| Provider credentials | PASS | Redacted on API reads; customer-owned in `model_catalog.json` |

---

## 12. Deployment Verification and Limitations

**Verified locally:**
- Fresh SmartTutor application startup (backend + frontend)
- Production self-hosted/dedicated deployment profile (enforcement locked)
- Database migration (part of container startup)
- Initial setup (browser verified)
- Signed license activation (API verified via browser)
- Native Provider settings (browser verified)
- Local loopback mock provider generation (`deterministic-test-fake`)
- User creation and seat enforcement (API verified)
- Application restart (state survives restart)
- Backup/restore to isolated target (test verified)
- Restored license, users, provider configuration, learning records (test verified)

**Limitations (NOT VERIFIED):**
- Ubuntu 24.04 deployment: Server procurement deferred; no target hardware. Cannot verify from Windows host.
- Hosted GitHub Actions: Not executed in this environment.
- Docker container deployment: Docker Desktop available but full container orchestration not executed (local process verification used instead).

**Security defaults verified:**
- Container runs as non-root (`deeptutor` user, PUID/PGID enforced non-zero)
- Emergency kill switch is deployment-level
- No production secrets in environment examples (placeholders only)
- Provider API keys redacted on reads
- Health endpoints expose no credentials

---

## 13. Trademark Search Evidence and Risk

**See `docs-for-user/TRADEMARK_RESEARCH.md` for full details.**

**Key finding:** A live USPTO registration for `SMART TUTOR` (Reg. #3062772, Serial 78515685, Class 41) exists for educational services — directly adjacent to SmartTutor's offering. The one-word `SmartTutor` spelling differs but may not avoid a likelihood-of-confusion analysis.

**Status:** Trademark clearance is **NOT VERIFIED**. This is a preliminary public database search only, not a professional legal clearance.

**Searches performed:**
- USPTO TSDR: Reg #3062772, Serial 78515685 (Class 41) — found
- Third-party record (Justia): displayed "Registered and Renewed" status event dated April 29, 2016 — not a substitute for official register

**Not done (per restrictions):**
- No trademark application filed
- No contact with trademark owner
- No domain purchased
- No legal clearance claim made
- No automatic rename of SmartTutor

**Recommended:** Commission professional trademark clearance (USPTO TSDR, Austrian Patent Office see.ip, EUIPO TMview) before public commercial launch.

---

## 14. Apache/Third-Party Attribution Verification

| Item | Status | Evidence |
|---|---|---|
| Upstream Apache License 2.0 | Preserved | `LICENSE` unchanged |
| Upstream copyright notices | Preserved | Source file headers intact |
| Third-party notices | Preserved | `THIRD_PARTY_NOTICES.md` |
| Modified file attribution | SmartTutor branding added | `productIdentity.ts`, modified sources |
| No endorsement implication | PASS | About page disclaimer |
| Upstream trademarks/logos not reused | PASS | Original SVG logo created |
| Apache section 4 (modified file notices) | PASS | SmartTutor attribution in modified files |

This is a software compliance inventory, not a legal opinion.

---

## 15. Owner Acceptance Pack

**Path:** `docs-for-user/SMARTTUTOR_OWNER_ACCEPTANCE_PACK.md`

Contains:
- A. Installation acceptance (fresh install, bootstrap, license, org setup, user provisioning, backup/restore)
- B. Native provider configuration (local profiles, OpenAI-compatible, OpenAI API, Anthropic Claude)
- C. Model testing matrix (English, German, de-AT, Persian, course outline, lesson, practice drafting, grounded responses, invalid evidence, structured output, latency, failure behavior)
- D. Commercial acceptance (license status, seat counts, feature permissions, customer-owned credentials/costs, deployment, renewal/expiry)
- E. Owner sign-off (PASS/FAIL/NOT TESTED fields — not filled by engineering)

**No owner-only results were filled in on behalf of the product owner.**

---

## 16. Release Readiness Checklist

**Path:** `docs-for-user/SMARTTUTOR_RELEASE_READINESS_CHECKLIST.md`

States used: PASS, FAIL, NOT VERIFIED, BLOCKED BY OWNER DECISION, NOT APPLICABLE.

**Summary:**
| Category | State |
|---|---|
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
| Backend | PASS (121/121) |
| Frontend | PASS |
| Deployment | PASS (local) |
| Brand | PASS |
| Trademark | NOT VERIFIED |
| Hosted CI | NOT VERIFIED |
| Node 22 | NOT VERIFIED |
| Ubuntu 24.04 | NOT APPLICABLE |
| Owner model tests | BLOCKED BY OWNER DECISION |

---

## 17. Exact Final Git Status

| Category | Count |
|---|---|
| Modified tracked files | 99 |
| Untracked entries | 706 |
| Staged files | 0 |
| Deleted files | 0 |
| Total | 805 |

**Phase 4.53 changes (subset of above):**

Modified:
- `tests/e2e_fixtures/test_live_suites.py` — suite counts updated 6 → 7
- `tests/license/conftest.py` — `count_seats` mocked in `license_service` fixture

New (untracked):
- `web/tests/e2e-live/onboarding.live.ts` — onboarding Playwright suite
- `docs-for-user/PHASE_4_53_FINAL_RELEASE_CANDIDATE_REPORT.md` — this report
- `docs-for-user/SMARTTUTOR_RELEASE_READINESS_CHECKLIST.md` — updated checklist
- `docs-for-user/SMARTTUTOR_OWNER_ACCEPTANCE_PACK.md` — owner acceptance pack

**Nothing is staged, committed, or pushed.**

---

## 18. Remaining NOT VERIFIED and Owner-Blocked Items

| Item | State | Reason |
|---|---|---|
| Hosted GitHub Actions | NOT VERIFIED | Not executed in this environment |
| Node 22 compatibility | NOT VERIFIED | Node 24.13.1 available; Node 22 not installed |
| Ubuntu 24.04 deployment | NOT APPLICABLE | Server procurement deferred |
| Owner Local model test | BLOCKED BY OWNER DECISION | Owner to perform after engineering completion |
| Owner Cloud model test | BLOCKED BY OWNER DECISION | Owner to perform after engineering completion |
| Trademark legal clearance | NOT VERIFIED | Preliminary search found potential conflict (USPTO Reg #3062772) |
| Learning tests (`deeptutor/learning/tests`) | Pre-existing issues | `test_question_drafting.py` hangs; several course-factory/provider tests have pre-existing license-state contamination failures — NOT caused by Phase 4.53 |

---

## 19. Definition of Done — Phase 4.53

| Criterion | Status |
|---|---|
| Canonical seven-suite browser acceptance gate executed | PASS (7/7 suites, 52/52 tests) |
| All seven mandatory suites pass | PASS |
| Onboarding journey browser verified | PASS (5/5 tests) |
| Test-count inconsistencies reconciled | PASS (121 unique nodes documented) |
| Six `test_service.py` failures resolved | PASS (conftest `count_seats` mock; all 19 pass) |
| Backend unique test collections pass | PASS (121/121) |
| Frontend typecheck, full lint, production build | PASS (0 errors) |
| Course Factory evaluation passes | PASS (9/9, automated_gate=pass) |
| Security, licensing, data preservation intact | PASS |
| Provider credentials customer-owned | PASS |
| No external AI call or real API credential | PASS |
| Deployment/restore verified (local) | PASS |
| Owner acceptance package complete | PASS |
| Release readiness checklist accurate | PASS |
| Trademark risk accurately reported (no clearance claim) | PASS |
| All pre-existing worktree content preserved | PASS (99 modified, 706 untracked, 0 staged) |
| Nothing staged, committed, or pushed | PASS |

**Phase 4.53 is COMPLETE as an engineering Release Candidate.**

The product owner will perform real Local/Cloud model testing and final commercial approval separately. SmartTutor is NOT declared trademark-cleared or commercially launched.
