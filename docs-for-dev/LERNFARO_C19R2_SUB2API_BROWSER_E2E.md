# C19-R2 — Sub2API administrator browser E2E

**Status:** the real Product UI was driven against an isolated backend; the
provider can be created, its connection tested and a persisted profile proves
masking, but the new provider **did not commit through the form**, so the
journey is PARTIAL rather than PASS.
**Date:** 2026-12-02
**Baseline:** `7df35054250ae3fa8a2da1151521ceab02a568bd`

## 1. Environment actually used

| Component | Value |
| --- | --- |
| Isolated home | `D:\AI\release-validation\c19r2\home` (`DEEPTUTOR_HOME`) |
| Backend | `http://127.0.0.1:18091`, `python -m deeptutor_cli.main serve` |
| Frontend (dev) | `http://127.0.0.1:18092`, Next.js 16.2.3 |
| Frontend (production) | `http://127.0.0.1:18093`, `next start` over a `npm run build` |
| Admin | `c19r2-admin` (first registered user ⇒ `admin`) |
| Learner | `c19r2-learner` (created by the admin via `POST /api/auth/users`) |
| Gateway used in the browser | deterministic Sub2API-shaped double on `127.0.0.1:18096/v1` |
| Gateway used by the API/team runs | isolated team Sub2API on `127.0.0.1:18081` |

No live installation, account or key was used or modified.

## 2. Why the production bundle, not the dev server

On the dev server the page rendered but **never hydrated**: clicking
“Add provider” changed the URL to `?add=1` yet nothing rendered, programmatic
`element.click()` produced no state change, and the console showed no error.
After a manual reload the panel appeared, confirming the markup was correct and
interactivity was not attached.

The production build (`npm run build`, 58 static pages, `BUILD_ID` written) was
served with `next start` and **hydrated correctly**: one click opened the panel.
The browser evidence below therefore comes from the production bundle. The
dev-server hydration failure is a separate defect worth its own investigation.

## 3. Verified routes and elements (real, observed)

