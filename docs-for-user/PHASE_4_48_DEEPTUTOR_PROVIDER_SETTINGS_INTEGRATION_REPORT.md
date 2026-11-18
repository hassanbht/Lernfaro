# Phase 4.48 — DeepTutor Native Provider Settings Reuse & SmartTutor Generation Integration

**Product:** SmartTutor (private customization of HKUDS/DeepTutor)
**Phase:** 4.48 — DeepTutor Native Provider Settings Reuse & SmartTutor Generation Integration
**Date:** 2026-11-08
**Author:** coding agent (OpenCode)

---

## 1. Verified repository root, branch, HEAD and complete Git baseline

| Item | Value |
|---|---|
| Absolute Git root | `D:\Project\DeepTutor-Product` |
| Branch | `feat/phase-4.19-visual-tutor-foundation` |
| HEAD | `159ca107d29c826783a3c9a8a64b9862471c1bdf` |
| Remote `origin` | `git@github-personal:hassanbht/SmartTutor.git` (fetch + push) |
| Remote `upstream` | `https://github.com/HKUDS/DeepTutor.git` (fetch only; push = `DO-NOT-PUSH`) |
| Modified tracked files (baseline, pre-existing) | 69 |
| Untracked porcelain entries (baseline, pre-existing) | 228 (directories collapsed) |
| Staged files | 0 |

The branch/HEAD/remotes match the Phase 4.47 recorded values, confirming this is the intended SmartTutor checkout. No staging, commits, pushes, resets, cleans, force checkouts, or branch operations were performed. All pre-existing modified (69) and untracked entries are preserved.

**Server hardware:** Per the Phase 4.48 product decision, server procurement is deferred and no Ubuntu target server exists or is required. This phase does not depend on any target hardware. No model weights were downloaded and no local model was installed.

---

## 2. The exact local DeepTutor provider/model settings architecture

DeepTutor already ships a complete native provider/model configuration system. SmartTutor reuses it as the single source of truth; no parallel registry or settings UI was created.

### Authoritative store: `model_catalog.json`
- Path: `<DEEPTUTOR_HOME>/data/user/settings/model_catalog.json` (admin workspace), resolved via `deeptutor.services.path_service` / `deeptutor.multi_user.paths`.
- The catalog is **authoritative**: it holds provider connections and reusable model profiles for services `llm`, `task`, `embedding`, `search`, `tts`, `stt`, `imagegen`, `videogen`.
- Versioned (`"version": 1`), atomically written (temp file + `os.replace`), thread-safe (`ModelCatalogService._lock`).

### `ModelCatalogService` (`deeptutor/services/config/model_catalog.py`)
- Singleton per catalog path (`get_model_catalog_service()`).
- `load()` / `save()` / `apply()` / `update(mutator)` — reads, normalizes, persists the catalog.
- `redact_catalog_secrets()` / `restore_catalog_secrets()` — credentials masked as `***` on read, restored on write so secrets never round-trip to the browser.
- `resolve_connections()` — mirrors linked connection credentials (api_key, base_url, api_version, extra_headers, app_id) into profiles on write, so consumers read self-contained profiles.
- `get_active_profile(catalog, service_name)` / `get_active_model(...)` — resolve the administrator-selected active profile/model for a service.
- Capability overrides per model: `tools`, `vision`, `json_output`, `reasoning` (`MODEL_CAPABILITY_KEYS`).
- `api_format` / `wire_api` settlement per provider (`_normalize_profile_api_format`).

### Provider connections and profiles (Settings → Providers / Language models)
- A **connection** holds provider, name, api_key, base_url, api_version, extra_headers, app_id, and optional per-service `service_overrides`.
- A **profile** belongs to a service (e.g. `llm`), references a connection (`connection_id`), carries its own binding, base_url, credentials, api_format, wire_api, and a list of **models** (model id, name, model string, context_window, reasoning_effort, capabilities, voice/size/quality/etc. per service type).
- The active profile/model for `services.llm` is what `get_llm_config()` resolves at runtime.

