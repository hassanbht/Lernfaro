# Authentication, resource authorization and multi-user isolation

Status: **Phase 4.4 and 4.4.1 (section 10) — implemented in the worktree (uncommitted)**, on top of HEAD `a31d8262…`
(`main`, tag `v1.6.15`) and the uncommitted work of Phases 1.4–4.3. This document describes what the
code does now, what the tests prove, and what is deliberately **not** claimed. It is not legal advice and
does not state that the product is ready for commercial release (see
[COMMERCIAL_READINESS_AUDIT.md](COMMERCIAL_READINESS_AUDIT.md), section 17).

Production security defaults (startup gate, CORS/cookies, execution isolation, external-provider
deny-by-default) are described in [PRODUCTION_SECURITY_AND_EGRESS.md](PRODUCTION_SECURITY_AND_EGRESS.md)
and are unchanged by this phase.

---

## 1. What changed in one paragraph

A signed token used to be enough: its `role` claim decided admin rights, the account store was not
consulted, and `disabled` was never enforced. Now every protected HTTP request, WebSocket admission and
long-lived WebSocket message re-resolves the account from the account store, so deleted, disabled and
demoted users lose access on their very next operation. When no identity is bound, code no longer
silently becomes the local administrator in multi-user or production deployments; deployment-level work
runs as an explicit, named system actor. Knowledge-base task logs, progress channels and background
tasks are bound to the account that created them, six reading routes that skipped the learner's
assigned-material rule now apply it, and an attachment URL on a shared attachment root requires the
caller to own the session.

---

## 2. Authentication flow (as implemented)

| Step | Where | What happens |
| --- | --- | --- |
| Settings | `auth.json` → `services/auth.py` constants `AUTH_ENABLED`, `AUTH_SECRET`, `TOKEN_EXPIRE_HOURS` | read once at import; a restart is needed to change them. Production refuses to start with auth off or no secret (Phase 4.3). |
| Login | `POST /api/auth/login` → `authenticate()` | bcrypt check of the stored hash. **A disabled account is refused with the same answer as a wrong password.** |
| Issue | `create_token()` | HS256 JWT (python-jose) with `sub` (username), `uid` (account id), `role`, optional device-credential claims, `iat`, `exp` (default 24 h). The token format is unchanged. |
| Transport | cookie `dt_token` (HttpOnly) or `Authorization: Bearer` (HTTP); `?token=` or the cookie (WebSocket) | unchanged. |
| Verify | `_verify_token()` | signature and expiry; device-bound tokens also validate the device credential. Returns the token's *claims* only. |
| **Revalidate** | `decode_token()` → `revalidate_payload()` → `current_account()` | looks the account up in the account store **on every call** and returns the identity with the *current* role. See section 3. |
| Install | `require_auth` / `ws_require_auth` → `_install_current_user()` → `user_from_token_payload()` | binds a `CurrentUser` (id, username, **current** role, scope) in a `ContextVar` for this request/socket only. |
| Authorize | `require_admin`, `require_learning_surface`, per-resource checks | decide from the installed identity. |

`decode_token` is the single entry point for the HTTP dependency, WebSocket admission, `/api/auth/status`
and session-handoff completion. A caller cannot obtain claims without the revalidation step.

---

## 3. Current-account revalidation

### 3.1 Rule

The signed token proves only that this service issued it. The account store
(`data/system/auth/users.json`, plus the in-memory bootstrap admin from `auth.json`) is the **single
source of truth for existence, enablement and role**.

| Situation | Result | HTTP | WebSocket |
| --- | --- | --- | --- |
| No credential | refused | 401 `Not authenticated` | close 4001 |
| Malformed, forged (wrong secret), expired, no subject | refused | 401 `Invalid or expired token` | 4001 |
| Account deleted | refused on the next call | 401 (same body as above) | 4001 on admission; 4001 on the next message of an open socket |
| Account disabled | refused on the next call; re-enabling restores access | 401 | 4001 |
| User name deleted and re-created (different account id) | old token refused | 401 | 4001 |
| Token `uid` does not match the stored account | refused | 401 | 4001 |
| Demoted (`admin` → `user`) | token still carries `admin`; **ignored**; request runs as `user` in the private user scope; admin routes answer 403 | 403 on admin routes | connects as `user` |
| Promoted (`user` → `admin`) | takes effect without a new token | — | — |
| Token role claim absent, unknown or inflated | the stored role is used | — | — |
| Account store unreadable | **neither authorized nor unauthorized**: fail closed | **503** + `Retry-After` | close 1013 (try again later) |
| PocketBase backend unreachable | same as above | 503 | 1013 |

Errors never contain the token, the signing secret, account fields or the underlying exception text; the
unavailable-store log line carries only the exception class name (tested).

### 3.2 Role source of truth

`current_account()` reads the record by (username, id) and applies `normalize_role()` (least-privilege:
an unknown or corrupted role degrades to `user`). The role in the token is used for nothing. The
resulting role decides both authorization **and the workspace scope**: a demoted admin is bound to
`data/users/<uid>`, not to the shared admin workspace.

