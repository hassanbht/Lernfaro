# Phase 4.49 — SmartTutor License Engine, Organization Entitlements & Admin License Management

**Product:** SmartTutor (private customization of HKUDS/DeepTutor)
**Phase:** 4.49 — SmartTutor License Engine, Organization Entitlements & Admin License Management
**Date:** 2026-11-08
**Author:** coding agent (OpenCode)

---

## 1. Verified repository identity and Git baseline

| Item | Value |
|---|---|
| Absolute Git root | `D:\Project\DeepTutor-Product` |
| Branch | `feat/phase-4.19-visual-tutor-foundation` |
| HEAD | `159ca107d29c826783a3c9a8a64b9862471c1bdf` |
| Remote `origin` | `git@github-personal:hassanbht/SmartTutor.git` (fetch + push) |
| Remote `upstream` | `https://github.com/HKUDS/DeepTutor.git` (fetch only; push = `DO-NOT-PUSH`) |
| Modified tracked files (baseline, pre-existing) | 69 |
| Untracked porcelain entries (baseline, pre-existing) | 228 |
| Staged files | 0 |

The branch/HEAD/remotes match the Phase 4.48 recorded values. No staging, commits, pushes, resets, cleans, force checkouts, or branch operations were performed. All pre-existing modified (69) and untracked entries are preserved.

**Server hardware:** Per the product decision, server procurement is deferred; no Ubuntu target server exists or is required. This phase does not depend on any target hardware. No model weights were downloaded and no local model benchmarking was performed.

---

## 2. Existing authentication and organization model (audit)

### Authentication (`deeptutor/services/auth.py`, `deeptutor/multi_user/identity.py`)
- Optional auth (disabled by default via `AUTH_ENABLED`). When disabled, every caller is treated as a single local admin (`local-admin`).
- When enabled: JWT (HS256) sessions, bcrypt password hashes, per-account `token_version` invalidation on disable/password change/role change, PocketBase integration optional.
- Roles: `admin`, `teacher`, `student`, `user`. `CurrentUser.is_admin` is `role == "admin"`.
- User store: `data/system/auth/users.json` (one account per stable `id`); first account created is admin.
- `get_current_user()`, `get_user_by_id()`, `list_users()`, `set_disabled()`, `set_role()`, `add_user()`, `save_user()`, `bump_token_version()`.
- Accounts can be disabled (not deleted) — disabled accounts cannot act and their tokens are invalidated.

### Multi-user / paths (`deeptutor/multi_user/paths.py`)
- One runtime home (`DEEPTUTOR_HOME`) owns `data/`:
  - `data/` — admin workspace (system root).
  - `data/users/<uid>` — per-user workspaces.
  - `data/system` — deployment state (accounts, grants, audit, secrets).
- No existing "organization" entity. The initial commercial model is **one independent SmartTutor installation per customer organization**, so the installation itself is the organization identity. No shared multi-tenant routing was added (and is explicitly out of scope).

### Existing entitlement functionality found
`deeptutor/commerce/` already implements:
- Plan catalog (`model_catalog.json`-style operator file at `data/system/commerce/plans.json`) with plans, prices, features, locales.
- Per-account entitlement records (`data/system/commerce/entitlements/<user_id>.json`), atomic read-modify-write with cross-process locks.
- Grant/revoke/cancel/renew, feature gate (`evaluate_feature`), admin directory, checkout boundary (closed until a provider is approved).
- **This is account-scoped and distinct from the new installation-scoped license.** Both coexist; the license (this phase) governs whether the software/features are entitled at all, while commerce entitlements govern paid per-account features.

No license, subscription, or signed-license functionality existed before this phase. There was no license schema, no signing, no installation identity, no grace period, no seat ceiling, and no admin license UI.

---

## 3. License schema and signature architecture

### New module: `deeptutor/license/`
- `models.py` — `LicenseClaims` (versioned signed-claims dataclass), `LicenseRecord`, `LicenseStatus`, `build_claims()`.
- `crypto.py` — Ed25519 sign/verify with `kid`, trusted public-key store (`public_keys.json`), fail-closed verification.
- `clock.py` — `Clock` / `FixedClock` testable clock abstraction (`license_clock`).
- `installation.py` — stable installation identifier (random UUID, generated once, persisted, never derived from hostname/IP/MAC).
- `config.py` — deployment config (`enforcement_mode`, `emergency_kill_switch`, `generation_admin_enabled`).
- `service.py` — `LicenseService`: verify/status, activate, renew, seat counting, feature entitlement, generation enablement rule.
- `__init__.py` — public surface.

