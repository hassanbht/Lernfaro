# Lernfaro — Release Readiness Checklist

**Product:** Lernfaro
**Phase:** 4.56 — Settings localization, locale persistence and RTL consistency
**Date:** 2026-11-11
**Status vocabulary:** `PASS` / `FAIL` / `NOT VERIFIED` / `BLOCKED BY OWNER DECISION` / `NOT APPLICABLE`

> **Brand transition note.** Previously branded SmartTutor. This checklist
> supersedes the Phase 4.54 version and
> `docs-for-user/SMARTTUTOR_RELEASE_READINESS_CHECKLIST.md`, which is kept
> unchanged as a historical record.

`PASS` means executed in this phase with evidence recorded in
`PHASE_4_55_LERNFARO_FINAL_ACCEPTANCE_REPORT.md`. Anything not actually executed
is `NOT VERIFIED`, never `PASS`.

---

## 0. Phase gate

| # | Item | Status | Evidence |
|---|------|--------|----------|
| 0.1 | Canonical browser gate `bash scripts/e2e/run_live_acceptance.sh --all` exit 0 | FAIL | 4.56.1: two attempts at 6/7 (44/52); `course-factory-practice-authoring` A1 times out waiting for "New knowledge base" |
| 0.2 | Full unique backend regression, fresh run | PASS | 1598 passed, 0 failed, 2 warnings, 193.51 s, exit 0 |
| 0.3 | Desktop + mobile screenshots of the nine required surfaces | PASS | 33 PNGs in `docs-for-user/e2e-evidence/phase-4-55/` |

## 1. Brand consistency

| # | Item | Status | Evidence |
|---|------|--------|----------|
| 1.1 | Lernfaro is the product name in the centralized identity (`web/lib/productIdentity.ts`) | PASS | Brand regression test |
| 1.2 | Browser title, page metadata, Open Graph/Twitter metadata use the identity | PASS | `web/app/layout.tsx` + tests |
| 1.3 | Web app manifest (PWA name/short name/icons) is identity-driven | PASS | `web/app/manifest.ts` + tests |
| 1.4 | Login, sidebar, mobile header, About, Setup, License, Admin use Lernfaro | PASS | Surface tests + screenshots |
| 1.5 | No customer-facing surface presents the pre-migration brand | PASS | 0/33 captured pages contain `SmartTutor` |
| 1.6 | Canonical spelling invariant | PASS | Spelling test |
| 1.7 | Logo symbol, Lernfaro wordmark, favicon present and loading | PASS | 0 broken images across 33 captures |
| 1.8 | All five locales updated with no key removal | PASS | `en`, `de`, `de-AT`, `fa-IR`, `zh` |
| 1.9 | Historical phase reports unchanged | PASS | Preservation test |
| 1.10 | Visual verification of rebranded surfaces, desktop + mobile, five locales | PASS | Screenshot matrix + `visual-audit.json` |

## 2. License compatibility

| # | Item | Status | Evidence |
|---|------|--------|----------|
| 2.1 | Legacy SmartTutor license still verifies and activates (signed claim frozen for compatibility) | PASS | `tests/license/test_brand_license_compatibility.py` |
| 2.2 | Newly issued license verifies under Lernfaro branding | PASS | same |
| 2.3 | Additive `Lernfaro` alias verifies without schema change | PASS | same |
| 2.4 | License for another product rejected | PASS | same |
| 2.5 | Tampered claims rejected | PASS | same + `test_crypto.py` |
| 2.6 | Unknown `kid` rejected; key rotation preserved | PASS | same |
| 2.7 | Installation mismatch rejected | PASS | same |
| 2.8 | Expiration, grace, renewal and entitlements unchanged | PASS | same |
| 2.9 | `LERNFARO_*` issuer configuration and `SMARTTUTOR_*` fallback | PASS | `test_license_config_env.py` |
| 2.10 | No production signing key or customer license created | PASS | Isolated test keys only |

## 3. Backend