### 3.3 Bounds of revocation (no schema change was made)

* **Local account store (default): immediate** — the next protected operation.
* **PocketBase mode:** the token is validated against PocketBase (`auth-refresh`) and cached for
  `_TOKEN_CACHE_TTL = 60 s`; a deleted or disabled PocketBase record stays effective for up to 60 s. The
  role is PocketBase's `role` attribute. PocketBase mode remains documented as single-user.
* **Token revocation (Phase 4.5):** each account carries a `token_version` integer. Every issued JWT
  includes the current `token_version` (`tv` claim). Protected operations revalidate the token against
  the account's current `token_version`; a mismatch is denied. `logout` increments the account's
  `token_version` (invalidating all outstanding tokens for that account) in addition to clearing the
  cookie. Password changes (`set_password`, including guardian credential reset) increment
  `token_version`. Disabling or deleting an account invalidates its tokens; re-enabling does **not**
  restore a token issued before the disable. Account-store failures fail closed. PocketBase mode is
  unchanged (up to 60 s cache).
* Long-lived WebSockets re-check the account before acting on each **message** (unified chat socket,
  partner socket, partner-group socket). Streams that are one request long (question generation, quiz
  judge, mastery, book streams, KB progress) check once at admission; an in-flight stream is not cut when
  the account is deleted mid-stream.
* The account file is read on each check (no cache), so there is no authorization cache whose lifetime
  could outlast a revocation.

---

## 4. Identity context: no implicit administrator

### 4.1 Policy

`get_current_user()` used to return `local_admin_user()` whenever no identity was bound. Now:

| Deployment | No identity bound |
| --- | --- |
| `AUTH_ENABLED=false` and not production (single-user local run) | the local admin, as before — there is exactly one operator |
| `AUTH_ENABLED=true` **or** `ENVIRONMENT=production` | `MissingIdentityError` (a `PermissionError`); no privilege is granted |

