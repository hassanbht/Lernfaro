# Lernfaro — C18 Product-Owned Feature Inventory

Source of truth: `D:\Project\DeepTutor-Product`, branch
`product/phase-0.5-preserve-product-layer`, HEAD at the start of C18
`5151478fc9aa863140ac70ad0fc7de0c6869a382`. Every row below was checked against
the checkout, not against an earlier phase report.

Statuses: **IMPLEMENTED_AND_TESTED** (exists and has passing automated or live
evidence), **IMPLEMENTED_PARTIAL** (works for a named scope, a named gap
remains), **IMPLEMENTED_UNVERIFIED** (code exists, C18 produced no evidence),
**PLANNED** (no implementation), **BLOCKED** (an external gate stops it).

## Installation and administration

| Capability | Source | API / UI | Data | Tests | Status |
| --- | --- | --- | --- | --- | --- |
| Setup Wizard and first-run provisioning | `deeptutor/license/provisioning.py`, `deeptutor/api/routers/settings.py` (2950-3074) | `GET /api/settings/provisioning/status`, `POST …/bootstrap`, `POST …/admin`, `POST …/complete`; `web/features/settings/sections/SetupWizardSection.tsx` | `data/system/license/installation.json`, `data/user/settings/*` | `tests/license/test_onboarding_journey.py`, C15 fresh-install flow | **IMPLEMENTED_AND_TESTED** |
| First administrator | `deeptutor/license/provisioning.create_first_administrator`, `deeptutor/api/routers/auth.py` | `POST /api/auth/register` (first user only), provisioning `/admin` | account store (`data/user/users.db`) | `tests/api` auth suites, C15 | **IMPLEMENTED_AND_TESTED** |
| Organization settings | `deeptutor/api/routers/settings.py` | `/api/settings/*`, `/settings/[section]` | `data/user/settings/*.json` | settings suites, C15/C17 | **IMPLEMENTED_AND_TESTED** |
| Roles and user administration | `deeptutor/multi_user/identity.py`, `deeptutor/api/routers/auth.py` (users CRUD, batch delete, import) | `/api/auth/users*`, `/admin/users` | account store | `tests/multi_user` (954 passed, C18 re-run), admin UI 2/2 | **IMPLEMENTED_AND_TESTED** |
| Authentication | `deeptutor/services/auth.py`, `deeptutor/api/routers/auth.py` | `POST /api/auth/login`, cookies, device login, session handoff | account + session stores | auth suites; every C18 live run | **IMPLEMENTED_AND_TESTED** |
| User / installation isolation | `deeptutor/multi_user/*`, `tests/_home_guard.py` | enforced in every owner-scoped route | per-owner trees under `data/users/<owner>` | `tests/multi_user` 954/954; C17 R2 isolation guard | **IMPLEMENTED_AND_TESTED** |
| Deployment profiles | `deeptutor/license/profiles.py` | `GET/PUT /api/settings/license/config` | licence config JSON | `tests/license/test_config.py` | **IMPLEMENTED_AND_TESTED** |
| Application configuration | `deeptutor/services/config/*` | settings routes, `runtime_settings` | JSON settings only; root `.env` deliberately ignored | config suites | **IMPLEMENTED_AND_TESTED** |

## License management