### Backend resolution: `resolve_llm_runtime_config()` (`deeptutor/services/config/provider_runtime.py`)
- Resolves the active LLM profile/model from the catalog into a `ResolvedLLMConfig` (model, provider_name, provider_mode, binding, api_key, base_url, effective_url, api_version, extra_headers, wire_api, api_format, reasoning_effort, context_window, capabilities).
- `_collect_provider_pool` + `_choose_resolved_provider` map binding/model/base_url/key to a `ProviderSpec` from `deeptutor.services.provider_registry` (openai, azure_openai, anthropic, ollama, vllm, openrouter, gemini, etc.).
- Respects the configured API format (`api_format_for_provider`) and does **not** assume every provider speaks OpenAI Chat Completions.

### Settings API (`deeptutor/api/routers/settings.py`)
Admin-only (`_require_settings_admin()`) endpoints:
- `GET /settings` / `GET /settings/catalog` — redacted catalog, provider choices, connection targets, task kinds.
- `PUT /settings/catalog` — replace catalog (secret restoration via `restore_catalog_secrets`).
- `POST /settings/apply/registry`, `POST /settings/apply/provider` — granular registry/provider edits.
- `POST /settings/tests/{service}/start` + `GET /settings/tests/{service}/{run_id}/events` — `ConfigTestRunner` connection test with event stream.
- `GET /settings/llm-options` — admin sees `list_llm_options`; ordinary users see `allowed_llm_options()` (grant-filtered).
- `POST /settings/tour/complete` — apply tour catalog/test results.

### Runtime usage helpers (`deeptutor/services/model_selection/runtime.py`, `llm.py`, `tasks.py`)
- `resolve_llm_config_for_selection(selection)` → `LLMConfig` via `llm_config_from_resolved(resolve_llm_runtime_config(...))`.
- `apply_llm_selection_to_catalog(catalog, selection)` — points the active LLM at a profile/model (IDs only; secrets stay server-side).
- `LLMSelection(profile_id, model_id, reasoning_effort)` — safe reference, no secrets.
- Task model scope (`task_llm_scope(kind)`) for DeepTutor's own background calls.

---

## 3. Upstream versus local implementation differences

Per the phase restrictions, upstream was **not fetched, merged, or synchronized**; the public documentation URLs (`docs.deeptutor.info/get-started/providers/`, `/multi-user/`, `/settings/`) were treated as an upstream reference only, not as proof of local implementation. The comparison below is therefore based on the local checkout source code, with upstream marked as "documented" (reference) rather than verified against the upstream repo.

| Capability | Present locally | Present upstream (docs) | Required action |
|---|---|---|---|
| Provider settings (Settings → Providers/connections) | Yes (`connections` page, catalog) | Documented | None — reuse as-is |
| Model catalog (`model_catalog.json`) | Yes, authoritative | Documented | None — reuse as-is |
| Local endpoints (Ollama, LM Studio, llama.cpp, vLLM) | Yes (bindings/local provider pool) | Documented | None — reuse as-is |
| Cloud endpoints (OpenAI-compatible, Anthropic, etc.) | Yes (provider registry) | Documented | None — reuse as-is |
| Model selection (active profile/model per service) | Yes (`get_active_profile`/`get_active_model`) | Documented | None — reuse as-is |
| Admin-only credentials | Yes (`_require_settings_admin`, redaction) | Documented | None — reuse as-is |
| User model grants | Yes (`redacted_model_access`, `allowed_llm_options`, `apply_allowed_llm_selection`) | Documented | None — reuse as-is |
| Task-specific models | Yes (`services.task`, `TaskKind`, overrides) | Documented | None — reuse as-is |
| Provider testing | Yes (`ConfigTestRunner`, `/settings/tests/{service}/start`) | Documented | None — reuse as-is |
| SmartTutor generation integration | **Added** (this phase) | Not a SmartTutor concern | Bridged `course_outline`/`course_lesson`/`practice_draft` to native config (see §6) |