The same rule applies to `user_from_token_payload(None)` and `_install_current_user(None)` (a request
without credentials in an auth-enabled deployment answers 401; it never installs the local admin), and to
`current_owner_id()` / `get_owner_secrets_dir()` (an unidentified caller does not receive the
administrator's stored credentials).

Workspace **path** resolution (`get_account_path_service()`) is strict only **while serving**: process
start-up (settings bootstrap, logging, import-time constants) legitimately runs before any account exists
and uses the deployment's own paths; once the lifespan reports ready, an unidentified caller in a
production/auth-enabled deployment gets `MissingIdentityError` instead of the shared admin workspace. This
was exercised end to end in a real production-mode boot (section 9.3).

### 4.2 Request and WebSocket context

* `require_auth` and `ws_require_auth` bind the identity for that request/socket only.
* HTTP handlers run in their own task context, so nothing leaks across requests; WebSocket handlers
  reset the context in `finally`.
* Failed credentials install **no** identity (a request cannot inherit the previous user's or an
  administrator's).
* Tested: sequential requests of different users, reset after success and after an exception, reset of the
  WebSocket binding, a public route reached after an admin request sees no identity, a plain thread does not
  inherit the request identity.

### 4.3 Named system actors (the only non-human identities)

`system_actor(purpose)` binds a `CurrentUser` named `system:<purpose>` with the admin **workspace scope**
(where deployment state lives) — it is not a person and not an account. Allowed purposes are a fixed
set; adding one is a security decision:

| Purpose | Used by | Notes |
| --- | --- | --- |
| `api-lifespan` | the FastAPI lifespan (start-up, background supervisors, migrations) | request and WebSocket tasks are **not** spawned from it and do not inherit it |
| `bootstrap` | `ensure_runtime_settings_files()` at process start | only when nothing is bound yet |
| `cli` | `deeptutor_cli.main.main()` | the CLI runs on the operator's host with direct access to the data directory; `deeptutor serve` drops it (`detached_identity()`) before starting the in-process server |

Properties (all tested): unknown purposes are rejected; a system actor **cannot be entered from a
user-scoped context** (a handler cannot escalate through a service); the identity is reset on exit and on
exceptions; system actors resolve deployment-level paths exactly as the old fallback did (needed by
`deeptutor init --home`). `MissingIdentityError` is raised instead for any other caller.

Retained, explicit escalations (not new, not general-purpose): `get_admin_skill_service()` reads the
shared administrator skill catalog under `user_context(local_admin_user())`; the schedulers, cron and
GitHub sync run per-owner work inside `user_context` / `set_current_user(owner)`. `GitHubSourceSyncService`
still defaults its owner to the local admin. These are listed in section 8.

### 4.4 Background work carries its creator and is re-checked

* `asyncio` tasks copy the context **of their creator at creation time**, not of "the most recent user"
  (tested with two users and an orphan task).
* Knowledge-base initialization, upload processing and re-index tasks capture the creating `CurrentUser`
  and, when they run, call `revalidated_actor()`: a deleted, disabled or unreadable account **fails the
  task** (`status=error`, `failed` event with `error_code=account_unavailable`, nothing processed); a
  demoted account runs with its *current* role and scope.
* The cron chat executor re-resolves the job owner before touching the session store.
* The web-source scheduler no longer schedules work for an account that no longer exists or is disabled
  (its queued jobs are reconciled away; its files are left untouched).
* PocketBase accounts and partner synthetic users have no local account record and are passed through
  (partner ownership is checked by the partner layer).

---

## 5. Resource ownership and sharing

### 5.1 Ownership model (unchanged; there is still no owner column)

Ownership is **where the data lives**: `data/users/<uid>/…` for ordinary accounts, `data/…` (the admin
workspace) for administrators. A resource id is only meaningful inside the caller's scope, so changing an
id in a request resolves under the caller's own root and finds nothing (404). This is a path-scoping model,
not a per-row ACL; it is only as strong as the scope binding of the request, which is exactly what
revalidation (section 3) and the identity policy (section 4) protect.

Explicit sharing that exists:

| Mechanism | What it grants | Where |
| --- | --- | --- |
| Admin KB assigned to a user (grant) | **read-only** access to that KB; write → 403; other users and ungranted names → 403 | `multi_user/knowledge_access.py` |
| Learner reading assignment | the learner's `reading.material_ids` allowlist (`assert_learning_material`) | `multi_user/learning_access.py`, `api/routers/reading.py` |
| Books, guardians | per their own access modules (unchanged) | `multi_user/book_access.py`, `guardians.py` |

There is **no user-to-user sharing** of reading materials or knowledge bases.

### 5.2 Administrators vs content owners

* An administrator is **not** the owner of a user's private content: an admin's library is the admin
  workspace, an admin cannot resolve a user's private KB by name (404), and an admin cannot stream a user's
  task logs (404). Tested.
* Administrative operations (user management, grants, catalogs, partners) stay behind `require_admin`;
  they are not content access.
* **Unresolved owner decision (D-7 / CR-19): all admin accounts share one workspace (`data/`).** Preserving
  per-admin private ownership requires splitting that root per admin and migrating existing data; neither was
  done and nothing was inferred. Until decided, admins can read each other's admin-workspace content.
* **No support-impersonation mechanism exists or was added.** Delegated support access needs an explicit,
  auditable, owner-approved design (consent, scope, expiry, audit record).

---

## 6. Authorization inventory (changed in this phase)

| Operation | Entry points | Before | Now | Tests |
| --- | --- | --- | --- | --- |
| Account validity and role | every `Depends(require_auth)`, `require_admin`, `/api/auth/status`, handoff, all 9 WebSocket routes | token claims | current account (`decode_token`) | `test_account_revalidation.py`, `test_ws_account_authorization.py` |
| Login | `authenticate()` | disabled ignored | disabled refused | `test_account_revalidation.py` |
| Missing identity | `get_current_user`, `user_from_token_payload`, `_install_current_user`, owner/secret/path resolvers | local admin | fail closed (strict mode) | `test_request_identity_isolation.py` |
| KB task log stream | `GET /api/knowledge-bases/tasks/{task_id}/stream` | any authenticated user; `ensure_task` created a buffer for any id | owner only; unknown/foreign/ownerless → 404, nothing created; admin gets no implicit access | `test_kb_task_stream_isolation.py` |
| KB task ids | `TaskIDManager.generate_task_id` | dedup key shared by accounts | bound to the owner; two owners never share an id | same |
| KB progress channel | `ProgressTracker` → broadcaster; `WS /ws/knowledge-bases/{kb}/progress` | keyed by bare KB name, process-wide | keyed by catalog path + name | same |
| KB progress WS `task_id` | same WS | another account's task state/error text could be replayed | foreign task id → error frame, no subscription, no details | same |
| KB init / upload / re-index tasks | `run_initialization_task`, `run_upload_processing_task`, `run_reindex_task` | ran as the captured user, whatever the account's state | owner revalidated at run time | same |
| Reading: revisions, revision units, media list, media file, EPUB pairings (list, delete) | `reading.py` | caller root only | assigned-material rule (`assert_learning_material`; pairings filtered/checked by the materials they name) | `test_reading_material_authorization.py` |
| Reading: every `/materials/{id}/*` route | `reading.py` | — | AST test fails if a new material route lacks the rule | same |
| Cron chat job | `services/cron/executor.py` | owner never re-checked | account re-resolved; unavailable → job error, store untouched | `test_request_identity_isolation.py` |
| Web-source schedule | `services/web_source/scheduler.py` | any directory under `users/` | only active accounts | `test_request_identity_isolation.py` (scheduler and `account_active`) |
| Attachments on a shared root | `GET /files/attachments/{sid}/{aid}/{file}` | session id was the only boundary | session must exist in the caller's own session DB when `chat_attachment_dir` is set | `test_attachment_authorization.py` |
| WebSocket messages | `unified_ws`, `partners`, `partner_groups` | identity checked at handshake only | account re-checked before each message; closed with 4001 | `test_ws_account_authorization.py` |
| PocketBase token validation | `validate_pb_token` | any error → "invalid" | rejected token → invalid; outage → unavailable (503) | `test_account_revalidation.py` |
| Course resources (Phase 4.4.1; feature removed upstream in v1.7.0) | `/api/courses/resource-candidates`, `POST /api/courses/{id}/resources`, course state | learner could list/attach unassigned or out-of-surface resources | policy-filtered index; attach resolves through it (403 otherwise) | `test_course_authorization.py` |
| MarginNote 4 session routes (Phase 4.4.1) | `/api/marginnote4/{pair,devices,status}` | `require_auth` only (a learner reached them) | `require_learning_surface` | `test_marginnote_device_binding.py` |
| API docs / schema (Phase 4.4.1) | `/docs`, `/redoc`, `/openapi.json` | public | not mounted in production | `test_api_docs_policy.py` |

Verified-unchanged (existing mechanism, now covered by cross-user tests): KB raw / preview / visual /
source-page / delete / retry / cancel / progress-clear / indexing-run routes resolve through
`resolve_kb` / `_writable_kb` inside the caller's catalog; reading original/raw/render/export/annotations/
position/bookmarks/delete resolve inside the caller's reading store; lesson `SourceRef`s are authorized by
the KB resolver, so a copied reference with the right digest is not a capability; learning state roots are
per account (`test_resource_authorization_isolation.py`, `test_reading_material_authorization.py`).

---

## 7. WebSocket, task-stream and background-task authorization

* **Admission:** `ws_require_auth` keeps the Phase 4.3 Origin check (foreign origin → 4003 in production),
  then resolves the account like HTTP. Unauthenticated, invalid, deleted, disabled → 4001; unreadable
  account store → 1013.
* **In session:** `ws_session_valid(ws)` re-checks the account before each message of the long-lived
  sockets. A closed session reveals nothing.
* **Resources:** a socket resolves resources through the same scoped resolvers as HTTP, so a message
  cannot name a resource outside the caller's scope. The KB progress socket refuses another account's
  `task_id` without echoing any state.
* **Task streams/logs:** bound to the creating account (section 6). Cancel, retry, progress-clear and
  status routes address the KB through the caller's own catalog, so they cannot reach another account's KB
  or its indexing run.
* **Not bound to an owner yet (needs Phase 4.5 persistence):** KB task *status* is in-process memory; after
  a restart an in-flight task is orphaned and its stream is 404.

---

## 8. Remaining and unresolved items

| Item | Why it remains | Needed |
| --- | --- | --- |
| Shared admin workspace (D-7, CR-19) | per-admin ownership needs a data-layout decision and migration | owner decision; Phase 4.5 |
| No per-row owner metadata (reading catalog, KB manifests, tasks) | path scoping only; legacy data under a directory is owned by that directory by convention, never by guesswork | owner/tenant columns + migration framework (CR-09) |
| Legacy resources without ownership | a directory not registered in the caller's catalog is **not adopted** (404); admin-workspace data stays admin-only | inventory + data decision; no bulk reclassification was done |
| Token revocation for active accounts (logout, password change) | needs a token-version field | Phase 4.5 |
| MarginNote 4 device bridge | device tokens are not bound to the pairing account (no owner column on `mn4_devices`), so they survive its disabling/deletion. Phase 4.4.1: pairing is deployment-store only, tokens never reach an account scope and are not user credentials; the session routes now carry the learner surface guard (section 10.5) | owner column on `mn4_devices` (schema; Phase 4.5) |
| Course resources vs learner policy | **closed in Phase 4.4.1**: a learning account is offered/attached only resources its policy allows (section 10.4) | — |
| Per-request identity for the Python SDK | an SDK embedder in an auth-enabled/production deployment must bind an identity (or a `system_actor`) | documented |
| Explicit retained escalations | `get_admin_skill_service()`, schedulers/cron/GitHub sync owner contexts, `GitHubSourceSyncService` default owner = local admin | review in Phase 4.5/4.6 |
| `/docs`, `/redoc`, `/openapi.json` are unauthenticated | **closed for production in Phase 4.4.1**: not mounted under the production policy; development keeps them (section 10.6) | — |
| Cross-site CSRF | production keeps `SameSite=Lax`; no CSRF token exists | unchanged from Phase 4.3 |
| Login brute force (CR-12), 5xx detail leakage (CR-07) | not in this phase | later phases |

Unauthenticated HTTP surface (generated from the real app, 690 routes, 9 WebSockets all authenticate in
the handler): `GET /`, `/health/live`, `/health/ready`, `/docs*`, `/redoc`, `/openapi.json` (development only since Phase 4.4.1),
`GET /api/settings/ui`; `/api/auth/{login,logout,register,status,is_first_user,device-login,
session-handoff/exchange,session-handoff/complete,openai-codex/callback}` (each carries its own
credential/ticket/state check); `POST /api/marginnote4/{sync,heartbeat}` (device token); `/api/plugins/*`
(each route authenticates inside its own dependency wrapper, admin routes call `require_admin`).

---

## 9. Tests

All commands use `PYTHONDONTWRITEBYTECODE=1 <venv>\Scripts\python.exe -m pytest -p no:cacheprovider -q -rfEs <files>`
(the Phase 3.11 venv, Python 3.12.0, pytest 9.1.1), run sequentially. Tests create their own accounts in a
temporary store (`auth_world` fixture); no real data, provider or network was used.

### 9.1 New and changed tests

| Group | Files | Exit | Result |
| --- | --- | --- | --- |
| 1 central authentication / user resolution | `tests/multi_user/test_account_revalidation.py`, `tests/api/test_auth_contextvar.py`, `tests/api/test_session_handoff.py`, `tests/api/test_auth_logout_cookie.py` | 0 | 49 passed |
| 2 account disable / delete / demotion / re-creation (`-k` slice over three files) | account revalidation, WebSocket authorization, identity isolation | 0 | 34 passed, 49 deselected |
| 3 request-context and background-task identity | `tests/multi_user/test_request_identity_isolation.py` | 0 | 30 passed |
| 4 KB task stream, progress channels, task operations | `tests/multi_user/test_kb_task_stream_isolation.py`, `tests/api/test_knowledge_progress_ws.py` | 0 | 29 passed |
| 5 reading ownership and attachments | `tests/multi_user/test_reading_material_authorization.py`, `test_attachment_authorization.py` | 0 | 65 passed |
| 6 KB / lesson-source / derived content across accounts | `tests/multi_user/test_resource_authorization_isolation.py` | 0 | 43 passed |
| 7 WebSocket authentication and authorization | `tests/multi_user/test_ws_account_authorization.py` | 0 | 21 passed |
| 8 Phase 4.3 regression | `tests/services/security`, `tests/services/sandbox/test_production_exec_isolation.py`, `tests/test_production_build_egress.py`, `tests/test_fork_release_containment.py`, `tests/test_release_workflow_guards.py` | 0 | 169 passed |
| 9 focused union | the 7 new files plus `test_session_handoff.py`, `test_partners_router.py`, `test_knowledge_progress_ws.py`, `test_auth_contextvar.py` | 0 | 283 passed (1 warning) |

Group 9 reported one pytest warning; its text was not captured before the environment was lost (see
9.5), so it is not characterised here.

Files changed by this phase in `tests/`: `tests/multi_user/conftest.py` (new `auth_world` fixture: real
accounts and real signed tokens over the isolated store), `tests/api/test_session_handoff.py` and
`tests/api/test_partners_router.py` (two fixtures that minted tokens for accounts that never existed now
create real ones; assertions unchanged).

### 9.2 Mutation check (in memory; no source file modified)

Each control was disabled in turn and its test file re-run; every mutation was caught:

| Control disabled | Test file | Failures |
| --- | --- | --- |
| token claims trusted again (no revalidation) | `test_account_revalidation.py` | 13 of 32 |
| login ignores `disabled` | same | 3 of 32 |
| unset identity falls back to admin | `test_request_identity_isolation.py` | 13 of 30 |
| strict path resolution while serving off | same | 1 of 30 |
| task-stream owner check removed | `test_kb_task_stream_isolation.py` | 5 of 23 |
| progress channel = bare KB name | same | 4 of 23 |
| task ids shared across owners | same | 6 of 23 |
| background task owner not revalidated | same | 2 of 23 |
| learner assignment rule removed from the reading routes | `test_reading_material_authorization.py` | 16 of 59 |
| WebSocket per-message revalidation removed | `test_ws_account_authorization.py` | 4 of 21 |
| shared-root attachment session check removed | `test_attachment_authorization.py` | 2 of 6 |

Eleven of eleven caught. (A first run of the task-stream mutation hung because the test requests would
wait forever for events once the check was gone; the tests now emit a terminal event so a regression
fails instead of hanging.)

### 9.3 Production-mode boot, isolated home

`DEEPTUTOR_HOME` in a temporary directory (no project data), `ENVIRONMENT=production`, auth enabled,
`cookie_secure`, one https origin, explicit bind. The real application started through its lifespan and
a test client exercised it: **17 of 17 checks passed** — start-up and strict resolution armed;
unauthenticated 401; login of two accounts; authenticated KB and reading lists; a non-admin refused on an
admin route; an unknown task stream 404; a **disabled account refused on its next call with the same
cookie and restored on re-enable**; a **deleted account refused**; a foreign-Origin WebSocket refused
(4003); an unbound `get_current_user()` refused. No `MissingIdentityError` appeared in the boot log. The
probe was re-run on the final code after the last edit.

### 9.4 Regression sweeps and known failures

Run on the final code, sequentially (`-p no:cacheprovider -q -rfEsx`):

| Sweep | Result | Classification |
| --- | --- | --- |
| `tests/multi_user` (exit 1, 450.8 s) | 596 passed, 2 failed, 3 warnings | the two `test_kb_move.py` tests fail on the pristine HEAD export too (Windows path length, recorded in Phase 4.0) |
| `tests/api` (exit 1, 214.5 s) | 1026 passed, 25 failed, 23 skipped, 7 warnings | 16 `test_unified_ws_turn_runtime.py` fail identically on the pristine export (workspace folder not writable/missing on this host); 1 `test_subagents_router.py` is the Phase 4.3 baseline (Windows `/tmp`); 7 `test_partners_channel_schema.py` import the `telegram` channel and the SDK is not installed; 1 `test_plugins_router.py` **was not compared** (see below) |
| `tests/app tests/cli tests/config tests/architecture` (exit 1, 823.2 s) | 188 passed, 9 failed, 1 skipped | the 9 `tests/app` failures fail identically on the pristine export; `test_agent_setup` passes (it failed once during the phase — a real regression, fixed) |
| `tests/services` without three optional-SDK modules (exit 1, 861.0 s) | 5483 passed, 58 failed, 83 skipped, 12 warnings, 22 subtests passed | 46 failures are in files whose failing set was proven identical to the pristine export in an earlier run (`test_argv_exec` 26, session/workspace/migration, two sandbox tests, two channel tests); **12 failures in other service directories were not compared** (see below) |
| impacted services/reading/knowledge group, before the last edits (exit 1, 211.3 s) | 2510 passed, 51 failed, 34 skipped | the 48 non-security failures are the identical test-id set on the pristine export; the other 3 were an import raced against an edit made while that run was in progress, and pass in isolation (32) and in group 8 |

### 9.5 Not verified (exact blockers) — superseded by section 10.3

Phase 4.4.1 rebuilt a disposable test environment and re-checked every item below; see sections 10.1–10.3.
The text that follows is the Phase 4.4 record, kept unchanged.

* **The test environment was lost mid-phase.** After the sweeps above, the session scratchpad (the
  pristine `git archive HEAD` export, all scripts and raw outputs) and most of the Phase 3.11 virtual
  environment (`Lib/` and `pyvenv.cfg`; pytest and its plugins lived there) were deleted by something
  outside this session. No `pytest` exists on the machine's Python 3.12, and the safeguards for this phase
  forbid installing packages, so **no test could be run after that point**. The pristine export was
  re-created (read-only `git archive`), but nothing could be run against it.
* Consequently **not compared with the pristine export**: the single `test_plugins_router.py` failure
  and the 12 `tests/services` failures outside the earlier-compared directories (by inspection they
  concern the plugin worker subprocess and service directories this phase did not touch, and all tests
  run with authentication off, where behaviour is unchanged — but this is **not proven**).
* **Not completed:** a combined sweep of `tests/runtime`, `core`, `capabilities`, `book`, `agents`,
  `tools`, `partners`, `integration`, `logging`, `i18n`, `reading`, `knowledge` hit its 40-minute limit
  at about 47 % and was killed; its per-directory re-run could not start because of the lost
  environment. `tests/reading` and `tests/knowledge` were last run before the final edits (see above).
* The repository is **not** claimed to be green. Restoring a test environment (pytest and the Phase 3.11
  plugins) needs an explicit decision to lift the no-install safeguard.

---

## 10. Phase 4.4.1 — stabilization, regression recovery and remaining access gaps

Status: implemented in the worktree (uncommitted). No schema, token-format, dependency, Docker, compose or
stored-data change; nothing staged, committed, fetched or pushed; no provider approved.

### 10.1 Validation environment (disposable, outside the repository)

| Item | Value |
| --- | --- |
| Environment | `%USERPROFILE%\dt441-testenv` (venv created with `--system-site-packages`, so the application's own dependencies are read from the system Python 3.12 and never modified) |
| Creation | `python -m venv --system-site-packages %USERPROFILE%\dt441-testenv`, then `<venv>\Scripts\python.exe -m pip install pytest pytest-asyncio` (installed into the venv only) |
| Python / pytest | 3.12.0 / pytest 9.1.1, pytest-asyncio 1.4.0, pluggy 1.7.0, iniconfig 2.3.1 |
| Application dependencies seen | fastapi 0.149.0, starlette 1.9.0, pydantic 2.14.1, httpx 0.28.1, python-jose 3.5.0, bcrypt 5.0.0, PyMuPDF 2.0, anyio 4.15.1 |
| Not installed (optional SDKs) | `telegram`, `slack_sdk`, `lark_oapi`, `uvloop` — their tests fail or are skipped on every tree |
| Logs, pristine export | `%USERPROFILE%\dt441-work\logs`, `%USERPROFILE%\dt441-work\pristine` (`git archive HEAD`, local only) |
| Invocation | `PYTHONDONTWRITEBYTECODE=1 <venv>\Scripts\python.exe -m pytest -p no:cacheprovider -q -rfEsx <files>`, sequential, foreground/background one at a time |

**Isolated runtime home (important correction).** The test suite does not isolate every test from the
default runtime home (`data/user` of the checkout). Broad sweeps run against the real home wrote into it
(`chat_history.db` and a workspace registry holding a stale binding to a deleted pytest temp folder). That
stale binding made 9 tests in `tests/services/session` and `tests/services/embedding` fail only on this
checkout, and was also behind the 16 `test_unified_ws_turn_runtime` failures recorded in Phase 4.4 (they
pass under an isolated home). Every Phase 4.4.1 sweep therefore runs with `DEEPTUTOR_HOME` pointing at a
fresh temporary directory initialised by the application's own `init_user_directories()`. The stale
registry entry and database in the checkout's `data/` were **not** modified or removed (stored data,
ignored by Git); it is recommended to run sweeps only with an isolated home.

### 10.2 Focused results on the final worktree

Isolated home, exit code 0 unless stated:

| Group | Result |
| --- | --- |
| 1 central authentication / token resolution | 49 passed, 1 warning |
| 2 deleted / disabled / demoted / expired / malformed / forged (`-k` slice) | 33 passed, 50 deselected |
| 3 request-context and background identity | 30 passed |
| 4 KB tasks, streams, progress | 29 passed |
| 5 reading and attachments | 65 passed |
| 6 KB / lesson-source / derived content | 43 passed |
| 7 WebSocket authentication and authorization | 21 passed |
| 8 Phase 4.3 production security and egress regression (now includes the new docs-policy file) | 174 passed (169 + 5) |
| 9 focused union of the Phase 4.4 new and changed tests | 283 passed, 1 warning |
| 10 Phase 4.4.1 additions plus the existing course and MarginNote suites | 88 passed, 1 xfailed (the strict xfail is the MarginNote binding gap, 10.5) |

Runs against the real home before this correction gave the same counts for groups 1–9 (283 passed in the
union).

### 10.3 Previously unverified failures, re-checked against pristine `HEAD`

Method: run the failing files on the current worktree and on a `git archive HEAD` export, same
environment, isolated homes, and compare the exact failing test-id sets (not only exit codes).

| Previously unresolved | Result |
| --- | --- |
| `tests/api/test_plugins_router.py::test_real_wheel_http_flow_uses_managed_worker_subprocess` | fails on both trees with the same `PluginLifecycleError: isolated dependency install exited 1` — **matches pristine** |
| 12 `tests/services` failures not compared in Phase 4.4 | `tests/services` re-run (59 failed, 5487 passed, 83 skipped, 3 collection errors); of the failing files, **50 failing ids identical on pristine** (sandbox argv/Windows, workspace/data-migration, CLI-app installer, memory snapshot, sqlite store, MCP OAuth, parsing cache, channel tests); **9 current-only failures were the stale-home artifact above** and pass under an isolated home (95 passed); the 3 collection errors are the missing `telegram`/`slack_sdk`/`lark_oapi` SDKs |
| Unfinished sweep: `runtime`, `core`, `capabilities`, `book`, `agents`, `tools`, `partners`, `integration`, `logging`, `i18n`, `reading`, `knowledge`, `plugins`, `scripts`, `utils`, `video_learning`, `visualizers`, `textbook_struct` | run per directory; 62 failed + 3 errors across 29 test files; **the 65 failing/erroring ids are identical on pristine** (zero current-only, zero pristine-only) |
| `tests/multi_user` | 2 failed, 621 passed, 1 xfailed — the two `test_kb_move.py` failures also fail on pristine (Windows path length) |
| `tests/api` | 9 failed, 1042 passed, 23 skipped — 7 `test_partners_channel_schema.py` (missing SDK), `test_plugins_router.py` (pristine-identical), `test_subagents_router.py` (pristine-identical) |
| `tests/app`, `cli`, `config`, `architecture` | 5 failed, 192 passed, 1 skipped — the 5 `tests/app` failures are identical on pristine |
| `tests/services/test_courses.py::test_course_registry_round_trip_and_atomic_persistence` | failed once inside a combined run, passes alone 3 of 3 on both trees; `courses.py` and the test are unchanged — a timer-resolution ordering flake (equal `created_at` falls back to name order on Windows), **not a Phase 4.4 regression** |

No Phase 4.4 regression was found in this re-check, so no production change was made to fix one. The
repository is still **not** claimed to be green: the failures above are baseline failures (Windows paths and
modes, missing optional SDKs, a pip install in the plugin test) that were left alone.

### 10.4 `/api/courses` authorization contract (removed upstream)

> **Removed in the HKUDS v1.7.0 integration (2026-10-31).** Upstream deleted the Courses API,
> pages and the `course_study` capability (HKUDS `28c11e2a`), so the hardening below and
> `test_course_authorization.py` went with them. Kept here as a record of the contract
> that applied while the feature existed. See `UPSTREAM_SYNC.md`.

Courses are stored in the caller's own workspace, so another account (including an administrator) can
neither list nor open a course by id (404) — verified with two real accounts and an admin. The open gap was
the *learning-account* policy: the route sits on the `reading` surface and a course could list and attach
resources the learner was never assigned.

Contract now (`courses_state._apply_learning_policy`, `routers/courses.attach_course_resource`):

* An account **without** a learning policy is unchanged (its indexes already resolve inside its own scope;
  attach accepts any reference, as before).
* A **learning account** is offered, and may attach, a resource only if its policy allows it:
  `knowledge_base` and `reading_workspace` need the `reading` surface, `book` the `books` surface,
  `notebook` and `mastery_path` the `chat` surface; `partner` and `partner_group` are never offered (the
  learner policy removes partners from every turn already).
* A reading workspace is offered only when **every** material in it is assigned to that account.
* Attach resolves the reference through the same policy-filtered index; an unknown or unassigned id →
  403. A reference attached before an assignment was narrowed is reported `available: false` with no detail.
* A policy that cannot be read fails closed (empty index). No schema, sharing rule or public catalogue was
  introduced.

Tests: `tests/multi_user/test_course_authorization.py` (18) — two accounts + admin privacy, candidate
isolation, assigned vs unassigned vs mixed vs unknown workspace, kinds outside the policy, surface-gated
notebooks, narrowed assignments, unrestricted behaviour unchanged. Three mutations (index filter, workspace
material check, attach check) are each caught.

### 10.5 MarginNote 4 device tokens: decision

Facts from the code: a device token authenticates only `POST /api/marginnote4/sync` and `/heartbeat`, against
the deployment's default store (`PathService.get_instance()`); pairing is refused (501) for any account whose
own workspace is not that store, so an ordinary or learning account can never hold a token; the device
table (`mn4_devices`) has no owner column. A device token is not accepted as a user credential anywhere
(tested against the MarginNote session routes and `/api/courses`), and never reaches an account scope.

Change made (no schema): the session routes of the bridge (`/pair`, `/devices`, `/status`) were mounted with
`require_auth` only, so a restricted learning account could reach them (and create an MN4 store under its own
scope). They now carry `require_learning_surface` (403 for a learner; unchanged for others). Tested, with a
mutation check.

**Not fixed — needs Phase 4.5:** a token is not bound to the account that paired it, so it survives that
account's disabling or deletion. Binding needs an owner column on `mn4_devices` (a schema change) plus a
decision on re-pairing existing devices. The strict-xfail test
`test_device_token_stops_working_when_its_pairing_account_is_disabled` documents the intended behaviour and
will fail loudly once the binding exists.

### 10.6 API documentation in production

`FastAPI` is now built with `docs_url`, `redoc_url` and `openapi_url` set to `None` under the Phase 4.3
production policy (`production_mode()`, evaluated when the app module is imported, i.e. from the
`ENVIRONMENT` the process was started with); development keeps `/docs`, `/redoc` and `/openapi.json`.
No public documentation requirement was invented. Authorised operators obtain the schema offline from the app
object: `python scripts/export_frontend_contracts.py --output-dir <dir>` (it reads `app.openapi()` directly, not
over HTTP). `tests/services/security/test_api_docs_policy.py` (5): production mounts none of the three routes
and returns no schema; development serves all three (200); the offline schema still builds in production;
the policy helper follows the switch; the development schema contains no secret value, filesystem path or key
marker. The Phase 4.3 startup gate and Origin checks are exercised by group 8 (174 passed). Not mutation
checked against the old code (the Phase 4.3 production module does not exist in the pristine export); the
development test pins the pre-existing behaviour.

### 10.7 Route inventory (generated from the real app, 677 effective HTTP routes)

615 carry `require_learning_surface` (which authenticates and applies the learner surface policy), 14 carry
`require_admin`, 33 carry no dependency (health, docs in development, the auth endpoints that check their
own credential, MarginNote device routes, plugin routes that authenticate inside the handler), and 15 carry
`require_auth` only: `/api/auth/{session-handoff,device/heartbeat,profile*,avatar/{id}}` (the caller's own
account), `/files/outputs/*` and `/files/workspace-items/*` (resolve inside the caller's own scope; chat
artefacts), and `/api/file-preview/pdf` (checks the surface in the handler). Before this phase's fix the
MarginNote session routes were also in that last group.

### 10.8 Still open (unchanged by this phase)

* **Token invalidation for active accounts.** Logout and password change do **not** invalidate an already
  issued token; only deletion, disabling, demotion (role is re-read) and expiry take effect. Needs a token
  version (or equivalent) — a schema change — in Phase 4.5.
* **Ownership metadata.** No per-row owner column exists (reading catalog, KB manifests, tasks, MarginNote
  devices); ownership is path scoping. Legacy and ownerless resources are not adopted.
* **PostgreSQL and migrations.** Not started; all stores are still SQLite/JSON (CR-09).
* The shared admin workspace decision (D-7/CR-19), PocketBase revocation latency (≤ 60 s), retained explicit
  escalations, CSRF, brute-force limits (CR-12) and 5xx detail leakage (CR-07) as listed in section 8.