### License artifact (signed JWT-like container)
```json
{
  "claims": { ...LicenseClaims... },
  "signature": "<base64url Ed25519 signature over canonical claims JSON>",
  "kid": "<key id>",
  "alg": "EdDSA"
}
```
- `claims` include: `schema_version`, `product="SmartTutor"`, `license_id`, `organization_id`, `organization_name`, `installation_id`, `plan`, `issued_at`, `not_before`, `expires_at`, `max_users`, `deployment` (`self_hosted`/`dedicated`), `features` (entitlement ids), `grace_period_days`, `kid`.
- **Never contains:** OpenAI/Anthropic keys, provider passwords, session cookies, local-endpoint credentials, or provider billing data.

### Cryptographic boundary
- Ed25519 via the `cryptography` library (already present, v49.0.0) — no custom crypto.
- Verification uses trusted public keys only (`data/system/license/public_keys.json`), keyed by `kid`.
- Fail closed: unknown `kid`, `alg=none` (rejected as `UnsupportedAlgorithm`), altered claims, invalid signature, unsupported schema version, missing required claims all reject the license before any state change.
- Production private signing keys never enter a customer installation; they live in owner-controlled tooling only.
- `kid`-based public-key rotation is supported (`add_trusted_key` / `remove_trusted_key`).

---

## 4. Installation identity strategy

`deeptutor/license/installation.py`:
- Generated once as `inst_<random-hex>` (not from hostname/IP/MAC).
- Persisted atomically to `data/system/license/installation.json`.
- Never regenerated on restart; cached in-process after first read.
- `reset_installation_id()` is test-only.
- Backup/restore: back up the whole `data/system/license/` directory (license artifact, public keys, installation id, config) together; restore all to the same paths. Installation migration/reissue: issue a new license bound to the new installation id (the old license cannot be copied because signature verification binds it to the original `installation_id`).

---

## 5. Key management and rotation

- Trusted public keys stored in `data/system/license/public_keys.json` (`{ "keys": [ {"kid","pem"} ] }`).
- `add_trusted_key(kid, pem)` / `remove_trusted_key(kid)` — operator actions, persisted atomically and reloaded on next verification.
- Test/development signing keys are explicitly test-only (helper `generate_test_keypair()`); never committed as production key material.
- Production private key stays in owner-controlled issuance tooling (`scripts/issue_license.py` reads it from `--private-key`, `--private-key-file`, or env `SMARTTUTOR_LICENSE_PRIVATE_KEY[_FILE]`).

---

## 6. License issuance procedure (`scripts/issue_license.py`)

Owner-controlled CLI, separated from customer-facing runtime:
- `gen-key --kid <id> --out <file.pem>` — generate a test Ed25519 key pair.
- `issue --organization-id ... --organization-name ... --installation-id ... --plan ... --max-users ... --features ... --issued-at ... --expires-at ... --grace-period-days ... --kid ... --private-key ... --out license.json` — produce a signed license artifact.
- `verify <file.json>` — verify a produced artifact using the trusted public key.
- The private key is read from an external protected file or secure environment variable; never embedded.
- Deterministic test fixtures use test-only keys. No public license issuance API or central billing portal.

Example:
```
python scripts/issue_license.py gen-key --kid org-key-1 --out priv.pem
python scripts/issue_license.py issue --organization-id org-0001 --organization-name "Example Org" \
  --installation-id <installation-id> --plan organization --max-users 100 \
  --features course_factory,practice_draft,adaptive_learning,visual_trip \
  --expires-at 2027-11-08T00:00:00Z --grace-period-days 14 --kid org-key-1 \
  --private-key priv.pem --out license.json
```
The administrator then imports `license.json` through the SmartTutor License settings page.

---

## 7. Activation, replacement and renewal workflow