No feature that already works was recreated. The only new code is a thin SmartTutor resolver (`deeptutor/learning/generation_provider.py`) plus two call-site edits to use it.

---

## 4. Reused UI pages and backend services

### Reused (no new UI built)
- **Settings → Models & services** category: `connections` (Providers), `llm` (Language models), `task-models`, `embedding`, `search`, `voice`, `narration-providers`, `multimodal`.
- The administrator configures provider connections and model profiles here and selects the active LLM profile/model. SmartTutor generation consumes that same active selection.
- No duplicate Provider Management page, no separate API key page, no duplicate model-selection database.

### Reused backend services
- `deeptutor.services.config.model_catalog.ModelCatalogService` — catalog CRUD, redaction, connection mirroring.
- `deeptutor.services.config.provider_runtime.resolve_llm_runtime_config` — active model resolution.
- `deeptutor.services.llm.get_llm_config` — shared LLM config (reads native catalog).
- `deeptutor.services.llm.factory.complete_with_config` — the existing provider call (reused by SmartTutor generators).
- `deeptutor.services.config.test_runner.ConfigTestRunner` — provider connection test.
- `deeptutor.api.routers.settings` — admin Settings API.
- `deeptutor.multi_user.model_access` — grants/redaction/unauthorized-selection enforcement.
- `deeptutor.learning.generation_contract` — timeout, source context, usage, error classification, evidence requirements (unchanged, authoritative).

---

## 5. Authoritative source: `model_catalog.json`

**Yes.** `model_catalog.json` (resolved by `ModelCatalogService`) is the authoritative source of provider connections, model profiles, active selections, and credentials. `get_llm_config()` resolves from it via `resolve_llm_runtime_config()`. SmartTutor generation reads the active LLM model from this catalog — there is no equivalent shadow store for SmartTutor.

The earlier env-var `configured-llm` path (`DEEPTUTOR_COURSE_FACTORY_PROVIDER`, `DEEPTUTOR_COURSE_FACTORY_APPROVED_MODEL`, `DEEPTUTOR_COURSE_FACTORY_LANGUAGES`) remains the **enablement gate** for SmartTutor generation, but the actual provider/model connection details (provider, base URL, credentials, API format, capabilities) now come from the native catalog through `get_llm_config()`. This bridges the environment-selected approved model to the selected native model profile.

---

## 6. Exact SmartTutor generation paths now using native settings

All SmartTutor generation already flowed through `get_llm_config()` (native catalog). This phase made the resolution explicit, added fail-closed capability validation, and documented it as the source of truth.

### New module: `deeptutor/learning/generation_provider.py`
- `resolve_generation_model(purpose)` — resolves the administrator's active LLM model from the native catalog via `get_llm_config()`.
- Validates structured-output support via `supports_response_format(binding, model)`; raises `GenerationUnavailable("structured_output_unsupported")` fail-closed when unsupported.
- Raises `GenerationUnavailable("provider_not_configured")` when no model is configured.
- Returns `ResolvedGenerationModel` with full profile: config, provider, model, base_url, api_format, supports_structured_output, context_window.
- Purposes: `course_outline`, `course_lesson`, `practice_draft` (each requires `json_output`).
- Server-side only; no client input can influence the result.

### Edited: `deeptutor/learning/course_factory/generator.py`
- `ConfiguredLLMGenerator._complete()` now resolves config through `resolve_generation_model(purpose)` (`course_outline` / `course_lesson`) instead of reading `get_llm_config()` raw, then validates the approved model id matches and calls `complete_with_config()`. Structured-output capability is checked before the call; failure is closed (no silent switch, no fallback).
- `outline()` passes `purpose="course_outline"`; `lesson()` passes `purpose="course_lesson"`.

### Edited: `deeptutor/learning/question_drafting.py`
- `ConfiguredLLMGenerator.generate()` now resolves config through `resolve_generation_model("practice_draft")`, then validates model id and calls `complete_with_config()`. Same fail-closed capability check.

