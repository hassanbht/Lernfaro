# Browser E2E closure (Phase 4.16.5)

**Status: partially complete.** A real browser was driven against a real backend for
authentication, the adults-only gate, the workspace shell, and Persian RTL. Reading
provenance, Notebook/Dito hand-off, Adaptive Practice and the drafting review UI were
**not** completed in the browser, and the reason is a hard product gate, not a missing
tool: **learning surfaces refuse to run without an assigned LLM model**, and activating a
model is forbidden in this phase.

## 1. Exact environment

| Component | Value |
|---|---|
| Repository | `D:\Project\DeepTutor-Product`, `main` = `16e6fc6f6` |
| Backend | `python -m uvicorn deeptutor.api.main:app --host 127.0.0.1 --port 8123` (Python 3.12.0) |
| Backend environment | `DEEPTUTOR_HOME=D:\Project\DeepTutor-Product\.e2e-home2` (isolated), `DEEPTUTOR_PRODUCT_AUDIENCE=adults_only`, `AUTH_ENABLED=true`, `DEEPTUTOR_QUESTION_DRAFTING_PROVIDER=deterministic-test-fake` |
| Frontend | `npx next dev -p 3100` — Next.js 16.2.3, Node v24.13.1, `NEXT_PUBLIC_API_BASE=http://127.0.0.1:8123`, `NEXT_PUBLIC_AUTH_ENABLED=true` |
| Browser | the packaged Chromium of the desktop preview panel (Playwright 1.57.0 is also installed; `web/playwright.config.ts` exists and its suites are mock-based route audits, not live-backend journeys) |
| Screenshots | `docs-for-user/e2e-evidence/` |

The stack was created only for this phase, in an isolated data directory, and both
processes were started by this phase.

## 2. Synthetic data

| Account | id | Role | Notes |
|---|---|---|---|
| `e2e_admin` | `u_e7e9d03a98e44ca3a4ba1a6e511b43bf` | admin | first user, registered through `POST /api/auth/register` |
| `e2e_learner` | `u_30baf13c1efb4ebf823062335b016ddb` | user | created by the admin, `must_change_password=true` |

Both are synthetic. **No real user PDF, no production account and no real document was
used.** No model provider, key or credential was configured.

## 3. Authentication (§4.1)

| Journey | Result | Evidence |
|---|---|---|
| Login page renders | **PASS** | `/login` → 200; form with username + password fields, heading `SmartBookTutor`, "Sign in to your account", `lang=en`, `dir=ltr` (no screenshot retained for this step) |
| Login succeeds | **PASS** | submitting the real form signed the learner in |
| `must_change_password` behaviour | **PASS** | immediately after login the app redirected to `/profile?change=1`; the API reported `must_change_password: true` for the admin-created account |
| Account isolation / role refusal | **PASS** | learner → `GET /api/auth/users` = **403**; admin → 200. `/api/auth/status` returned distinct ids per session |
| Adults-only acknowledgement gate | **PASS** | creating an account before acknowledgement returned **403** `audienceAgeDeclarationRequired` (`scope: account`, `min_age: 18`, `policy_version: 2026-10-adults-only`); after `POST /api/audience/acknowledge {"accept": true}` the same call returned **201** |
| Unauthenticated access denied | **PASS** | `/api/auth/status` before login: `authenticated: false`, `user_id: null` |
| Logout | **NOT TESTED** | not exercised in the browser this phase |
| Session expiry / refresh | **NOT TESTED** | would require waiting out the token lifetime |
| Password-change token invalidation | **NOT TESTED in the browser** | the `must_change_password` redirect was observed, but the password change itself was not completed; `token_version` invalidation is covered by `tests/multi_user` and the v1.7.1 implementation notes |

## 4. Learning workspace (§4.2)

| Journey | Result | Evidence |
|---|---|---|
| Workspace shell / landing | **PASS** | signed-in shell renders navigation: Home, Learning, Resources, Partners, Personalization, Chat, Workspace, Calendar, Task Board, Notebook, Conversations |
| Navigation between surfaces | **PARTIAL** | `/learning` opened and rendered; Calendar and Task Board were present in navigation, and `/api/calendar/events` answered 200 for a real month range. Individual pages were not opened |
| Learning dashboard content | **BLOCKED (product gate)** | `/learning` renders **"Feature locked — Your account doesn't have an LLM model assigned yet."** This is correct fail-closed behaviour with no model configured, and it blocks every teaching journey |
| Notebook / Dito | **NOT TESTED** | requires a notebook and a PDF-backed clip |
| Reading | **NOT TESTED** | requires a synthetic PDF upload |
| Mastery Path | **NOT TESTED** | gated by the same model lock |
| Responsive layouts | **NOT TESTED** | no viewport sweep was performed |

