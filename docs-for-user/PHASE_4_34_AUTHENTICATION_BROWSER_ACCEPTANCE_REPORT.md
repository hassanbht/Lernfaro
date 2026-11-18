# Phase 4.34 — Local Browser Authentication Root-Cause Repair & Acceptance

- Date: 2026-11-06
- Branch: `feat/phase-4.19-visual-tutor-foundation`
- HEAD: `159ca107d29c826783a3c9a8a64b9862471c1bdf` (unchanged — nothing committed, staged or pushed)
- Playwright: 1.57.0 · Chromium, `live-e2e` project
- Scope: authentication only. No source-to-course, Course Factory, or learning-engine changes.

## 1. Fresh Git/worktree baseline

- Repository path: `D:\Project\DeepTutor-Product`
- Branch: `feat/phase-4.19-visual-tutor-foundation`
- HEAD: `159ca107d29c826783a3c9a8a64b9862471c1bdf`
- Staged files: none
- Tracked modifications preserved; no reset/clean/force-checkout used.
- Nothing was staged, committed, or pushed.

## 2. Phase 4.33 failure reproduction

Reproduced locally with an isolated `DEEPTUTOR_HOME` (`.tmp-phase434-home`), auth enabled
(`enabled=true`, `cookie_secure=false`), adults-only audience, two accounts
(`e2e_434_admin`, `e2e_434_learner`), backend on `127.0.0.1:8331`, frontend on
`127.0.0.1:3331`.

Captured browser diagnostics (Playwright `page.on('request'/'response')`):

```
FRONTEND_ORIGIN=http://127.0.0.1:3331
BACKEND_ORIGIN=http://127.0.0.1:8331

LOGIN_REQUEST_METHOD=POST
LOGIN_RESPONSE_STATUS=200
LOGIN_RESPONSE_JSON_SHAPE={ok, user_id, username, role, is_admin, must_change_password}
SET_COOKIE_PRESENT=false   (through the Next.js proxy, before the fix)
```

The backend issued `Set-Cookie: dt_token=...; HttpOnly; Path=/; SameSite=lax` (verified via
direct curl), but the header never reached the browser through the Next.js middleware
rewrite. `page.on('response')` showed `x-middleware-rewrite` to the backend with no
`set-cookie`. Consequence: the browser never stored the cookie; the auth-status request
carried no cookie and the protected route could not be reached. This matches the
Phase 4.33 symptom (button stuck in "Signing in…", page stuck on `/login`).

## 3. Local environment configuration

- `data/user/settings/auth.json`: `enabled=true`, `cookie_secure=false`, `private_login_hosts=[]`
- `data/user/settings/system.json`: `backend_port=8001`, `frontend_port=3782`,
  `cors_origin=""`, `cors_origins=[]`
- `DEEPTUTOR_PRODUCT_AUDIENCE=adults_only`
- Frontend started with `BACKEND_PORT=8331`, port 3331, `NEXT_PUBLIC_API_BASE=http://127.0.0.1:8331`
- Backend started on `127.0.0.1:8331`

## 4. Frontend/backend authentication call-flow

`Login Form (app/(auth)/login/page.tsx)`
→ `login()` in `web/lib/auth.ts`
→ `apiFetch(apiUrl("/api/auth/login"), {credentials:"include"})` in `web/shared/api/client.ts`
→ browser same-origin request to `http://127.0.0.1:3331/api/auth/login`
→ Next.js middleware (`web/proxy.ts`) rewrites to backend (dropped `Set-Cookie` before fix)
→ FastAPI `POST /api/auth/login` (`deeptutor/api/routers/auth.py`)
→ backend `set_cookie(dt_token, HttpOnly, SameSite=Lax, Secure=false, Path=/)`
→ response returns to browser (now forwarded by the App Router handler)
→ browser stores the cookie
→ `router.replace("/")` → `/chat`
→ proxy auth gate reads the cookie → allows
→ `/api/auth/status` confirms identity.

## 5. Actual Playwright version

1.57.0 (Chromium). Verified installed via `npx playwright install chromium`.

## 6. Browser and backend origins

- Frontend: `http://127.0.0.1:3331`
- Backend: `http://127.0.0.1:8331`

## 7. H1–H6 hypothesis results

- **H1 (missing cross-origin credentials):** Not the cause. The shared client already uses
  `credentials: "include"` (`web/shared/api/client.ts:36`). The intended architecture is
  same-origin via the Next.js proxy, so no cross-origin credentials gap exists.
- **H2 (CORS):** Not the cause for the proxy path. Browser requests are same-origin; the
  backend CORS middleware still runs but the browser does not enforce CORS same-origin.
  Direct-backend mode would require `cors_origins` to include the frontend origin, but
  that is not the product's intended architecture.
- **H3 (hostname/site mismatch):** Not the cause. Both frontend and backend use
  `127.0.0.1`; ports differ but cookies are scoped by host, not port.
