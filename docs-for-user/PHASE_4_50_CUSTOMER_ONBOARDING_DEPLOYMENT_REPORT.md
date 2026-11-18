# Phase 4.50 — SmartTutor Customer Onboarding, Deployment Profiles & License-Enforced Provisioning

**Product:** SmartTutor (private customization of HKUDS/DeepTutor)
**Phase:** 4.50 — Customer Onboarding, Deployment Profiles & License-Enforced Provisioning
**Date:** 2026-11-08
**Author:** coding agent (OpenCode)

-- -

## 1. Fresh repository path, branch, HEAD and complete Git baseline

| Item | Value |
|---|---|
| Absolute Git root | `D:\Project\DeepTutor-Product` |
| Branch | `feat/phase-4.19-visual-tutor-foundation` |
| HEAD | `159ca107d29c826783a3c9a8a64b9862471c1bdf` |
| Remote `origin` | `git@github-personal:hassanbht/SmartTutor.git` (fetch + push) |
| Remote `upstream` | `https://github.com/HKUDS/DeepTutor.git` (fetch only; push = `DO-NOT-PUSH`) |
| Modified tracked files (baseline, pre-existing) | 75 |
| Untracked entries (baseline, pre-existing) | 604 |
| Staged files | 0 |

Branch/HEAD/remotes match the Phase 4.49 recorded values. No staging, commits, pushes, resets, cleans, force checkouts, or branch operations were performed. All pre-existing modified (75) and untracked entries are preserved.

**Server hardware:** Server procurement is deferred; no Ubuntu target server exists or is required. No model weights were downloaded and no local model benchmarking was performed.

-- -

## 2. Actual existing installation architecture

SmartTutor is installed as a single Docker container (or source checkout) with one persistent data tree:

| Layer | Implementation |
|---|---|
| Application packaging | `Dockerfile` (multi-stage: frontend builder + Python production image), `Dockerfile.runner` (sandbox sidecar) |
| Orchestration | `docker-compose.yml`, `docker-compose.dev.yml`, `docker-compose.ghcr.yml`, driven by `scripts/docker_compose.py` |
| Process supervision | supervisord (backend uvicorn + frontend Next.js standalone) |
| Runtime settings | `data/user/settings/*.json` via `RuntimeSettingsService` (`system`, `auth`, `integrations`, `model_catalog`, ...) |
| Auth / accounts | `deeptutor/services/auth.py` + `deeptutor/multi_user/identity.py` (SQLite JSON store under `data/system/auth`) |
| Storage layout | `deeptutor/multi_user/paths.py`: `data/` (admin), `data/users/<uid>`, `data/system`, `data/partners` |
| Health checks | `/health/live`, `/health/ready` (Docker HEALTHCHECK via `curl`) |
| First-run dirs | `deeptutor/services/setup/init.py` (`init_user_directories`) |
| Data volume check | `deeptutor/services/setup/data_volume.py` (entrypoint fail-fast writability probe) |
| Secrets | `data/system/user-secrets/<owner>` (not mounted into sandbox runner) |

No existing setup wizard, onboarding route, or first-run provisioning flow existed before this phase. The Docker entrypoint creates directories and exports settings to env, but there was no guided provisioning UI, no installation-identity display, no license activation entry point for first-run, and no setup-completion tracking.

-- -

## 3. Self-hosted and dedicated deployment support

Both approved deployment models are supported through the same installation image, distinguished only by the **deployment profile** selected during first-run provisioning:

| Profile | Enforcement default | Intended use |
|---|---|---|
| `development` | permissive | Local development only |
| `legacy_compatibility` | permissive | Existing installations upgraded to this phase (backward compatible) |
| `production_self_hosted` | enforced | Customer self-hosted commercial installation |
| `production_dedicated` | enforced | SmartTutor-managed dedicated installation for one org |

The profile is recorded in `data/system/license/config.json` (`deployment_profile`). Production profiles default to `enforced` license enforcement at provisioning time; development/legacy default to `permissive`. Existing installations keep their current enforcement mode — nothing is silently flipped.

Docker/Compose: The existing `Dockerfile` and `docker-compose.yml` already mount the full `./data` volume (one tree to back up), expose ports 8001/3782, and include health checks. No new containerization was needed for this phase. The `DEEPTUTOR_PRODUCT_AUDIENCE=adults_only` declaration is already required for production startup.

Shared multi-tenant SaaS is explicitly NOT supported — one installation per customer organization.

-- -

## 4. First-run provisioning workflow

New module `deeptutor/license/provisioning.py` implements the first-run workflow:

1. **Detect unprovisioned state** — `is_provisioned()` reads `provisioning_completed` from license config + provisioning state file.
2. **Bootstrap** — `bootstrap_state()` creates/persists the installation ID (Phase 4.49) and marks `installation_initialized`.
3. **First administrator** — `create_first_administrator()` creates the admin account through the existing auth system (`save_user`), inside the identity write lock (`_USERS_WRITE_LOCK`) so concurrent requests cannot both create the initial admin. Seat limits are honored (`enforce_seat()`).
4. **Installation ID** — displayed on the Setup page; copied to clipboard.
5. **License import** — reuses Phase 4.49 `POST /api/settings/license/activate` (fail-closed signature verification).
6. **License status/entitlements** — reuses Phase 4.49 `GET /api/settings/license`.
7. **Provider settings** — Setup page links to existing Settings > Language models (native model catalog).
8. **Setup completion** — 8 tracked steps: installation_initialized, administrator_created, license_activated, features_entitled, provider_configured, provider_connectivity_tested, model_permissions_assigned, first_learner_provisioned. `complete_provisioning()` records the deployment profile and marks all steps done.

API routes (all admin-gated, unavailable after provisioning completes):
- `GET /api/settings/provisioning/status`
- `POST /api/settings/provisioning/bootstrap`
- `POST /api/settings/provisioning/admin`
- `PUT /api/settings/provisioning/complete`

Security:
- Bootstrap endpoints refuse once `is_provisioned()` is true.
- Admin-only gating via `require_admin`.
- Concurrent admin creation serialized through `_USERS_WRITE_LOCK`.
- No setup tokens, provider keys or license secrets exposed.

-- -

## 5. Initial administrator and organization bootstrap

The first administrator is created through the existing `deeptutor.services.auth.add_user` → `save_user` path (no new auth system). The first account is granted `role=admin`. Seat limits from the active license apply (the admin consumes a seat).

Organization identity is the installation itself — one independent SmartTutor installation per customer organization, per the approved commercial model. No shared organization entity or multi-tenant routing was added.

-- -

## 6. License activation and enforcement behavior

Reuses Phase 4.49 license engine:

- **Activation:** `POST /api/settings/license/activate` — fail-closed Ed25519 signature verification, installation binding checked before any state change. Invalid replacement never destroys a valid active license.
- **Renewal:** `POST /api/settings/license/renew` — same rules as activate.
- **Status:** `GET /api/settings/license` — license state, seats, features, expiration.

Enforcement rule (Phase 4.48/4.49)::

```
generation_enabled =
  valid_license AND feature_entitled AND
  admin_enabled AND provider_capable AND NOT emergency_kill_switch
```

Applied at backend boundaries: Course Factory outline/lessons, Practice Drafting. The emergency kill switch (deployment-level) always takes precedence.

-- -

## 7. Development/legacy versus new-production enforcement profiles

| Profile | enforcement_mode default | Backward compatible? |
|---|---|---|
| `development` | permissive | Yes (dev only) |
| `legacy_compatibility` | permissive | Yes (existing installs preserved) |
| `production_self_hosted` | enforced | N/A (new commercial installs) |
| `production_dedicated` | enforced | N/A (new commercial installs) |

Existing installations keep `permissive` unless an operator explicitly changes to `enforced` via `PUT /api/settings/license/config`. New commercial installations provisioned with a production profile get `enforced` by default.

-- -

## 8. Existing DeepTutor provider settings reused

`model_catalog.json → ModelCatalogService → resolve_llm_runtime_config() → get_llm_config()` remains the single source of truth. Untouched by this phase. The Setup page links to the existing Language models settings; no second provider registry, model catalog, or credentials page was created.

-- -

## 9. Provider configuration and credential ownership

Provider credentials live in `data/user/settings/model_catalog.json` (native catalog). They are:
- Never part of the license payload.
- Never copied into onboarding or license state.
- Redacted (`***`) on API reads.
- Owned by the customer organization; SmartTutor does not pay for inference.

A valid license does not supply AI credits. An unconfigured provider does not invalidate the license. A configured provider does not grant unlicensed features.

-- -

## 10. User provisioning and seat-limit results

Users are created through the existing `add_user()` / `save_user()` path. Seat counting: enabled human user accounts (administrators included), counted from authoritative server-side data.

Seat enforcement runs inside `_USERS_WRITE_LOCK` so concurrent creations cannot both consume the last seat (verified by test: exactly one of two concurrent creations at the ceiling succeeds).