`learning-dashboard.png` captures the locked state.

## 5. Reading and source provenance (§4.3)

**NOT TESTED.** No synthetic PDF was uploaded, so page-level references, reading
progress persistence, authorization of page assets, refusal of changed/stale/revoked
sources and safe error messages were not exercised in the browser.

Existing evidence is automated only: `deeptutor/services/rag/source_pages.py`
(`native_page_texts` / `source_digest`), `test_question_drafting.py`
(`source_changed`, `source_unavailable`, `source_no_provenance`) and the KB-move tests
(which are among this machine's pre-existing failures, see
`POST_V1_7_1_STABILIZATION.md` §7).

## 6. Notebook and Dito (§4.4)

**NOT TESTED.** The selection → "Create practice questions" hand-off
(`web/lib/question-draft-handoff.ts`, session storage, never the URL) was not driven in a
browser this phase. Its design constraint (no private text in URLs) is unchanged and is
asserted by node tests.

## 7. Adaptive Practice (§4.5)

**NOT TESTED in the browser.** Manual authoring, session start/resume, answer-key
confidentiality, deterministic grading, attempt persistence and stale-source handling
were not exercised. These behaviours are covered by the Python learning suites, not by
this phase's browser run.

## 8. AI question drafting (§4.6)

Drafting remained **disabled for live generation**: only
`DEEPTUTOR_QUESTION_DRAFTING_PROVIDER=deterministic-test-fake` was set, which the
production preflight refuses. The review UI was not driven in the browser, because the
drafting surface sits behind the same model-locked learning surface.

A focused offline run of `deeptutor/learning/tests/test_question_drafting.py` was
attempted against the same isolated home and **could not execute**: the base interpreter
reports `No module named pytest` (the audit virtualenv from Phase 4.16.4 was removed at the
end of that phase, and installing test tooling was out of scope here). **No replacement run
was attempted and no drafting test result is claimed.** No provider was contacted.

## 9. Persian RTL (§4.7)

**PASS, with a coverage caveat.** In the real browser, after setting the interface locale
to `fa-IR` and the response language to `fa`:

```json
{"dir":"rtl","lang":"fa-IR","heading":"Your learning\n0",
 "sample":"فضای کاری عمومی Search جمع کردن نوار کنار Home Learning Learning Resources ..."}
```

- `document.documentElement.dir === "rtl"` and `lang === "fa-IR"`.
- Persian UI strings render (`فضای کاری عمومی` = "General workspace", `جمع کردن نوار کنار` =
  "Collapse sidebar").
- **Mixed Persian/English is real and visible**: navigation labels such as `Home`,
  `Learning`, `Resources` remain untranslated in `fa-IR`. This is the known 63% coverage
  gap documented in `PRODUCT_IDENTITY_AND_LOCALIZATION.md`, not a layout defect.
- `learning-fa-IR-rtl.png` is the captured state.

Not verified in the browser: mathematical formulas under RTL, the Notebook and Reading
surfaces in RTL, the practice and draft panels in RTL. Those surfaces were unreachable
(§4) or untested.

## 10. Exact failures and limitations

| # | Observation | Classification |
|---|---|---|
| 1 | `/profile?change=1` stayed on a "Loading…" placeholder while `/api/auth/profile` and `/api/auth/status` both returned 200 and the console showed **no error** | **Unresolved.** Not reproduced against a production build; may be a dev-server/HMR artifact or a genuine profile-page state bug. Must be re-checked on a production build before it is called either way |
| 2 | `/learning` refuses to render content without an LLM model | **Expected product behaviour** (fail-closed), not a defect — and the reason §5–§8 are untested |
| 3 | `fa-IR` still shows English navigation labels | **Pre-existing coverage gap**, documented, not a regression |
| 4 | Slow filesystem warning and ~1.3 s first-compile on `/profile` | **Environment/tooling** (Windows dev server), not product |

No product regression was found. Nothing was fixed in code this phase, because no
confirmed in-scope defect was proven.

## 11. Tests not run, and why

| Area | Why |
|---|---|
| Reading upload + provenance | needs a synthetic PDF and a KB workspace; blocked behind the model-locked learning surface for the reader routes that require a lesson |
| Notebook → Dito hand-off | needs a notebook clip backed by a PDF page |
| Adaptive Practice and drafting review | gated by the same model lock |
| Session expiry, logout, password-change completion | time-based or destructive to the synthetic account; not scheduled in this phase |
| Existing Playwright suites (`npm run audit`) | they are route-mocked UI audits, not live-backend journeys; running them adds no evidence about the running stack |

**This document does not claim E2E completion.** Three journeys were verified in a real
browser (authentication, the adults-only gate, RTL), one was verified as an intentional
gate, and the remaining mandatory journeys are recorded as not tested with the exact
blocking reason.