- **H4 (cookie attributes):** Attributes are correct for local HTTP: `HttpOnly=true`,
  `Secure=false`, `SameSite=Lax`, `Path=/`, no `Domain`. `SameSite=None` is only used
  when `cookie_secure=true` (production). No weakening was needed.
- **H5 (frontend/backend response-contract mismatch):** Confirmed partially. The backend
  contract (`{ok, user_id, username, role, is_admin, must_change_password}`) matches the
  frontend expectation. The real defect was transport-level: the `Set-Cookie` header was
  dropped by the proxy.
- **H6 (incorrect Playwright measurement):** Confirmed as a contributing factor. The
  Phase 4.33 zero-cookie reading came from a standalone `APIRequestContext`
  (`playwright.request.newContext()`), whose cookie jar is isolated from the browser.
  Browser-associated contexts (`context.cookies()`) see the cookie. However, H6 alone
  does not explain the stuck UI; the dropped `Set-Cookie` (H5 transport) is the root
  cause.

## 8. Confirmed root cause

The Next.js middleware rewrite in `web/proxy.ts` (`NextResponse.rewrite` to the backend)
forwarded the response body and most headers but **did not forward the backend's
`Set-Cookie` header**. As a result, the `dt_token` HttpOnly cookie was never stored in
the browser, so subsequent same-origin requests (including `/api/auth/status`) carried no
session cookie and the frontend never reached the authenticated state through the proxy.

Source-code evidence:

- `web/proxy.ts:67-76` — `NextResponse.rewrite(new URL(pathname + search, API_BASE_URL))`
  returned the upstream response without `set-cookie` (observed in Playwright response
  headers: `x-middleware-rewrite` present, `set-cookie` absent).
- `deeptutor/api/routers/auth.py:1250` — backend correctly calls
  `response.set_cookie(value=token, max_age=..., **_cookie_attrs())` with
  `httponly=True, samesite="lax", secure=False` for local HTTP.
- Direct curl to the backend confirmed `Set-Cookie: dt_token=...; HttpOnly; ...; SameSite=lax`.

## 9. Exact fix made and files modified

New file: `web/app/api/auth/[...path]/route.ts`
- App Router catch-all route handler that proxies `/api/auth/*` to the backend using
  `fetch`, forwarding request headers (including cookies and `x-deeptutor-frontend-host`)
  and response headers, with explicit preservation of every `Set-Cookie` value via
  `upstream.headers.getSetCookie()`.

Modified: `web/proxy.ts`
- Skip the middleware rewrite for `/api/auth/*` so those requests reach the App Router
  handler above.
- `/api/auth/*` is treated as auth-exempt from the frontend auth gate (backend enforces
  auth).

Modified: `web/lib/proxy-policy.ts`
- `isAuthExempt` now returns true for `pathname.startsWith("/api/auth")`.

No authentication architecture, JWT, session store, or security setting was changed.

## 10. Cookie and CORS analysis

- Cookie issued by backend: `dt_token`, `HttpOnly=true`, `Secure=false` (local),
  `SameSite=Lax`, `Path=/`, no `Domain`, Max-Age 86400.
- Browser now accepts and stores the cookie (verified via successful authenticated
  `/api/auth/status` and `/chat` render).
- CORS is irrelevant on the same-origin proxy path; backend CORS settings unchanged.
- Production settings (`cookie_secure=true` → `SameSite=None`, `Secure`) untouched.

## 11. Playwright cookie-jar findings

- Standalone `playwright.request.newContext()` has an isolated cookie jar and does not
  share cookies with the browser (H6). It must not be used to establish a browser
  session.
- `context.cookies()` / in-page `fetch` with `credentials:"include"` use the browser jar.
- After the fix, `/api/auth/status` (in-page fetch) returns `authenticated=true` with the
  correct `user_id` and `username`, proving the cookie is stored and sent.

## 12. Successful browser login evidence

```
FRONTEND_ORIGIN=http://127.0.0.1:3331
BACKEND_ORIGIN=http://127.0.0.1:8331

LOGIN_REQUEST_METHOD=POST
LOGIN_RESPONSE_STATUS=200
LOGIN_RESPONSE_JSON_SHAPE={ok, user_id, username, role, is_admin, must_change_password}
SET_COOKIE_PRESENT=true (forwarded by App Router handler)

BROWSER_COOKIE_PRESENT=true (HttpOnly; value not logged)
COOKIE_NAME=dt_token
COOKIE_HTTP_ONLY=true
COOKIE_SECURE=false
COOKIE_SAME_SITE=Lax
COOKIE_DOMAIN=(host default, 127.0.0.1)
COOKIE_PATH=/

AUTH_STATUS_HTTP=200
AUTHENTICATED=true
USERNAME=e2e_434_learner
USER_ID=u_c27bcd7efc6d4cf5b81470f3819e0afd

FINAL_URL=http://127.0.0.1:3331/chat
LOGIN_LOADING_STATE=false (page navigated away from /login)
RELOAD_AUTHENTICATED=true
```

Screenshots: login page before submission, successful `/chat` landing, invalid-login error
state, and logout result were captured during verification.