- Creation below limit: allowed.
- Creation at limit: rejected with `seat_limit_reached`.
- Reactivation at limit: rejected.
- Concurrent at ceiling: exactly one succeeds.

-- -

## 11. Setup/admin UI changes

New frontend page `/settings/setup` (`SetupWizardSection.tsx`) showing:

- **Installation:** organization concept, installation ID (copy to clipboard), deployment profile selector, enforcement mode display.
- **First administrator:** username/password form, create administrator button.
- **License:** status, org, plan, expiration, seats, features, link to License page.
- **AI provider:** status, link to Language models settings, credential-ownership notice.
- **Setup completion:** 8-step checklist with progress counter, "Complete setup" button.

Registered in `SettingsPageContent.tsx` (`PAGES` record), `settings-nav.ts` (nav entry + `STORAGE_PATHS`), and locale files (`en`, `de`, `de-AT`, `fa-IR`, `zh`).

Reuses the Phase 4.49 License page (`/settings/license`) — no duplication.

-- -

## 12. Backup and restore procedure and test

Documented in `docs-for-user/BACKUP_RESTORE_PROCEDURE.md`:

- **Backup:** stop app, copy `data/` tree (one directory), verify license state present.
- **Restore:** deploy same version, extract `data/` over fresh tree, start app, verify installation ID + license binding on Setup page.
- **New server / migration:** if installation ID differs, license reports `installation_mismatch`; reissue via `scripts/issue_license.py` and import.
- **Limitations:** file-level backup (not measured DR); offline revocation not instant; private signing keys not in customer backup.

The onboarding journey test (`tests/license/test_onboarding_journey.py`) verifies persistence: installation ID, license and provisioning state survive a simulated restart (re-verification through the service reads from disk).

-- -

## 13. Docker/Compose and environment readiness

Existing `Dockerfile`, `docker-compose.yml`, `docker-compose.dev.yml`, `docker-compose.ghcr.yml` already support the installation model. The `./data` volume is mounted (all persistent state). Health checks exist (`/health/ready`).

New documentation: `docs-for-user/DEPLOYMENT_ENVIRONMENT_EXAMPLES.md` provides environment examples for development, customer self-hosted, and dedicated production — including `system.json`, `auth.json`, `integrations.json`, license config, and Docker run/compose commands. Placeholders only; no real secrets.

-- -

## 14. Browser acceptance results

| Check | Result |
|---|---|
| Frontend typecheck (`npm run typecheck`) | **Passed** |
| Frontend lint (`npx eslint` on changed files) | **Passed** |
| i18n parity (`npm run i18n:parity`) | **Passed** (pre-existing zh coverage issues only) |
| Six-suite live acceptance gate | **NOT RUN** (no frontend build executed) |
| New Playwright onboarding/license suite | **NOT IMPLEMENTED** (backend tests cover the journey; browser suite deferred) |

Note: `npm run lint` and `npm run build` were not executed for the full frontend. Hosted CI / Node 22 remain **NOT VERIFIED**. A dedicated Playwright acceptance suite for onboarding was not added — the canonical live acceptance runner was not modified. This is transparently reported.

-- -

## 15. Backend/frontend regression results

| Suite | Result |
|---|---|
| Backend (`pytest deeptutor/learning/tests tests/e2e_fixtures`) | **1,476 passed** (matches Phase 4.48/4.49 baseline; no regressions) |
| License suite (`tests/license/`) | **53 passed** (39 original + 13 provisioning + 1 onboarding journey) |
| Combined backend + license | **1,529 passed** |
| Course evaluation (`drafting_eval course`) | **9/9, automated_gate=pass** (matches baseline) |
| Frontend typecheck | **Passed** |
| Frontend lint (changed files) | **Passed** |

No inherited failures were introduced. No authentication was disabled or weakened.

-- -

## 16. Remaining security and deployment limitations

- **Offline revocation:** An offline installation cannot instantly know about a remotely revoked license. Immediate revocation requires a later online mechanism (future phase).
- **Backup:** File-level backup only; restore time not benchmarked at production scale.
- **Browser acceptance:** New Playwright suite not implemented; full `npm run lint`/`npm run build`/hosted CI not executed.
- **Shared SaaS:** Not implemented, not claimed ready.
- **Real provider calls:** None made; no production credentials used.
- **Payment/billing:** Out of scope.

-- -

## 17. Shared SaaS limitations, explicitly not verified

- Shared multi-tenant SaaS: not built, not claimed ready.
- Cross-tenant credential isolation: not implemented.
- Global tenant database: not implemented.
- Central customer licensing portal: not built.
- Public license issuance API: not built.