### Not changed (already correct, no bypass)
- Chat generation and Visual Tutor generation go through the LLM factory → `get_llm_config()` → native catalog; they do **not** bypass the selected provider configuration.
- `lesson_evidence.py` and `semantic_assessment.py` use `complete_with_config(config or get_llm_config())` — native config fallback, no bypass.

---

## 7. Organization / admin / user ownership model

**MVP model (per product decision):** one independent SmartTutor deployment/runtime per customer organization, with multiple users inside that organization.

- One organization's provider catalog (`model_catalog.json`).
- One organization's provider credentials.
- One organization's administrator.
- Its own users and model grants.
- Its own SmartTutor license.
- Its own organization data and learning records.

### Roles
- **Organization administrator:** configures provider connections and API credentials in Settings → Providers; defines model profiles; selects the active LLM model; grants models to users. Admin-only endpoints (`_require_settings_admin`).
- **Ordinary users / students:** receive authorized model profiles through existing grants (`allowed_llm_options`, `apply_allowed_llm_selection`). They are **not** asked to provide API keys in the default organization-managed model. They cannot read provider API keys or unrestricted base URLs (redacted).
- **SmartTutor developer:** does **not** supply credentials for customer organizations.

### Server-side enforcement
- The backend resolves the authorized model from trusted server-side settings (`resolve_generation_model` → `get_llm_config()` → catalog). A user cannot change the organization provider by supplying arbitrary client request fields — the model id comes from the catalog, not the client.
- `apply_allowed_llm_selection()` rejects any selection not in the user's grant (`PermissionError: "This model is not assigned to your account."`).
- Owner-bound bindings (openai_codex, codebuddy, github_copilot, claude_code) are never lent to other accounts through grants (`is_owner_bound`).

---

## 8. Credential visibility and redaction behavior

- `CATALOG_SECRET_MASK = "***"`; `_redact_profile` masks `api_key`, `apikey`, `token`, `secret`, `password`, and `extra_headers` on every catalog read exposed to the API (`redact_catalog_secrets`).
- `restore_catalog_secrets()` replaces `***` placeholders with stored values **only** when writing back, keyed by profile id, so a load/edit/save round trip never sends a real secret to the browser.
- The Settings UI (`GET /settings`, `GET /settings/catalog`) returns redacted catalogs to non-admin users; admins see the redacted view too (secrets never exposed in responses).
- API keys travel only server-side → provider (`complete_with_config` → provider SDK). They are never logged or echoed (error classification is content-free per `generation_contract.classify_error`).

---

## 9. Model grants and unauthorized selection tests

Existing grant machinery (reused, not recreated):
- `redacted_model_access(user_id)` — resolves admin grants + the caller's own personal models; drops owner-bound profiles from grants; marks unavailable profiles.
- `allowed_llm_options()` — grant-filtered option list for ordinary users; full `list_llm_options` for admins.
- `apply_allowed_llm_selection(selection)` — rejects selections absent from the user's grant.
- `has_capability_access(capability)` — server-side gate mirroring the UI.

**Tests confirming enforcement (all pass):**
- `test_drafting_is_disabled_by_default_and_never_falls_back` — disabled by default, `provider_not_approved`.
- `test_practice_is_unconfigured_by_default` / `test_course_generation_is_unconfigured_by_default` — `unconfigured`.
- `test_an_unknown_or_unapproved_generator_is_refused` — `provider_unknown` / `approved_model_missing`.
- `test_a_configured_model_is_not_an_approved_one` — `approved_model_mismatch`.
- `test_a_successful_mock_run_leaves_every_production_rung_false` — readiness never production-ready.
- `test_an_invalid_citation_cannot_become_a_draft` / `test_a_citation_from_an_unsent_page_is_refused` / `test_an_invalid_structured_response_is_refused_safely` — server-side evidence/schema rejection.
- `test_provider_http_failures_are_classified_without_leaking` — no secret leakage.