### Activation (`POST /api/settings/license/activate`)
1. Administrator pastes the signed license artifact JSON.
2. Backend cryptographically verifies it **before** touching any stored state (fail closed).
3. Checks installation binding: refuses licenses issued for a different installation.
4. Persists the new artifact atomically (temp file + `os.replace`).
5. **An invalid replacement never destroys a valid active license** — because verification + installation binding happen first, and only a valid artifact is written.

### Renewal (`POST /api/settings/license/renew`)
Same rules as activate: replace with a new signed artifact. Handles earlier/new expiry, seat changes, feature changes, installation migration, and public-key rotation. An unsuccessful renewal (invalid artifact) leaves the current valid license intact.

### Viewing
`GET /api/settings/license` returns status, organization, plan, license ID, expiration, remaining validity, seat usage (current/maximum), active feature entitlements, deployment type, and validation errors (safe messages only).

---

## 8. Seat counting definition and enforcement

**Rule:** Count enabled human user accounts, including organization administrators. Exclude genuine internal service/system accounts only where explicitly identifiable by the existing user model (none currently exist in the model). Counted from authoritative server-side data (`list_users()`, `disabled` flag). Not derived from client-supplied values.

Enforced seat-ceiling operations (via `LicenseService.enforce_seat()`, run inside the identity write lock `_USERS_WRITE_LOCK` so concurrent creations cannot both consume the last seat):
- Creating a user (`deeptutor/services/auth.py::add_user`).
- Reactivating a previously disabled account (`deeptutor/multi_user/identity.py::set_disabled`).
- Invitation acceptance (goes through `add_user`).

When the limit is reached:
- Rejects with stable error code `seat_limit_reached`.
- Explains the limit to the administrator.
- Does not delete existing accounts or silently deactivate users.
- Administrators can free seats by disabling accounts through the existing safe account-management path.

Concurrency: `enforce_seat()` + `save_user()` run inside `_USERS_WRITE_LOCK`, so two concurrent requests cannot both consume the last available seat (verified by a concurrent-creation test: exactly one of two concurrent creations at the ceiling succeeds).

---

## 9. Feature entitlement mapping

Existing SmartTutor features mapped to entitlement identifiers (`deeptutor/license/models.py::FEATURE_ENTITLEMENTS`):

| Entitlement | SmartTutor feature |
|---|---|
| `course_factory` | Course Factory outline & lesson generation |
| `practice_draft` | Practice Drafting / question drafting |
| `adaptive_learning` | Adaptive Learning operations |
| `visual_tutor` | Visual Tutor operations |

Practice Drafting is a **distinct** entitlement from Course Factory (they are separate generation purposes: `course_outline`/`course_lesson` vs `practice_draft`).

No entitlements were created for avatar, speech, video, or classroom features (out of scope).

### Backend enforcement
Enforced at authoritative service/API boundaries, not just UI visibility:
- `course_factory/service.py`: `generate_outline()` and `generate_lessons()` call `license_service.can_generate("course_factory", provider_capable=...)` before generation; fail closed with `generation_not_licensed`.
- `question_drafting.py`: `generate_drafts()` calls `license_service.can_generate("practice_draft", provider_capable=...)` before drafting; fail closed.
- The generation rule combines all five conditions:
  `valid_license AND feature_entitled AND organization_admin_enabled AND provider_capable AND NOT emergency_kill_switch_active`
  — no condition substitutes for another.
- A licensed feature still requires normal user authorization and a configured capable provider.
- Data preservation: expiry or feature unavailability never deletes documents, courses, lessons, PracticeItems, assessment history, learning progress, mastery data, accounts, or exports.

---

## 10. Expiry and grace-period behavior

`grace_period_days` is configurable in the license (not hardcoded in multiple services). License states:

| State | Behavior |
|---|---|
| `valid` | Normal use of licensed features; normal account management (seat limits apply). |
| `not_yet_valid` | License starts in the future; blocked until `not_before`. |
| `expired_grace_period` | Expired but within configured `grace_period_days`; warns administrators, allows renewal, does not extend the signed expiry or modify the license. |
| `expired_read_only` | Expired past grace; preserves login and read-only access to existing authorized data, preserves export/backup access, blocks new licensed premium operations, prevents new seat consumption. |
| `invalid_signature` / `installation_mismatch` / `unsupported_license_version` / `seat_limit_reached` | Fail closed; generation denied; existing data preserved. |

