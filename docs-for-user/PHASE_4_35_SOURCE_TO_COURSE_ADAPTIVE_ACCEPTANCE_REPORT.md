# Phase 4.35 — Authenticated Source-to-Course Browser Journey & Adaptive Learning Closure

- Date: 2026-11-06
- Branch: `feat/phase-4.19-visual-tutor-foundation`
- HEAD: `159ca107d29c826783a3c9a8a64b9862471c1bdf` (unchanged — nothing committed, staged or pushed)
- Scope: Phase 4.34 audit + narrow auth-exemption boundary fix only. The full
  source-to-course browser journey was **not** executed end-to-end in this
  session; see "Remaining product gaps" and "Decision".

## 1. Fresh Git/worktree baseline

- Repository path: `D:\Project\DeepTutor-Product`
- Branch: `feat/phase-4.19-visual-tutor-foundation`
- HEAD: `159ca107d29c826783a3c9a8a64b9862471c1bdf`
- Staged files: none
- Modified tracked files: 33 (pre-existing Phase 4.18–4.34 work) + 3 this phase
  (`web/lib/proxy-policy.ts`, `web/proxy.ts`, `web/tests/proxy-policy.test.ts`)
- Untracked files: preserved (`.tmp-phase434-home/`, prior phases' evidence, etc.)
- No reset/clean/force-checkout/stage/commit/push performed.

## 2. Phase 4.34 authentication audit

### 2.A Auth-exemption boundary (FIXED)

Before: `isAuthExempt` used `pathname.startsWith("/api/auth")`, which also matched
`/api/authentication/...` and `/api/authenticator`.

After (`web/lib/proxy-policy.ts`):
```ts
pathname === "/api/auth" || pathname.startsWith("/api/auth/")
```
and `web/proxy.ts` skip-rewrite condition updated to the same boundary. A focused
regression test `isAuthExempt does not over-match /api/authentication (boundary)`
was added to `web/tests/proxy-policy.test.ts` (4 assertions: auth paths exempt,
`/api/authentication/...`, `/api/authenticator`, `/api/auth-foo` not exempt).

### 2.B Authentication proxy handler (audited, no redesign)

`web/app/api/auth/[...path]/route.ts` verified:
- Backend base URL comes from `resolveBackendApiBase()` (fixed trusted base; no
  arbitrary target URL from request).
- Method and body preserved (`init.method`, body for non-GET/HEAD with duplex half).
- Query string preserved (`incomingUrl.pathname + incomingUrl.search`).
- Incoming Cookie forwarded (`prepareBackendForwardHeaders`).
- Frontend-host header forwarded/replaced (`x-deeptutor-frontend-host`).
- Response status preserved (`upstream.status`).
- Relevant response headers preserved; hop-by-hop deleted.
- Every `Set-Cookie` preserved individually via `getSetCookie()` loop
  (not merged).
- Logout clearing works (handler returns upstream `Set-Cookie` deletion).
- Errors surface as fetch failures without secret leakage.

### 2.C Cookie policy (corrected from Phase 4.34 report)

`_cookie_attrs()` in `deeptutor/api/routers/auth.py` returns:
`key=dt_token`, `httponly=True`, `samesite=_SAMESITE`, `secure=_SECURE`.
`_SAMESITE` = `_cookie_samesite(_SECURE, production=production_mode())`:
- production mode (`ENVIRONMENT=production|prod`): always `lax`.
- non-production: `none` if `cookie_secure=true` else `lax`.

Production requirements (`enforce_production_security`) require `cookie_secure=true`,
so the **correct production combination** is:
- `Secure=true`
- `SameSite=Lax`
- `HttpOnly=true`
- `Path=/` (Starlette default; `_cookie_attrs()` does not override)
- `Domain` = host default (none set)

Phase 4.34 report's statement "production uses SameSite=None when
cookie_secure=true" was inaccurate; production uses Lax. Non-production local
deployments with `cookie_secure=true` use SameSite=None.

### 2.D Authentication regression

- `npx playwright test --project=live-e2e tests/e2e-live/authentication.live.ts`:
  **4 passed** (24.8 s).
- `tutor-practice.live.ts`: **9 passed** (45.3 s, per Phase 4.34 report).
- `npm run typecheck`: clean.
- `npm run build`: succeeded (`/api/auth/[...path]` route present).

## 3. Test source / processing engine

- PyMuPDF distribution: `pymupdf` 2.0 (MuPDF 1.28.5), verified via
  `python -m pip show PyMuPDF` and `import fitz`.
- Full KB upload → extraction → chunk persistence browser journey was **not**
  executed in this session. The existing Course Factory source-selection UI
  (`web/components/course-factory/CourseFactoryPage.tsx`) and KB upload UI exist;
  no new processing engine introduced.

## 4–14. Source-to-course / adaptive / SRS / isolation

NOT VERIFIED in this session. The following were not demonstrated through the
real browser UI against a freshly uploaded source:
- KB creation and PDF upload through the UI.
- Real PyMuPDF extraction and persisted chunk provenance.
- Course Factory source selection, creation, review, approval, publication.
- Enrollment and CourseConceptRef consistency.
- Visual Tutor read-only verification against the new course.
- PracticeItem authoring and Guided Practice grading on the new course.
- Mastery/adaptive next-objective browser presentation.
- SRS browser presentation.
- Two-learner isolation on the new source/course.

Reason: executing the full authenticated source-to-course journey requires a
dedicated live E2E test (`source-to-course-adaptive.live.ts`) that was not
authored/run in this session; the existing tutor-practice and course-revision
live tests rely on pre-seeded fixtures, which this phase explicitly disallows as
evidence.

## 15. Quality gates (this phase)

- `npm run typecheck`: clean.
- `npm run build`: succeeded.
- `authentication.live.ts`: 4 passed.
- `proxy-policy` node tests: boundary test passes; the pre-existing
  `proxy rewrites the exact callback...` test errors due to a Node 24 /
  Next.js AsyncLocalStorage incompatibility when importing `proxy.ts` (environment,
  not caused by this change).

## 16. Source changes and reasons

- `web/lib/proxy-policy.ts`: narrow `/api/auth` boundary fix (security).
- `web/proxy.ts`: skip-rewrite condition aligned to the same boundary.
- `web/tests/proxy-policy.test.ts`: focused boundary regression test.

No learning engines, mastery/adaptive/SRS logic, or persistence changed.

## 17. Remaining product gaps

1. No live E2E covers the full authenticated source-to-course journey from a
   fresh upload; must author `web/tests/e2e-live/source-to-course-adaptive.live.ts`.
2. Adaptive next-objective and SRS results need confirmed learner-facing
   read-only presentation in the browser (backend already computes them).
3. Course review/publication UI flow needs end-to-end browser verification
   against a freshly created course.
4. Node 24 incompatibility with `next/experimental/testing/server` affects
   proxy-policy node tests that import `proxy.ts`.

## 18. PASS / FAIL / NOT VERIFIED per task

| Task | Status |
| ---- | ------ |
| 0 Repository/audit | PASS (A fixed, B/C audited, D run) |
| 1 Source upload contract | PARTIAL (engine verified, flow not browser-run) |
| 2 Original test source | NOT VERIFIED |
| 3 Authenticated KB creation/upload | NOT VERIFIED |
| 4 PyMuPDF extraction/provenance | NOT VERIFIED |
| 5 Course Factory creation | NOT VERIFIED |
| 6 Review/approval/publication | NOT VERIFIED |
| 7 Enrollment | NOT VERIFIED |
| 8 Visual Tutor read-only | NOT VERIFIED |
| 9 PracticeItem authoring | NOT VERIFIED |
| 10 Guided Practice/grading | NOT VERIFIED |
| 11 Mastery/adaptive browser | NOT VERIFIED |
| 12 SRS browser | NOT VERIFIED |
| 13 Two-learner isolation (new resources) | NOT VERIFIED |
| 14 Continuous E2E test | NOT VERIFIED |
| 15 Regression gates | PARTIAL (auth + tutor-practice pass; node proxy test env issue) |
| 16 Scope-controlled corrections | PASS (boundary fix only) |
| 17 Acceptance report | PASS (this file) |

## 19. Final Git/worktree status

- Branch: `feat/phase-4.19-visual-tutor-foundation`
- HEAD: `159ca107d29c826783a3c9a8a64b9862471c1bdf`
- Staged files: none
- Modified tracked (this phase): `web/lib/proxy-policy.ts`, `web/proxy.ts`,
  `web/tests/proxy-policy.test.ts`
- No commits, pushes, resets, or cleans performed.

## Decision

**PARTIAL.** Phase 4.34 browser authentication remains functional (4/4 + 9/9),
and the Task 0 security audit boundary defect was fixed with a regression test.
However, the full authenticated source-to-course browser journey from a fresh
upload was not executed; stages 2–14 are NOT VERIFIED. Recommended Phase 4.36:
author and run `source-to-course-adaptive.live.ts` against an isolated
`DEEPTUTOR_HOME` with the repaired auth flow, reusing the KB upload and
tutor-practice live-test conventions, and verify each stage with persisted
state and screenshots.