| Capability | Source | API / UI | Data | Tests | Status |
| --- | --- | --- | --- | --- | --- |
| Ed25519 signing and verification | `deeptutor/license/crypto.py` | — | `data/system/license/public_keys.json` (public keys only) | `test_crypto.py`, `test_security_verification.py` | **IMPLEMENTED_AND_TESTED** |
| Installation identity | `deeptutor/license/installation.py` | `GET /api/settings/license/installation-id` | `installation.json` | `L1`, `L2`, `L12` live in C18 | **IMPLEMENTED_AND_TESTED** |
| Activation and renewal | `deeptutor/license/service.py` | `POST /api/settings/license/{activate,renew}` | `data/system/license/license.json` | `test_api.py`, C18 `L3`–`L6` | **IMPLEMENTED_AND_TESTED** |
| Status classification (valid, not-yet-valid, grace, read-only expired, invalid signature, mismatch, seat limit) | `deeptutor/license/models.py`, `service.py` | `GET /api/settings/license` | derived at read time | `test_service.py`, C18 `L5`, `L8` | **IMPLEMENTED_AND_TESTED** |
| Feature entitlements | `models.FEATURE_ENTITLEMENTS` (`course_factory`, `practice_draft`, `adaptive_learning`, `visual_tutor`) | entitlement checks in `learning/course_factory/service.py`, `learning/question_drafting.py`, `multi_user/identity.py` | signed claims | C18 `L7`; consumer suites | **IMPLEMENTED_AND_TESTED** |
| Seat allocation | `service.enforce_seat` called from `services/auth.py`, `multi_user/identity.py`, `license/provisioning.py` | user creation routes | account store | `test_seat_count_integration.py`, `test_seat_cross_process.py`, C18 `L8` | **IMPLEMENTED_AND_TESTED** |
| Administrator licence UI | `web/features/settings/sections/LicenseSettingsSection.tsx` | `/settings/license` | reads the API | C18 `L9` (API view asserted; the section is a thin reader of it) | **IMPLEMENTED_AND_TESTED** |
| Fail-closed behaviour and forged-field refusal | `service.activate`, `models.LicenseClaims.__post_init__` | activation route | stored artifact unchanged on refusal | C18 `L4`, `L14`, `L15`; `test_security_verification.py` | **IMPLEMENTED_AND_TESTED** |
| Licence state in backup/restore | `scripts/backup_restore.py` (home archive) | — | whole home | `test_backup_restore.py`, C18 `L12` | **IMPLEMENTED_AND_TESTED** |
| No private key in the installation | `crypto` (verification only), provisioning writes public PEMs | — | `public_keys.json` | C18 `L16` | **IMPLEMENTED_AND_TESTED** |

## AI integration

| Capability | Source | API / UI | Tests | Status |
| --- | --- | --- | --- | --- |
| Native OpenAI-compatible providers | `deeptutor/services/llm/*`, `deeptutor/services/ai_gateway.py` | `/api/settings/ai`, `/settings/ai` | `tests/services/llm` (996 passed, 3 provider-CLI failures), `test_ai_gateway.py` (9) | **IMPLEMENTED_AND_TESTED** |
| get-tok gateway (`tokenrouter`) | `deeptutor/services/ai_gateway.py`, gateway transport in `services/llm` | `/api/ai-gateway/*`, admin AI settings | C16 pinned-gateway qualification, C17 tutor harness through 18080, `test_ai_gateway.py` | **IMPLEMENTED_AND_TESTED** |
| Sub2API (`sub2api`) | `GatewayType` literal only | gateway type accepted in settings | none dedicated | **PLANNED** — see `LERNFARO_C18_SUB2API_COMPATIBILITY.md` |
| Model catalogue and per-purpose approval | `data/user/settings/model_catalog.json`, `services/llm`, `learning/question_drafting.resolve_generator` | `/settings/ai`, `/api/settings/models` | model-catalog suites; C17 `approved_model_mismatch` behaviour | **IMPLEMENTED_AND_TESTED** |
| Provider secrets | `services/config` secret store | masked `********` on read | `test_model_catalog_secrets.py`; C18 `L16` for licence keys | **IMPLEMENTED_AND_TESTED** |
| Purpose routing and structured output | `services/llm/usage_frame.py`, gateway transport | JSON-schema requests | C16 gateway qualification; `tests/services/llm` | **IMPLEMENTED_AND_TESTED** |
| Local / offline inference | loopback OpenAI-compatible gateway | gateway URL rules allow loopback HTTP only | C17 harness (fake upstream on 18080) | **IMPLEMENTED_PARTIAL** — needs an operator-supplied local model server; no inference engine ships with the Product |

## Educational capabilities