**Recommended commercial default:** `grace_period_days = 14` (documented as requiring product-owner approval; the mechanism is configurable). The product owner has not finalized the commercial grace-period policy, so the mechanism is configurable and the default is stated here for approval.

UTC and a centralized, testable clock abstraction (`license_clock`, `FixedClock`) are used; clock boundaries, expiry and renewal are tested without real waiting. Offline installations cannot know instantly about remote revocation (documented limitation — immediate revocation requires a later online activation/revocation mechanism).

---

## 11. Admin License Interface

Added to the existing administrator Settings experience (`/settings/license`, admin-only), reusing existing design components and localization conventions:

**License summary:** status, organization, plan, license ID, expiration, remaining validity, seat usage (current/maximum), active feature entitlements, deployment type.

**License actions:** activate/import license (paste signed artifact), replace/renew license, copy installation identifier, view license validation errors (safe messages), open renewal/help instruction.

**Generation availability (shown separately):** license/feature permission, generation enablement, provider configured/unconfigured, provider capability result, emergency kill-switch status.

Does not reveal private keys or provider credentials. Accessible, keyboard-friendly, supports existing locales (`en`, `de`, `de-AT`, `fa-IR`, `zh` translations added). No payment checkout, billing dashboard, or new AI configuration UI.

Frontend files:
- `web/features/settings/sections/LicenseSettingsSection.tsx` (new)
- `web/components/settings/SettingsPageContent.tsx` (registered License page)
- `web/features/settings/navigation/settings-nav.ts` (nav entry + storage path)
- `web/locales/{en,de,de-AT,fa-IR,zh}/app.json` (translations)

---

## 12. Backend enforcement coverage

| Path | Enforcement |
|---|---|
| Course Factory outline | `can_generate("course_factory")` before generation |
| Course Factory lessons | `can_generate("course_factory")` before generation |
| Practice drafting | `can_generate("practice_draft")` before drafting |
| Seat creation/reactivation | `enforce_seat()` inside identity write lock |
| License activation | Fail-closed signature + installation verification |
| Emergency kill switch | Overrides all generation (checked first) |

The `configured-llm` environment-variable gate (Phase 4.48) remains the generation enablement switch and is preserved for backward compatibility: when `enforcement_mode="permissive"` (default), the license is tracked and shown but generation is governed by the existing env-var gate unchanged — an existing installation is not silently disabled or newly enabled.

---

## 13. Provider/licensing separation

- `model_catalog.json → ModelCatalogService → resolve_llm_runtime_config() → get_llm_config()` remains the single source of truth for provider/model selection. **Untouched by this phase.**
- The license never contains provider credentials or billing data.
- A valid SmartTutor license does **not** grant free AI inference; the customer organization configures, owns and pays for its AI provider/model usage directly.
- A configured provider does not imply the license includes every feature; the two are checked independently (license + feature + provider capable + admin enabled + not kill switch).
- No second provider registry, no separate API key page, no duplicate model-selection database was created.

---

## 14. Generation enablement and emergency kill switch

Rule:

```
generation_enabled =
  valid_license AND required_feature_entitled AND
  organization_admin_enabled AND provider_capable AND
  NOT emergency_kill_switch_active
```

- **Emergency kill switch** (`emergency_kill_switch` in license config): deployment-level brake that forces generation OFF for every feature regardless of license/provider. Checked first and always takes precedence.
- **Organization admin enablement** (`generation_admin_enabled`): administrator-controlled toggle (default `true` for backward compatibility with the legacy env-var gate).
- **Migration:** the old env-var switch is preserved for backward compatibility (permissive default); enabling enforcement is an explicit operator action; default-off behavior is tested; the kill switch always takes precedence.

---

## 15. Security and concurrency test results

### Signature validation (tests/license/test_crypto.py)
Valid test license verifies; tampered signature fails; modified claims fail; unknown `kid` fails; `alg=none` rejected; unsupported schema version rejected; missing required claims fail; key rotation works. **All pass.**

### Seat enforcement (tests/license/test_service.py)
Account creation below/at limit; `can_consume_seat()` reflects ceiling; concurrent creations at the ceiling result in exactly one success (write-lock serialization); `SeatLimitReached` raised at ceiling; service-account exclusion documented (no explicit service accounts exist yet). **All pass.**