## 13. Invalid-credentials evidence

- Submitting `WrongPass999!` returned the backend 401 mapped to
  "Incorrect username or password", the page stayed on `/login`, loading ended, and
  `/api/auth/status` returned `authenticated=false`.
- Retrying with the valid password succeeded and navigated to `/chat`.

## 14. Logout/session evidence

- `POST /api/auth/logout` returned 200 through the proxy (Set-Cookie cleared).
- After logout, `/chat` redirected to `/login?next=/chat`, and `/api/auth/status`
  returned `authenticated=false`.

## 15. Two-learner isolation evidence

- Two separate `BrowserContext`s (admin `e2e_434_admin`, learner `e2e_434_learner`)
  logged in independently and reported distinct usernames/IDs via `/api/auth/status`.
- Logging out learner A (admin context) did not affect learner B: B remained
  `authenticated=true`.
- No context fell back to `local-admin`.

## 16. CSRF and authentication security review

- JWT remains HttpOnly; not readable by JavaScript; not logged.
- No token in localStorage/sessionStorage.
- No new authentication system, JWT issuer, or session store introduced.
- Production `cookie_secure`/`SameSite` policy untouched.
- CORS not widened; no wildcard credentialed origin.
- The proxy forwards cookies only for the existing `/api/auth/*` paths; backend remains
  authoritative for authentication and audience gating.
- CSRF boundary unchanged: `SameSite=Lax` in local dev, `SameSite=Lax` + `Secure` in
  production, plus the backend's origin/private-host policy.

## 17. Backend/frontend regression commands and counts

Backend (fresh isolated `DEEPTUTOR_HOME`):
- `tests/api/test_auth_contextvar.py` — 7 passed (auth disabled home).
- `tests/api/test_auth_logout_cookie.py` — passed.
- `tests/api/test_cors_settings.py` — 4 passed (auth disabled home).

Frontend:
- `npm run typecheck` — clean.
- `npm run build` — succeeded (route `/api/auth/[...path]` present).
- `npx playwright test --project=live-e2e tests/e2e-live/authentication.live.ts` — 4 passed.
- `npx playwright test --project=live-e2e tests/e2e-live/tutor-practice.live.ts` — 9 passed.

## 18. Existing Tutor Practice browser regression result

9 passed, 45.3 s, Chromium. Authenticated sessions, Guided Practice, answer submission,
and cross-learner isolation remain intact.

## 19. New versus inherited failures

No new failures introduced by this phase. Inherited baseline (unchanged):
- `tests/multi_user` retains its previously documented 10 failures.
- `npm run i18n:parity` / `i18n:audit` remain red on inherited debt.
- `tests/api/test_auth_contextvar.py::test_install_current_user_maps_none_to_local_admin`
  fails only when the default runtime home has auth enabled; passes with a fresh
  `DEEPTUTOR_HOME` with auth disabled.

## 20. Known limitations

- The fix relies on the Next.js App Router route handler forwarding `Set-Cookie`. If a
  future Next.js version changes `fetch` header handling, the handler's explicit
  `getSetCookie()` loop must be retained.
- Local HTTP uses `SameSite=Lax`; cross-site HTTPS deployments still require
  `cookie_secure=true` (unchanged, production policy).

## 21. PASS / FAIL / NOT VERIFIED per task

| Task | Status |
| ---- | ------ |
| 0 Repository/audit | PASS |
| 1 Reproduce failure | PASS |
| 2 Playwright cookie-jar semantics | PASS |
| 3 H1–H6 investigation | PASS |
| 4 Integration architecture (Option B, existing proxy) | PASS |
| 5 Frontend login state handling | PASS (navigation + loading cleared by unmount) |
| 6 CSRF/security review | PASS |
| 7 Focused auth browser tests | PASS (4/4) |
| 8 Auth API/frontend regression | PASS |
| 9 Tutor Practice regression | PASS (9/9) |
| 10 Quality gates | PASS |
| 11 Acceptance evidence | PASS |
| 12 Report | PASS |

## 22. Final Git/worktree status

- Branch: `feat/phase-4.19-visual-tutor-foundation`
- HEAD: `159ca107d29c826783a3c9a8a64b9862471c1bdf`
- Staged files: none
- New untracked: `web/app/api/auth/`, `web/tests/e2e-live/authentication.live.ts`,
  `docs-for-user/PHASE_4_34_AUTHENTICATION_BROWSER_ACCEPTANCE_REPORT.md`
- Modified tracked (this phase): `web/proxy.ts`, `web/lib/proxy-policy.ts`
- No commits, pushes, resets, or cleans performed.

## Decision

**COMPLETE.** Real browser login, cookie acceptance, authenticated status, navigation,
reload persistence, invalid-credentials handling, retry, logout, and two-learner
isolation were all verified against the real backend and frontend. The root cause was
the Next.js proxy dropping the backend's `Set-Cookie` header; the smallest correct fix
forwards it through an App Router handler without changing the authentication
architecture.