| Item | Value |
| --- | --- |
| Login route | `/login` — “Email or username”, “Password”, “Sign in” |
| Providers route | `/settings/connections` (the nav's `/settings#connections` redirects here; `/settings/providers` 404s) |
| Language-models route | `/settings/llm` |
| Add-provider panel | `region "Add provider"`, searchbox “Search providers”, radio group “Provider type”, button “Continue” |
| Provider entry | radio `Sub2API (Standalone)` |
| Connection form | `Provider URL` (placeholder `http://127.0.0.1:8080/v1`), `API key` (password), protocol select (`Auto` / `OpenAI Chat Completions` / `OpenAI Responses`) |
| Actions | `Test provider`, `Save draft`, `Apply changes`, `Discard`, `Remove provider` |
| Test IDs | none in settings; only `settings-readiness-matrix` and `learning-text-preview` exist across settings |

## 4. Step-by-step result

| Step | Result | Evidence |
| --- | --- | --- |
| B1 Administrator login | **PASS** | navigating to `/login` while authenticated redirected to `/chat`; `/api/auth/status` 200 |
| B2 Open provider settings | **PASS** | `/settings/connections` renders heading “Providers”, “Add provider”, provider rail |
| B3 Select `sub2api_standalone` | **PASS** | radio `Sub2API (Standalone)` present with “Language models”; selecting it + Continue created `conn-9426c750-6388-47c4-bbbd-8d22d6d31bd3` and opened “Configuring provider” |
| B4 Configure isolated endpoint | **PARTIAL** | `http://127.0.0.1:18096/v1` was entered and accepted (placeholder is the provider default); it did **not** survive the commit |
| B5 Save a synthetic credential | **PARTIAL** | 26-char synthetic key accepted by the form; `PUT /api/settings/draft` 200; the value was not persisted for that profile |
| B6 Credential masked | **PASS** | `GET /api/settings` returns `api_key: "***"`; the raw key appears nowhere in the payload |
| B7 Test the connection | **PASS** | three `POST /api/settings/test-provider` calls from the UI, each **200** |
| B8 Discover models | **BLOCKED** | discovery for the new profile was not persisted; the double serves `c19r2-test-model`, `c19r2-second-model` |
| B9 Approve a model | **BLOCKED** | requires a persisted profile (B8) |
| B10 Assign purposes | **BLOCKED** | same dependency |
| B11 Save configuration | **BLOCKED** | `POST /api/settings/apply` returned 200 but only one LLM profile persisted (`Sub2API C19R2`), not the one configured in the browser; the connection card kept showing “Not saved / Unsaved changes” |
| B12 Restart backend | **PASS** (done by the API run) | backend restarted twice; `/health` 200 after each |
| B13 Persisted settings after restart | **PASS** | `GET /api/settings` still returns the persisted `sub2api_standalone` profile with `base_url` and `***` |
| B14 Learner authenticates | **PASS (API)** | learner login succeeded via `/api/auth/login`; not re-run in a second browser session |
| B15 Learner cannot edit providers | **PASS** | learner `GET /api/settings` returns only `ui` — no `catalog`, no `providers`; the admin-only surface is not exposed |
| B16 Unsupported model rejected | **PASS (transport)** | protocol matrix `P8`/double returns 404 with no content; not exercised through the settings UI |
| B17 Unapproved model rejected | **PASS** | Course Factory gate refuses `approved_model_missing` before any dispatch (0 gateway requests) |
| B18 Correct error messages | **PARTIAL** | typed categories observed (`provider_rate_limit`, `provider_timeout`, 401/403/404/429 statuses); UI copy for these cases was not driven |
| B19 Provider works after restart | **PASS** | the post-restart Course Factory run made 14 provider calls through `sub2api_standalone`, each 200 |
| B20 No secrets in traces | **PASS** | `api_key: "***"`; the synthetic key string is absent from `/api/settings`; network log shows no credential-bearing URL |

## 5. The commit failure (precise)

Sequence observed in the browser network log while configuring the new provider:

```
POST /api/settings/test-provider   200
POST /api/settings/test-provider   200
POST /api/settings/test-provider   200
PUT  /api/settings/draft           200
POST /api/settings/apply           200
GET  /api/system/status            200
```

Yet after a reload only the API-created profile persisted, and the new card still
read “Not saved · Unsaved changes”. So either the draft did not include the newly
created connection, or `apply` applied a different selected profile than the
form. This is a UI/state-plumbing defect in the settings page, reproducible, and
it is what blocks B8–B11. It is **not** a Sub2API provider defect: the same
provider configured through `POST /api/settings/apply/provider` persists and
serves traffic (see the Course Factory evidence).

## 6. Course Factory 20-step result (API run, labelled)

Executed against the same isolated backend through its real HTTP API with a
deterministic Sub2API-shaped gateway; provider configuration went through the
admin settings API.

| Step | Result |
| --- | --- |
| 1–2 approve provider and model | PASS (`test-provider` + `apply/provider`, masked key) |
| 3 create course | PASS (`201`, `course_9e81bf430160466f`) |
| 4–5 upload + parse source | PASS (2-page synthetic PDF, pages 2/2, ratio 1.0) |
| 6–7 grounded outline + evidence | PASS (2 modules, 4 citations verified server-side) |
| 7b approve detected structure | PASS (extra gate required before outline approval) |
| 8 approve outline | PASS (`outline_approved`) |
| 9–11 lessons + approvals | PASS (`l_m1`, `l_m2` → `ready_for_publication`) |
| 12 practice before publish | PASS (refused: `404 not_published`) |
| 13 publish | PASS (`published`, revision 1) |
| 14 generate practice | PASS (1 proposed / 1 accepted; first attempt rejected `hints_missing`) |
| 15 questions + evidence | PASS (3 options, page-1 citation) |
| 16–17 learner access to the course | **BLOCKED** — course stores are account-scoped and no cross-account course endpoint exists in this build |
| 18 usage ledger | PASS (14 reservations, 14 `llm_calls`, 14 provider requests, one per reservation) |
| 19–20 restart + persistence | PASS (course published, lessons approved, draft present, provider active) |

Ledger per call: `333` tokens, `usage_source=provider_reported`, `estimated=0`,
`dispatch_state=intent`, `settled`; total `4662`.

**Open attribution gap:** those reservations recorded `user_id=local-admin`
rather than the authenticated author's id — the identity context is not bound in
the generation worker path. Real for multi-user deployments; not fixed here.

**Not a team-service run:** the gateway was a protocol double. The team-service
matrix is in `LERNFARO_C19R2_TEAM_DEPLOYMENT_READINESS.md`.

## 7. What this does and does not establish

* Establishes: the real admin UI can create a Sub2API provider, test its
  connection (200), mask the credential, and the Product persists and uses such
  a profile across restarts; learners cannot reach provider settings.
* Does not establish: that the UI can commit and discover models for a
  newly-added provider (B8–B11), nor the UI copy for rejection paths.
* Does not establish any real-provider billing behaviour.