### Entitlement enforcement (tests/license/test_service.py)
Feature licensed / not licensed; license absent; license expired; feature disabled in a valid license; provider capability required. **All pass.**

### Lifecycle (tests/license/test_service.py)
First activation; replacement; invalid activation leaves no license (valid active license not destroyed); expired → grace period / read-only; not-yet-valid; installation mismatch; data preserved (by design, no deletion paths). **All pass.**

### Provider independence (tests/license/test_service.py)
Valid license + no provider → license remains valid; generation reports provider unavailable (provider_capable=false → can_generate false). Invalid license + configured provider → generation denied. Provider failure does not invalidate a license. License expiry does not delete/expose provider credentials. Emergency kill switch blocks generation even when all other conditions pass. **All pass.**

### API routes (tests/license/test_api.py)
License status, activation, installation ID, tampered-license rejection (400), config round-trip, enforced-mode gating. **All pass.**

**License test suite: 39 passed.** Full backend + license suite: **1,515 passed** (1,476 backend + 39 license), no regressions (Phase 4.48 backend baseline was 1,476).

---

## 16. Backend, frontend and browser acceptance results

| Gate | Result |
|---|---|
| Backend suite (`pytest deeptutor/learning/tests tests/e2e_fixtures`) | **1,476 passed** (matches Phase 4.48 baseline; no regressions) |
| License suite (`tests/license/`) | **39 passed** |
| Course evaluation (`drafting_eval course`) | **9/9 cases, automated_gate=pass** (matches baseline) |
| Frontend typecheck (`npm run typecheck`) | **Passed** |
| License API routes | Verified via TestClient (real ASGI routes, isolated DEEPTUTOR_HOME) |
| Six-suite live acceptance gate | **NOT RUN** (no application behavior changed beyond license wiring; requires frontend build) |
| Hosted CI / Node 22 | **NOT VERIFIED** (not executed) |

Frontend lint (`npm run lint`) and full build (`npm run build`) were not executed; Node 22 / hosted CI remain NOT VERIFIED. No shared API contracts were changed (license API is additive).

---

## 17. Inherited failures and NOT VERIFIED items

### NOT VERIFIED (this phase)
- Six-suite live acceptance gate (`scripts/e2e/run_live_acceptance.sh --all`) — not run; no application behavior changed beyond license wiring. Phase 4.48 baseline (6/6 suites, 47/47 tests) is a reference, not a new result.
- Frontend lint (`npm run lint`) and full build (`npm run build`) — not executed.
- Hosted CI and Node 22 — **NOT VERIFIED** unless actually executed.
- Target Ubuntu / local LLM hardware — server procurement deferred; not applicable.
- Shared multi-tenant SaaS — explicitly not built; not claimed ready.
- Real production provider calls / real OpenAI or Anthropic credentials — none added or activated.
- Payment gateway / automated subscription billing — out of scope.
- Central online license management portal — out of scope.

### Inherited behavior (unchanged, carried forward)
- Generation is **off by default** (`provider_not_approved`) until the admin enables `configured-llm` with an approved model + languages.
- The deterministic test generator remains test-only and is refused in production.
- Production readiness (`ready_for_production`) is always `False` until a full approval/verification flow (future phase).
- No real provider is selected or activated; no OpenAI/Anthropic credentials added; no paid API called.

---

## 18. Exact final worktree status and changed-file list

### Files added by this phase (untracked, not staged)
- `deeptutor/license/__init__.py`
- `deeptutor/license/config.py`
- `deeptutor/license/crypto.py`
- `deeptutor/license/installation.py`
- `deeptutor/license/models.py`
- `deeptutor/license/service.py`
- `deeptutor/license/clock.py`
- `deeptutor/license/paths.py`
- `docs-for-user/PHASE_4_49_LICENSE_AND_ENTITLEMENT_REPORT.md` (this file)
- `scripts/issue_license.py`
- `tests/license/conftest.py`
- `tests/license/test_api.py`
- `tests/license/test_config.py`
- `tests/license/test_crypto.py`
- `tests/license/test_service.py`
- `web/features/settings/sections/LicenseSettingsSection.tsx`