No new grant test was added; existing coverage was run and passes (see §15).

---

## 10. Local mock-provider vertical proof

**Implemented and run:** `scripts/local_llm_eval/native_config_vertical_proof.py` — an executable end-to-end proof using DeepTutor's existing test-only `MockProvider` (loopback-only, no credential, never production-selected) against the **real native catalog**.

Journey executed and verified:
1. Administrator (local_admin_user) configured a local OpenAI-compatible provider connection + model profile in the native `model_catalog.json` via `ModelCatalogService`.
2. Admin selected the model for SmartTutor generation (`DEEPTUTOR_COURSE_FACTORY_PROVIDER=configured-llm`, `APPROVED_MODEL=mock-verified-model`, `APPROVED_LANGUAGES=en`).
3. Backend resolved the model through native configuration (`resolve_generation_model` → `get_llm_config` → catalog).
4. Real Course Factory `generate_outline` service invoked with a synthetic authorized source document.
5. **Real HTTP request reached the local mock** through the configured profile: `/chat/completions`, model `mock-verified-model`, `authorization_ok=True`, `has_response_format=True`.
6. Response passed existing JSON schema validation (`course-factory.v2:outline`): 3 modules, evidence with document/page/quote.
7. **Citations verified server-side** against the pinned source (6 verified citations).
8. Result stays in review state (`outline_needs_review`); `learner_view()` refused (not auto-published).
9. Practice drafting through the same native configuration: 2 accepted drafts, all `needs_review`, inert (no PracticeItem, no mastery/SRS records).
10. **No cloud fallback** — the mock is loopback-only and there is no fallback routing anywhere in the contract/adapters.

**Locally verified:** proof script exits 0; all assertions pass.

---

## 11. Course outline and practice draft results

Both purposes verified through the native configuration in the vertical proof (§10) and by the existing conformance suite:

| Result | course_outline | practice_draft |
|---|---|---|
| Generation invoked via native config | ✅ (real service) | ✅ (real service) |
| Request reached loopback mock | ✅ | ✅ |
| Schema valid | ✅ (`course-factory.v2:outline`) | ✅ (`question-draft.v1`) |
| Citations verified server-side | ✅ (6 verified) | ✅ (evidence per draft) |
| Review state (not published) | ✅ `outline_needs_review` | ✅ `needs_review` |
| No PracticeItem / mastery fabricated | n/a | ✅ `practice_items == []` |

The existing course evaluation harness (`drafting_eval course`) also passes: **9/9 cases, automated_gate=pass**.

---

## 12. No-fallback and fail-closed results

**No automatic cross-boundary fallback exists.** `generation_contract.execute()` and the feature adapters contain no fallback routing; a provider failure returns a classified error (`generation_error`, `generation_timeout`, `provider_unavailable`, etc.) and the result is stored as a failure — never retried to another provider/model.

**Fail-closed capability validation:** `resolve_generation_model` checks `supports_response_format(binding, model)`. All three SmartTutor purposes require structured JSON output; if the configured model lacks it, generation raises `GenerationUnavailable("structured_output_unsupported")` before any provider call. A model that cannot produce structured output is never silently substituted with another.

**Provider removal/disable:** removing or deactivating the active profile/model makes `resolve_generation_model` raise `GenerationUnavailable("provider_not_configured")`; subsequent generation fails safely with `provider_not_approved`/equivalent, never falling back to cloud.

**Locally verified:** conformance tests `test_a_server_error_is_not_blindly_retried`, `test_a_refused_connection_fails_safely`, `test_a_slow_provider_is_bounded_by_the_contract_timeout`, `test_cancellation_propagates_and_stores_nothing` all pass.

---

## 13. License integration boundary for Phase 4.50

**Not implemented in this phase.** Full license management is deferred to Phase 4.50. This phase defines only the minimal boundary:

| SmartTutor license controls (Phase 4.50) | DeepTutor provider configuration (this phase) |
|---|---|
| Product activation | Provider connections |
| Plan / seats / feature entitlements | API credentials |
| Organization identity | Model catalog |
| Expiration | Active provider/model profiles |
| Deployment entitlement | Model grants |
| | Local endpoints |
| | Provider testing |

Rules documented (not enforced yet):
- A valid SmartTutor license does **not** imply free AI inference; the customer pays its provider directly.
- An unavailable/invalid AI provider is **not** interpreted as an invalid SmartTutor license.
- An expired SmartTutor license must **not** delete user data, course content, source documents, learning progress, or assessment history.
- No license server, payment system, or second provider billing system is created in this phase.

---

## 14. Deployment modes and Shared SaaS limitations

Documented future options (not built):
1. **Customer self-hosted application** — customer runs SmartTutor + configures its own provider in Settings.
2. **Dedicated application instance hosted by SmartTutor** — single-tenant, customer's own provider credentials.
3. **Shared SaaS deployment** — **requires a future tenant-scoped provider/secret design** (not ready).

Shared SaaS requirements documented for the future (not claimed):
- `organization_id` scoping of catalogs/credentials.
- Organization-owned model catalogs and credentials.
- Tenant-specific routing and usage accounting.
- Cross-tenant isolation.
- Tenant-scoped license entitlements.

The local architecture is **global/deployment-scoped** (one catalog per runtime), treated as one organization's configuration. It is **not** organization-scoped multi-tenant, and Shared SaaS readiness is **NOT claimed**.

**Cloud and server independence:** SmartTutor works with cloud providers via the app server's outbound HTTPS; no GPU or local LLM server is required. Local inference is optional and uses the configured provider endpoint. Development is **not** dependent on hardware procurement (server procurement deferred).

---

## 15. Regression results and exact test commands

Commands and results (run on this dev host; no target server required for this phase):

1. **Focused provider/generation tests:**
   `pytest deeptutor/learning/tests/test_course_factory.py deeptutor/learning/tests/test_configured_provider_conformance.py -q`
   → **63 passed**.

2. **Drafting + readiness + test-only generators:**
   `pytest deeptutor/learning/tests/test_question_drafting.py deeptutor/learning/tests/test_provider_readiness.py deeptutor/learning/tests/test_test_only_generators.py -q`
   → **118 passed**.

3. **Complete backend suite:**
   `pytest deeptutor/learning/tests tests/e2e_fixtures -q`
   → **1,476 passed, 1 warning** (matches Phase 4.46 baseline of 1,476; no regressions).

4. **Course evaluation harness:**
   `python -m deeptutor.learning.drafting_eval course --out <fresh-dir>`
   → **9/9 cases, automated_gate=pass** (matches Phase 4.46 baseline).

5. **Vertical proof:**
   `python scripts/local_llm_eval/native_config_vertical_proof.py` (with `DEEPTUTOR_HOME` isolated)
   → **PASSED** (course outline + practice draft through real native catalog → mock → schema → evidence → review state).

6. **Six-suite live acceptance gate:** `bash scripts/e2e/run_live_acceptance.sh --all` — **NOT RUN** this phase (heavy; requires frontend build; no application behavior changed beyond the two generator call sites and the new resolver). Phase 4.46 baseline: 6/6 suites, 47/47 tests — **not reported as a Phase 4.48 result**. Hosted CI and Node 22: **NOT VERIFIED** unless actually run.

No authentication, source ownership, evidence validation, or approval gates were weakened or relaxed.

---

## 16. Inherited failures and NOT VERIFIED items

### NOT VERIFIED (this phase)
- Six-suite live acceptance gate (`scripts/e2e/run_live_acceptance.sh --all`) — not run; no application behavior changed beyond generator call sites + resolver. Phase 4.46 baseline noted, not re-asserted.
- Hosted CI and Node 22 frontend build/typecheck/lint — not run. No frontend or shared API contracts were changed, so frontend tests are not required by the phase, but remain unverified.
- Target Ubuntu / local LLM hardware — server procurement deferred; not applicable to this phase (no local model downloaded or benchmarked).
- Shared SaaS multi-tenant provider routing — explicitly not built; not claimed ready.