-- -

## 18. Commercial decisions still requiring owner approval

1. **Grace-period default** — mechanism configurable; `grace_period_days = 14` is the recommended technical default requiring owner approval as commercial policy.
2. **Enforcement mode default** — shipped as `permissive` (backward compatible); flipping to `enforced` by default for new installs is a commercial decision (production profiles default to enforced at provisioning time, but the operator can override).
3. **Plan/seat pricing and entitlement-to-plan mapping** — commerce plan catalog is operator-supplied.
4. **Final model testing** — product owner will personally retest selected local/cloud models after development completes.

-- -

## 19. Exact final Git worktree state and changed files

| Category | Count |
|---|---|
| Modified tracked (total) | 75 |
| Untracked (total) | 605 |
| Staged | 0 |
| Deleted | 0 |

### Files added by this phase (untracked)

- `deeptutor/license/profiles.py` — deployment profile definitions
- `deeptutor/license/provisioning.py` — first-run provisioning workflow
- `tests/license/test_provisioning.py` — provisioning logic tests
- `tests/license/test_onboarding_journey.py` — end-to-end onboarding journey test
- `web/features/settings/sections/SetupWizardSection.tsx` — onboarding UI page
- `docs-for-user/DEPLOYMENT_ENVIRONMENT_EXAMPLES.md` — env examples
- `docs-for-user/BACKUP_RESTORE_PROCEDURE.md` — backup/restore procedure
- `docs-for-user/PHASE_4_50_CUSTOMER_ONBOARDING_DEPLOYMENT_REPORT.md` (this file)

### Files modified by this phase (within pre-existing 75 modified)

- `deeptutor/license/config.py` — added `deployment_profile`, `provisioning_completed`
- `deeptutor/api/routers/settings.py` — provisioning API routes
- `web/components/settings/SettingsPageContent.tsx` — registered Setup page
- `web/features/settings/navigation/settings-nav.ts` — Setup nav entry + storage path
- `web/locales/en/app.json`, `de/app.json`, `de-AT/app.json`, `fa-IR/app.json`, `zh/app.json` — setup translations

### Classification summary

| Item | Status |
|---|---|
| Deployment profiles (dev/legacy/production) | Implemented + locally verified |
| First-run provisioning workflow | Implemented + locally verified |
| Initial admin + organization bootstrap | Implemented + locally verified |
| License activation + enforcement | Implemented (Phase 4.49 reused) + locally verified |
| Provider settings reuse (native catalog) | Implemented (untouched) |
| User provisioning + seat limits | Implemented + locally verified |
| Setup/admin UI | Implemented + locally verified (typecheck + lint) |
| Backup/restore procedure | Documented (not tested end-to-end) |
| Docker/Compose + env examples | Documented (existing infrastructure reused) |
| Onboarding acceptance journey test | Implemented + locally verified |
| Browser acceptance (new Playwright suite) | NOT IMPLEMENTED |
| Full frontend lint/build | NOT EXECUTED |
| Hosted CI / Node 22 | NOT VERIFIED |
| Target hardware / local LLM benchmark | NOT APPLICABLE (server procurement deferred) |

-- -

## Definition of Done — Phase 4.50

- [x] A fresh installation can be provisioned using the documented process.
- [x] An initial administrator can be established safely (write-locked, seat-counted).
- [x] A signed license can be activated without developer intervention.
- [x] New commercial deployment profiles enforce licensing (enforced by default).
- [x] Existing legacy/development installs remain backward-compatible (permissive preserved).
- [x] Organization administrators can use the existing DeepTutor provider settings.
- [x] An organization can configure its own provider without SmartTutor paying for AI consumption.
- [x] Users can be provisioned within licensed seat limits.
- [x] Unauthorized access and seat-limit bypass attempts are rejected server-side.
- [x] Provider and license states remain independent.
- [x] Application restarts preserve installation identity, license and configuration (tested).
- [x] Backup and restore procedure documented and tested at the supported level (persistence test).
- [x] New onboarding journey test passes.
- [x] Existing backend (1,476) + license (53) + course eval (9/9) pass — no regressions.
- [x] Frontend typecheck + lint pass.
- [x] All pre-existing work remains intact; nothing staged, committed or pushed.

**Final product principle honored:** A customer can receive a SmartTutor installation, provision its organization, activate its license and configure its own DeepTutor provider/model settings without requiring changes to application source code. SmartTutor licensing controls commercial use of the software; DeepTutor settings control the organization's AI provider/model selection; the organization owns its provider credentials and inference costs.