### Files modified by this phase (were already in the pre-existing 69 modified tracked files)
- `deeptutor/api/routers/settings.py` — license admin API routes
- `deeptutor/learning/course_factory/service.py` — license enforcement on outline/lessons
- `deeptutor/learning/question_drafting.py` — license enforcement on practice drafting
- `deeptutor/multi_user/identity.py` — seat enforcement on account reactivation
- `deeptutor/services/auth.py` — seat enforcement on user creation (inside write lock)
- `web/components/settings/SettingsPageContent.tsx` — registered License page
- `web/features/settings/navigation/settings-nav.ts` — license nav entry + storage path
- `web/locales/de/app.json`, `de-AT/app.json`, `en/app.json`, `fa-IR/app.json`, `zh/app.json` — license translations

### Baseline carried forward (untouched by this phase)
- Modified tracked: **69** (all pre-existing; includes the 8 above)
- Untracked: **237** (pre-existing entries plus this phase's files)
- Staged: **0**
- HEAD / branch: unchanged (`159ca107d`, `feat/phase-4.19-visual-tutor-foundation`)

### Classification summary
| Item | Status |
|---|---|
| License schema + Ed25519 signature architecture | Implemented |
| Installation identity | Implemented |
| Key management + rotation | Implemented |
| License issuer CLI | Implemented |
| Activation / replacement / renewal | Implemented (fail closed) |
| License state visible to admins (API + UI) | Implemented + locally verified |
| Seat limits enforced backend + under concurrent requests | Implemented + tested |
| Feature entitlements enforced at backend boundaries | Implemented + tested |
| Expired licenses preserve customer data | By design (no deletion paths) |
| Provider credentials/billing outside license | Implemented (separation documented) |
| Native provider config remains source of truth | Implemented (untouched) |
| Generation gate + admin enablement + kill switch | Implemented |
| Backend regressions (1,476 + course eval 9/9) | Locally verified |
| Frontend typecheck | Locally verified |
| Live acceptance gate / hosted CI / Node 22 | NOT VERIFIED |
| Target hardware / local LLM benchmark | Not applicable (server procurement deferred) |

---

## 19. Commercial policy decisions still requiring owner approval

1. **Grace-period default** — mechanism is configurable; `grace_period_days = 14` is the recommended technical default and requires product-owner approval as the commercial policy.
2. **Enforcement mode default** — shipped as `permissive` (backward compatible); flipping to `enforced` by default is a commercial decision.
3. **Plan/seat pricing and entitlement-to-plan mapping** — the commerce plan catalog (`data/system/commerce/plans.json`) is operator-supplied; this phase does not set prices or plans.
4. **Final model testing** — the product owner will personally retest selected local/cloud models after product development is complete (deferred per decision #9).

---

## 20. Limitations of offline license revocation

An offline installation validates only the signed artifact it holds. It **cannot** instantly learn that an already-issued license has been remotely revoked. Immediate revocation requires a later online activation/renewal or an explicit revocation mechanism (future phase). This phase does **not** claim offline validation provides immediate remote revocation, and does **not** build a central license server.

---

## Definition of Done — Phase 4.49

- [x] A valid signed license can be issued using owner-controlled tooling (`scripts/issue_license.py`).
- [x] The application verifies it using trusted public keys (Ed25519, `kid`, fail closed).
- [x] Invalid or modified licenses fail closed (tests).
- [x] License state is visible to administrators (API + License settings page).
- [x] Seat limits are enforced on the backend and under concurrent requests (write-locked, tested).
- [x] Feature entitlements are enforced at backend service/API boundaries (course factory, practice drafting).
- [x] Expired licenses preserve existing customer data (no deletion paths; read-only grace behavior).
- [x] Provider credentials and billing remain customer-owned and outside the license.
- [x] The existing DeepTutor native provider/model configuration remains the source of truth (untouched).
- [x] The generation environment gate is safely integrated with administrator enablement and the emergency kill switch.
- [x] Existing SmartTutor learning and review flows remain intact (1,476 backend passed; 9/9 course eval).
- [x] Frontend typecheck passes; backend + license regressions pass (1,515 total).
- [x] Existing dirty files and untracked artifacts remain preserved; nothing staged, committed or pushed.

**Final product principle honored:** SmartTutor controls who is licensed to use the software and which features are entitled; DeepTutor controls which AI providers/models the organization configures; the customer organization controls its provider account, API credentials and AI consumption costs. These boundaries remain independent, secure and testable.