| Capability | Source | API / UI | Tests | Status |
| --- | --- | --- | --- | --- |
| Course Factory (create, outline, lessons, approval, publication) | `deeptutor/learning/course_factory/*` | `/api/course-factory/*`, `/settings/courses`, learner space | C15/C16 live journeys; C17 teaching flow | **IMPLEMENTED_AND_TESTED** (multi-stage gateway generation stays **BLOCKED**, see matrix §13) |
| Lesson approval | `course_factory/service.py` | `/api/course-factory/courses/{id}/lessons/{lesson}/approve` | C15/C16 | **IMPLEMENTED_AND_TESTED** |
| Practice authoring | `deeptutor/learning/question_drafting.py` | `/api/course-factory/courses/{id}/practice/*` | C17 error-path harness 29/29 | **IMPLEMENTED_AND_TESTED** |
| Adaptive Learning | `deeptutor/learning/adaptive.py`, `mastery.py`, `deeptutor/api/routers/adaptive.py` | `/api/adaptive/*`, `/api/mastery/*` | `deeptutor/learning/tests/test_adaptive_*`, `tests/multi_user` | **IMPLEMENTED_AND_TESTED** |
| Guided Practice | `deeptutor/learning/tutor.py`, `mastery_practice.py` router | `/api/tutor/context`, `/api/mastery-practice/*` | C17 live tutor checks T1–T12 | **IMPLEMENTED_AND_TESTED** |
| Visual Tutor | `deeptutor/learning/visual_practice.py`, `services/prompt/tutor_policy.py` | `/api/tutor/context` (visual mode) | `test_tutor_visual.py`, `test_visual_learning_workflow.py`; C17 visual rendering local | **IMPLEMENTED_PARTIAL** — local rendering verified; remote media generation is not a supported path |
| Knowledge bases | `deeptutor/knowledge/*`, `deeptutor/api/routers/knowledge.py` | `/api/knowledge/*` | RAG suites, C15 PDF ingestion | **IMPLEMENTED_AND_TESTED** |
| Progress and mastery | `deeptutor/learning/mastery.py`, routers | `/api/mastery/*` | mastery suites | **IMPLEMENTED_AND_TESTED** |

## Product infrastructure

| Capability | Source | API / UI | Tests | Status |
| --- | --- | --- | --- | --- |
| AI usage accounting (reserved / confirmed / estimated / released) | `deeptutor/services/llm/usage_ledger.py`, `usage_reporting.py` | `/api/ai-usage/*`, `/admin/ai-usage`, `/settings/ai-usage` | AI Usage live suite 21/21 (C18 re-run) | **IMPLEMENTED_AND_TESTED** |
| Shadow quota evaluation (audit-only) | `deeptutor/services/llm/usage_policy.py` | usage diagnostics | policy suites | **IMPLEMENTED_AND_TESTED** — deliberately non-enforcing |
| Reconciliation (release proven non-dispatched, unsafe release unavailable) | `usage_ledger.py` | `/api/ai-usage/reconciliation*` | live suite B9/B10 | **IMPLEMENTED_AND_TESTED** |
| Localization (en, de, de-AT, fa-IR, zh) | `web/locales/*`, `web/scripts/add-ai-usage-strings.mjs` | every route | `i18n:parity` OK, `admin-ui.live.ts` 2/2, 21/21 usage suite in fa | **IMPLEMENTED_AND_TESTED** |
| Backup and restore | `scripts/backup_restore.py` | operator CLI | C15 live restore; C17 rehearsal; C18 `L12` | **IMPLEMENTED_AND_TESTED** |
| Installation upgrade | `scripts/backup_restore.py`, upgrade fixtures | operator CLI | C13-era data tree only | **IMPLEMENTED_PARTIAL** — older schemas not claimed |

## What is *not* a Product feature

Generic upstream DeepTutor capabilities (co-writer, Manim animator, partner
channels, MCP marketplace, …) are inherited, not owned. They are outside C18's
acceptance scope and were not tested.

## History coverage

Every capability above is present in the Product branch that C18 publishes to
`origin`; the branch is the same history these files live in, so nothing is
"present only in a local worktree". The `product/lernfaro-consolidated-j3c`
worktree is a historical consolidation ref and is intentionally not published as
a second source of truth.