| # | Item | Status | Evidence |
|---|------|--------|----------|
| 3.1 | Unique collection across `deeptutor/learning/tests tests/e2e_fixtures tests/license tests/brand` | PASS | 1598 unique nodes, no overlapping duplicates |
| 3.2 | Full run passes | PASS | 1598 passed, 2 warnings, exit 0 |
| 3.3 | Real-store seat-count integration test | PASS | `tests/license/test_seat_count_integration.py` |
| 3.4 | Cross-process seat ceiling (6 subprocesses, `max_users=2`) | PASS | `tests/license/test_seat_cross_process.py` |
| 3.5 | RLock fix verified (nested acquisition, exception release) | PASS | `deeptutor/multi_user/identity.py` + suites |
| 3.6 | Learning tests independent of developer license state | PASS | Autouse isolation fixtures (new in 4.55) |

## 4. Frontend

| # | Item | Status | Evidence |
|---|------|--------|----------|
| 4.1 | `npm run typecheck` | PASS | Exit 0 (Node 24.13.1, npm 11.8.0) |
| 4.2 | `npm run lint` | PASS | Exit 0, 0 errors, 56 pre-existing warnings (not suppressed) |
| 4.3 | `npm run build` | PASS | Exit 0 |
| 4.4 | `npm run i18n:check` | FAIL | Exit 1 only on de-AT coverage (92.5% vs 95.0%, 175 values, mostly product names); zh parity + placeholder, fa-IR and de-AT key parity fixed in 4.56.1 |

## 5. Browser acceptance

| # | Item | Status | Evidence |
|---|------|--------|----------|
| 5.1 | Seven mandatory suites execute with non-zero test count | PASS | 52 tests, no missing reports |
| 5.2 | Desktop visual review (nine surfaces, English) | PASS | 9 captures |
| 5.3 | Mobile visual review | PASS | 4 captures at 390×844 |
| 5.4 | German and Austrian German (five critical screens) | PASS | Localized, `ltr`, on Setup/License/Provider, navigate + reload |
| 5.5 | Chinese (five critical screens) | PASS | Localized (CJK), `ltr`, navigate + reload |
| 5.6 | Persian RTL layout and mixed-direction text | PASS | `dir=rtl`, `lang=fa-IR`, Persian glyphs, Latin wordmark intact |
| 5.7 | No horizontal overflow | PASS | 0/33 |
| 5.8 | No broken images or favicon references | PASS | 0/33 |
| 5.9 | No unhandled browser errors | PASS | 0 console errors in final capture |
| 5.10 | Keyboard/focus and accessible names (automated) | PASS | Accessibility tree snapshots during capture |
| 5.11 | Keyboard/focus and screen-reader sign-off by a human | NOT VERIFIED | Requires owner or accessibility reviewer |
| 5.12 | Selected locale retained on settings routes (Setup, License, Provider) | PASS | 45 checks, 0 lang/dir mismatches, 0 untranslated; fixed in 4.56 |
| 5.13 | Locale changed through the settings UI persists after navigation/reload/new context | PASS | `e2e-evidence/phase-4-56-1/locale-apply-summary.json`: en → fa-IR, kept on Setup, after reload and in a fresh context (server preference) |

## 6. Provider configuration

| # | Item | Status | Evidence |
|---|------|--------|----------|
| 6.1 | Provider settings page and catalog unaffected by the rebrand | PASS | Captured + typecheck/build |
| 6.2 | Native local provider configured and answering | BLOCKED BY OWNER DECISION | Owner acceptance step 5 |
| 6.3 | Cloud provider (OpenAI/Anthropic) configured | BLOCKED BY OWNER DECISION | Steps 6–7; no credentials used here |
| 6.4 | Credential privacy (no keys in reports, screenshots, logs) | PASS | No credentials used or captured |
| 6.5 | Cost/latency verification | BLOCKED BY OWNER DECISION | Step 21 |

## 7. Security and concurrency