### Inherited behavior (unchanged, carried forward)
- Generation is **off by default** (`provider_not_approved`) until the admin enables `configured-llm` with an approved model + languages.
- The deterministic test generator remains test-only and is refused in production.
- Production readiness (`ready_for_production`) is always `False` until a full approval/verification flow (future phase).
- No real provider is selected or activated; no OpenAI/Anthropic credentials added; no paid API called.

---

## 17. Exact final worktree status and changed-file list

### Files added by this phase (untracked, not staged)
- `deeptutor/learning/generation_provider.py` — native-config generation resolver with fail-closed capability validation.
- `scripts/local_llm_eval/native_config_vertical_proof.py` — executable local mock-provider vertical proof.
- `scripts/local_llm_eval/` (pre-existing untracked directory from Phase 4.47) — additionally contains `devhost_integrity_proof.py`, `00_env_discovery.sh`, `01_install_ollama.sh`, `02_pull_models.sh`, `03_benchmark_resources.sh`, `04_benchmark_inference.py`, `05_integration_proof.sh`, `README.md`.

### Files modified by this phase (already in the pre-existing 69 modified tracked files; no previously-clean tracked file was touched)
- `deeptutor/learning/course_factory/generator.py` — `ConfiguredLLMGenerator._complete` uses native-config resolver; `outline`/`lesson` pass purpose.
- `deeptutor/learning/question_drafting.py` — `ConfiguredLLMGenerator.generate` uses native-config resolver.

### Baseline carried forward (untouched by this phase)
- Modified tracked: **69** (all pre-existing; includes the two above).
- Untracked: **229** (pre-existing 228 + this phase's files inside already-untracked directories).
- Staged: **0**.
- HEAD / branch: unchanged (`159ca107d`, `feat/phase-4.19-visual-tutor-foundation`).

### Classification summary
| Item | Status |
|---|---|
| Native provider/settings audit | Implemented |
| SmartTutor generation using native settings | Implemented |
| Local mock-provider vertical proof | Locally verified |
| Fail-closed / no-fallback | Locally verified (tests + proof) |
| Regression (backend 1,476 + course eval 9/9) | Locally verified |
| Live acceptance gate / hosted CI / Node 22 | NOT VERIFIED |
| Target hardware / local LLM benchmark | Not applicable (server procurement deferred) |

---

## Definition of Done — Phase 4.48

- [x] Existing DeepTutor provider/model configuration audited in the actual local checkout (§2–§4).
- [x] SmartTutor uses the existing native configuration instead of an independent parallel model registry (§6).
- [x] All three existing SmartTutor generation purposes (`course_outline`, `course_lesson`, `practice_draft`) pass through native configuration (§6, §10–§11).
- [x] Configured provider verified at the real HTTP boundary using the local test-only provider (vertical proof, §10).
- [x] User model permissions enforced server-side (`allowed_llm_options`, `apply_allowed_llm_selection`, grants; §7–§9).
- [x] API credentials and provider endpoints not exposed to standard users (redaction; §8).
- [x] Provider failure never triggers unauthorized fallback (§12).
- [x] Existing Course Factory review and publication protections intact (proof: review state, no auto-publish; §10–§11).
- [x] Licensing boundary documented without a second provider billing system (§13).
- [x] Cloud operation does not depend on local inference hardware (§14).
- [x] Existing worktree changes preserved; nothing staged/committed/pushed (§17).
- [x] Regressions pass (1,476 backend; 9/9 course eval); inherited failures transparently reported (§15–§16).

**Final instruction honored:** DeepTutor's native provider configuration is reused wherever it exists; SmartTutor generation services connect to it; SmartTutor's commercial responsibility remains software licensing, not reselling or paying for the customer's AI inference.