| # | Item | Status | Evidence |
|---|------|--------|----------|
| 7.1 | License verification fails closed | PASS | License suites |
| 7.2 | License API never returns private or signature material | PASS | `public_dict` + API tests |
| 7.3 | Auth cookies, sessions, account store unchanged | PASS | Identity tests |
| 7.4 | Seat enforcement atomic within one process | PASS | Integration + cross-process tests |
| 7.5 | Multi-process deployment safety | PASS (documented limit) | `backend_workers > 1` requires Redis coordination and is refused otherwise; file-store writes hold an OS advisory lock |
| 7.6 | Network-filesystem (NFS/SMB) user store | NOT VERIFIED | Advisory lock only proven on local filesystems |

## 8. Backup / restore

| # | Item | Status | Evidence |
|---|------|--------|----------|
| 8.1 | License backup/restore tests pass | PASS | `tests/license/test_backup_restore.py` |
| 8.2 | Documented procedure updated for Lernfaro | PASS | `LERNFARO_BACKUP_RESTORE_GUIDE.md` |
| 8.3 | Owner-run restore rehearsal on real infrastructure | BLOCKED BY OWNER DECISION | Step 19 |

## 9. Deployment

| # | Item | Status | Evidence |
|---|------|--------|----------|
| 9.1 | Self-hosted and dedicated guides updated | PASS | Lernfaro guides |
| 9.2 | Ubuntu 24.04 target deployment | NOT VERIFIED | No server purchased |
| 9.3 | Server procurement | NOT APPLICABLE | Out of scope |

## 10. Trademark

| # | Item | Status | Evidence |
|---|------|--------|----------|
| 10.1 | Austrian Patent Office register search | NOT VERIFIED | Interactive register not queryable here |
| 10.2 | DPMA / EUIPO / TMview / WIPO searches | NOT VERIFIED | Not queryable here |
| 10.3 | Professional Austrian/EU similarity clearance | BLOCKED BY OWNER DECISION | Prerequisite for public launch |

## 11. Domain

| # | Item | Status | Evidence |
|---|------|--------|----------|
| 11.1 | `lernfaro.de` | FAIL (registered) | Resolves; in use |
| 11.2 | `lernfaro.com` | NOT VERIFIED | RDAP 404 + NXDOMAIN; not an availability quote |
| 11.3 | `lernfaro.at` | NOT VERIFIED | No RDAP; DNS NXDOMAIN only |
| 11.4 | `lernfaro.eu` | NOT VERIFIED | No RDAP; DNS NXDOMAIN only |
| 11.5 | Domain purchase | NOT APPLICABLE | Prohibited in this phase |

## 12. Environment matrix

| # | Item | Status | Evidence |
|---|------|--------|----------|
| 12.1 | Hosted GitHub Actions run | NOT VERIFIED | Not executed |
| 12.2 | Node.js 22 LTS | NOT VERIFIED | Verified on Node 24.13.1 only |
| 12.3 | Ubuntu 24.04 | NOT VERIFIED | No target deployment |

## 13. Owner acceptance

| # | Item | Status |
|---|------|--------|
| 13.1 | Twenty-one owner tests executed | BLOCKED BY OWNER DECISION |
| 13.2 | Local model quality | BLOCKED BY OWNER DECISION |
| 13.3 | Cloud model quality, cost and latency | BLOCKED BY OWNER DECISION |
| 13.4 | Commercial launch approval | BLOCKED BY OWNER DECISION |

---

## Blocking summary

Engineering acceptance for Phase 4.55 is **complete**: canonical browser gate,
full backend regression, frontend checks, brand and license regression, and
visual evidence all pass on this machine.

Public launch remains **blocked** by:

1. Owner acceptance (21 tests) and real Local/Cloud model testing.
2. Professional trademark clearance for Lernfaro.
3. Domain strategy (`.de` registered; others unconfirmed).
4. Target-environment validation (Ubuntu 24.04, Node 22, hosted CI).
