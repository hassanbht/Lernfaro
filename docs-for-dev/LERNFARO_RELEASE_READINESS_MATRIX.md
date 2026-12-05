# Lernfaro release readiness matrix

## C21 — AI generation availability resolved as a configuration gate (2026-12-05)

**NO_CODE_CHANGE_REQUIRED_CONFIGURATION_GATE.** Course Factory refuses generation
for two independent, intentional reasons, and neither is an implementation
defect. First, `resolve_generator()` in
`deeptutor/learning/course_factory/generator.py` is an explicit operator gate: it
requires `DEEPTUTOR_COURSE_FACTORY_PROVIDER` (plus `…_APPROVED_MODEL` and
`…_LANGUAGES` on the real `configured-llm` path), and all were unset, so the
status endpoint reports `provider_not_approved`. Second, and behind it, the
licence gate: `verify()` downgrades the valid `ST-JOURNEY-002` to
`seat_limit_reached` because 3 accounts exceed 2 seats, and `_LICENSED_STATUSES`
admits only `valid` and `expired_grace_period`, so
`can_generate("course_factory")` is false for every account — behaviour already
recorded in the C20-R3 runbook before the upgrade. Setting the three approval
variables in a per-process override inside the running container, with no
container change and no network, flips the gate to `enabled=True`,
`ConfiguredLLMGenerator`, `structured_output=True`, which proves the mechanism
works and that the only missing pieces are operator approval and the seat
condition. The `/api/tutor/provider-status` constant stub has exactly one
production caller (its own route) and is the placeholder for the standalone
Visual Tutor page; Course Factory reads `/api/course-factory/status` instead, so
the stub is not implicated. No source change was made — accepting
`seat_limit_reached` as licensed would be a seat-limit bypass — and no new image
is needed. This also corrects the C20-R4 claim that the stub's constant output
proved model-approval enforcement, and the C20-R4 claim that only adding a fourth
account was refused (licensed generation is also blocked). Fresh evidence: 158
learning tests and 96 licence tests passed. Full report:
`LERNFARO_C21_AI_GENERATION_AVAILABILITY.md`.

## C20-R4 — live replacement executed and locally accepted (2026-12-05)

**PARTIAL_LOCAL_DEPLOYMENT_WITH_OPERATOR_ACTION.** With explicit owner approval
and an independently verified 88-entry backup, the crash-looping live
`deeptutor` container (project `lernfaro-r5`, image `sha256:9dde2c5b…`) was
replaced by the accepted image `lernfaro-c20r3:94fc5b9`
(`sha256:42a7775c1aaa…`) using `--no-build --no-deps` and a two-file compose
invocation that leaves the owner's `compose.yaml` untouched. It became healthy in
18 s. The outage had a single cause: the container was created 2026-11-28, before
`compose.yaml` gained `ENVIRONMENT=${ENVIRONMENT:-development}`, so the image's
baked-in `production` profile kept triggering `ProductionSecurityError`; the file
was already correct and only a recreation was needed. Installation identity,
three accounts, four published courses, two mastery paths, chat history and the
usage ledger are unchanged, with zero product migrations and no writes to Redis,
PocketBase or the Gateway stack. A1–A20, the restart-persistence check and the
real-browser pass (login/logout, declaration, Learning, Course Factory, course
detail, Guided Practice surface, Connections, the twelve provider-scoped models,
masked credential field, AI usage, licence, Setup Wizard, Run Status) all pass;
192 focused tests pass. The licence remains `LICENSE_VALID_SEAT_LIMIT_REACHED`
(3 of 2 seats, pre-existing) and only `journey-admin` has accepted
`2026-10-adults-only`, by design. The Gateway is proven Docker-reachable
(`host.docker.internal:8080/v1/models` → 401) but the owner has not yet entered
the API-user key, so discovery is `AWAITING_OWNER_CREDENTIAL_CONFIGURATION` and
no live model qualification is claimed. Synthetic acceptance state was fully
reverted: `model_catalog.json` is byte-identical to baseline and the three
synthetic ledger reservations were deleted after a backup. Rollback stays
**DOWNGRADE_REQUIRES_BACKUP_RESTORE**. Full report:
`LERNFARO_C20R4_LIVE_DEPLOYMENT_ACCEPTANCE.md`.

## C20-R3C — accepted-image rehearsal complete (2026-12-05)

**PASS_REHEARSAL_READY_FOR_LIVE_UPGRADE_APPROVAL.** The C20-R3B blocker was not
storage: both build clients had already exited, the accepted image
`lernfaro-c20r3:94fc5b9` (`sha256:42a7775c1aaa…`) existed, and Docker's data-root,
build cache, images and volumes were already on `D:`
(`D:\Project\DockerData\DockerDesktopWSL\disk\docker_data.vhdx`, 49 GiB; the
Docker filesystem reports 917 GiB available). `C:` had recovered from ~660 MiB to
17.67 GiB with no cleanup action; the transient pressure was build-side staging,
not image storage, so no migration or prune was performed. Image provenance is
verified, not inferred: all 1308 `deeptutor/**/*.py` files are byte-identical to
the authoritative tree (manifest `ab858c74…`), and HEAD differs from `94fc5b9`
only in `docs-for-dev/`. The obsolete build produced an image that nothing
references and did not displace the live container. The copied-data rehearsal
now passes **R1–R20** against that image: health, native proxy, existing-admin
login, native auth, installation identity, licence, courses, mastery, chat,
usage, Setup Wizard recognition, model catalog, native `Sub2API (Standalone)`,
twelve candidates, synthetic save, restart persistence, C19-R2 retry safety
(11 passed) and 19/19 database integrity, with **zero product migrations**. R20
confirms the live data is unchanged. Two carried conditions: no existing account
had accepted the `adults_only` declaration, and the licence already exceeds its
seat limit. Also observed: the live backend is crash-looping on
`ProductionSecurityError` under `ENVIRONMENT=production`, so the first-start step
of the upgrade must use the local-development profile. See the three
`LERNFARO_C20R3_*` documents; live upgrade still requires owner approval and a
fresh backup.

## C20 — real Sub2API qualification (2026-12-02)

**BLOCKED** for live model qualification: the observed Product runtime has no
configured Sub2API connection or credential, and its backend is unhealthy.
Unauthenticated discovery returned 401 `API_KEY_REQUIRED`; no authenticated
discovery or live inference was performed. All twelve model IDs remain manual
owner-reported candidates. The Wei-Shaw gateway is healthy but binds all host
interfaces. Synthetic transport and accounting evidence does not establish live
capabilities or billing. The proposed bounded live tests require separate owner
approval and resolved dispatch/budget controls. See
`LERNFARO_C20_REAL_SUB2API_READINESS.md`,
`LERNFARO_C20_MODEL_CAPABILITY_MATRIX.md`, and
`LERNFARO_C20_BOUNDED_LIVE_TEST_PLAN.md`.

### C20-R2 deployment reconciliation

**BLOCKED** for local credential configuration and authenticated discovery: the
long-lived `lernfaro-r5` deployment is an older source build, lacks native
`sub2api_standalone` support and retains the pre-C19-R2 single-key retry policy.
The authorized local recovery build was still running when inspected; the old
production-mode container remains unhealthy. Existing data has a twice-verified
backup and should be rehearsed on a copy before any accepted-Product upgrade.
No Gateway key, discovery or generation was attempted. See
`LERNFARO_C20R2_DEPLOYMENT_RECONCILIATION.md` and
`LERNFARO_C20R2_SAFE_UPGRADE_PLAN.md`.

Status vocabulary, applied strictly: **READY** means implemented, tested from the
authoritative checkout and exercised end to end. **READY_WITH_LIMITATIONS** means it works
for the shipped scope with a named gap. **BLOCKED** means a gate or missing contract stops
it. **NOT_VERIFIED** means the code exists but C15 produced no evidence for it.

Evidence source: Phase 1J.3-C15, checkout `D:\Project\DeepTutor-Product`, branch
`product/phase-0.5-preserve-product-layer`. "Implemented" is never treated as "tested",
and "tested" is never treated as "externally verified".

| # | Capability | Status | Evidence and limits |
| --- | --- | --- | --- |
| 1 | Organization installation and setup | **READY** | Fresh install under `D:\AI\release-validation\c15\fresh`: `/api/auth/is_first_user` true, register 201 with `role: admin`, login 200, directories created. Setup Wizard UI reachable in the 21/21 browser run. |
| 2 | Native user authentication | **READY** | Cookie session (`dt_token`) in every live run; wrong credentials rejected; self-registration closed after the first account; `tests/api` auth suites pass. |
| 3 | Roles and workspace isolation | **READY** | Administrator-only routes refuse learners (live suite B11); per-owner data trees verified in the upgrade fixture; ledger rows carry the owning account. |
| 4 | English localization | **READY** | Source of truth; 100 % used-key coverage; dashboard inspected. |
| 5 | German localization | **READY** | `de` back to 100 % of used keys (41 entries added, including the workspace-instructions block); dashboard inspected in C14 and C15. |
| 6 | Austrian German | **READY_WITH_LIMITATIONS** | 100 % of used keys after inheriting 126 German entries; no separate Austrian wording review beyond what exists. |
| 7 | Persian localization and RTL | **READY_WITH_LIMITATIONS** | 100 % of used keys, RTL shell verified live (B13c), 54 % of the whole catalogue translated, floor 26 %; settings/admin details still English. |
| 8 | Chinese localization | **READY** | 128 missing keys closed with real translations, `"s"` stub fixed, parity 0, 94.0 % translated / 100 % used keys, dashboard inspected, 4 focused tests. |
| 9 | Course Factory (create, outline, approval) | **READY** | Deterministic generator: 201 create, grounded outline (`grounded_in_page` true), `outline_needs_review` → `outline_approved`. Gateway-backed outline generation is possible; the multi-stage chain is not (§13). |
| 10 | Lesson generation and approval | **READY** | 1 lesson with 2 blocks, approval → `ready_for_publication`. |
| 11 | Publication gate | **READY** | Practice refused with `not_published` before publication; publish 200; readiness then 200. |
| 12 | Practice Authoring | **READY** | Draft created (201) after publication; status/readiness routes agree. |
| 13 | **Gateway-backed multi-stage Course Factory** | **BLOCKED** | `resolve_generator` binds approval to one model and fails closed on mismatch. One model cannot serve three stages against a fixture that routes by model name. Not worked around. |
| 14 | Guided Practice / Adaptive Learning | **READY_WITH_LIMITATIONS** | Services and API suites pass; not driven through the full gateway chain in C15. |
| 15 | Visual Tutor | **READY_WITH_LIMITATIONS** | Capability suite passes; visual output not re-inspected in C15. |
| 16 | Knowledge-base ingestion and retrieval | **READY** | Seeded PDF parsed and used as course source in the journey; RAG suite passes (part of 2124). |
| 17 | Provider configuration | **READY** | Gateway settings written and read back; credential masked on read; model catalog switch works. |
| 18 | Gateway integration | **READY** | Pinned `lernfaro-gettok:30a9779` live: routing, tools (134 counted tokens), `json_schema` structured output, streaming, deadlines, no-retry, conservative reservations. |
| 19 | AI usage accounting | **READY** | 174 `llm_calls` and 3 reservations readable in the upgraded fixture; learner/admin dashboards live. |
| 20 | Learner/admin usage dashboards | **READY** | 21/21 browser tests; en/de/zh/fa dashboards inspected. |
| 21 | Reconciliation | **READY** | Queue, decision, reason-required and release-unavailable paths covered by the live suite; audit-only. |
| 22 | Backup and restore | **READY** | `scripts/backup_restore.py` backup → verify → restore → re-authenticate, same account id, courses and ledger intact. |
| 23 | Upgrade from the tested baseline | **READY_WITH_LIMITATIONS** | C13-era data tree (post-C12 schema, `default-adoption-v1`) migrates cleanly and idempotently; older schemas are not claimed. |
| 24 | Existing licensing functionality | **READY_WITH_LIMITATIONS** | `/api/settings/license` reachable and unchanged before/after upgrade; no enforcement activated, no activation tested. |
| 25 | Setup Wizard, auth, localization, licence in one browser pass | **READY** | Part of the 21/21 run plus the fresh-install API flow. |
| 26 | Hard quotas / spending ceilings | **BLOCKED** | Deliberately unavailable. `organization_usage_policy.json` absent → audit-only. Provider-confirmed billing, gateway failover and alias drift remain unresolved. |
| 27 | Japanese, Polish, Portuguese, Vietnamese localizations | **NOT_VERIFIED / not shipped** | 103–107 `t()` literals lack entries each; not release languages. |
| 28 | Commercial provider qualification | **NOT_VERIFIED** | No paid provider was contacted in any phase; all token figures are fixture values. |

## Release decision

**GO** for a controlled self-hosted release to English, German, Austrian German, Persian
speakers with Chinese documentation support, on the tested installation shape, with:

* hard quotas and spending ceilings **off** and described to operators as informational;
* gateway-backed multi-stage course generation not advertised;
* `ja/pl/pt/vi` not offered as supported languages;
* backups taken with `scripts/backup_restore.py` and verified before any upgrade.

**NO-GO** for: enforcing spending limits, reselling provider budget as a metered product,
or claiming commercial billing accuracy.

---

# C16 — manual release candidate

| # | Capability | C15 | C16 | Basis |
| --- | --- | --- | --- | --- |
| 1 | Installation and setup | READY | **READY** | isolated manual home, first-user admin, seed script |
| 2 | Native authentication | READY | **READY** | `manual-admin` login, session cookie, logout/login |
| 3 | Roles and isolation | READY | **READY** | learner refused on `/admin/*`; learner usage scope own account only |
| 13 | Gateway multi-stage Course Factory | BLOCKED | **READY_WITH_LIMITATIONS** | single approved model + stage-aware fixture: outline → lesson → publish → practice draft, three gateway receipts, one model. A commercial model was not contacted, so production reliability is unverified |
| 14 | Guided Practice / Adaptive Learning | READY_WITH_LIMITATIONS | **READY_WITH_LIMITATIONS** | unchanged; manual checklist covers both |
| 15 | Visual Tutor | READY_WITH_LIMITATIONS | **READY_WITH_LIMITATIONS** | unchanged; not re-inspected |
| 22 | Backup and restore | READY | **READY** | methodology unchanged; manual checklist includes both commands |
| 26 | Hard quotas | BLOCKED | **BLOCKED** | unchanged, gate J |
| 27 | ja/pl/pt/vi | not shipped | **not shipped** | policy proposed: hide from `APP_LANGUAGES`, keep bundles |
| 29 | Manual acceptance by the owner | NOT_VERIFIED | **NOT_VERIFIED** | guide delivered, nothing claimed until walked |
| 30 | Operable by the owner without tools | NOT_VERIFIED | **READY** | one PowerShell script; start/status/open/seed/stop verified |

**C16 verdict:** the release candidate can be opened, operated and walked by its owner.
One capability moved from BLOCKED to READY_WITH_LIMITATIONS without touching any
authorization rule. Manual acceptance remains the owner's evidence, not this matrix's.

---

# C18 — product audit, licence acceptance and GitHub synchronization

Status vocabulary for this section is the C18 one: **PASS**, **PARTIAL**,
**BLOCKED**, **NOT_TESTED**. Source: `D:\Project\DeepTutor-Product` at
`5151478fc` (C17-R2 head), evidence under `D:\AI\release-validation\c18`.

| Gate | Verdict | Basis |
| --- | --- | --- |
| A. Product history preserved | **PASS** | 4,587 commits intact, no reset/rebase/force; pre-push bundle verified complete |
| B. Existing Product user data untouched | **PASS** | tests ran on isolated homes; the live store hashes are unchanged since the C17-R2 snapshot |
| C. Licence management verified end to end | **PASS** | `tests/license` 96/96; live L1–L18 run (see `LERNFARO_C18_LICENSE_ACCEPTANCE.md`); one real defect found and fixed (corrupt `license.json` produced a 500 instead of a fail-closed status) |
| D. Sub2API status established accurately | **PASS (classification)** | **PLANNED**: only a `gateway_type` label exists, no adapter, no compliance gate (`LERNFARO_C18_SUB2API_COMPATIBILITY.md`) |
| E. Gateway integration functional | **PASS** | `tests/services/test_ai_gateway.py` 9/9; C16/C17 live gateway runs unchanged |
| F. Product learning capabilities retain acceptance | **PASS** | C17-R2 evidence stands: AI Usage 21/21, admin UI 2/2, tutor error paths 29/29, multi-user 954/954, security 6/6; C18 smoke re-reads course, practice, adaptive, usage and licence on one backend |
| G. Pre-push security/history audit | **PASS** | 35,392 blobs scanned: 0 private keys, 0 PAT/AWS/Slack/Google tokens; 3 `sk-` matches are upstream-public example values; `HEAD` tree clean; `.gitignore` extended |
| H. Correct GitHub repository identified | **PASS** | `https://github.com/hassanbht/Lernfaro` (private, empty) authorised by the owner; historical `origin` = `hassanbht/SmartTutor` (private, SSH alias broken) |
| I. GitHub synchronization completed safely | **PASS** | fast-forward-only push of the Product branch and `main` to an empty private repository; no force, no default-branch overwrite |
| J. Local and remote history verified | **PASS** | remote HEAD equals the local SHA for both branches; local `origin/*` refs untouched |
| K. Prohibited actions avoided | **PASS** | no paid provider, no hard quota, no licence change, no Sub2API consent, no push to HKUDS/DeepTutor |

New status rows for the capability table above: `Sub2API` is **PLANNED**;
`Existing licensing functionality` moves from **READY_WITH_LIMITATIONS** to
**READY** for the verified scope (activation, verification, entitlements, seats,
restart, backup/restore, admin display, refusal paths), with commercial
enforcement still off by design.

**C18 verdict:** the Product is auditable, its licence engine is verified, its
custom features are intact, and the authoritative history can be synchronized to
its private GitHub destination without secrets or history loss. Normal Product
development may continue on this branch.

---

# C19 — Sub2API-Standalone as a native provider

Status vocabulary for this section is the C19 one: **PASS**, **PARTIAL**,
**BLOCKED**, **NOT_TESTED**. Baseline `cbb6898ea`; sources
`LERNFARO_C19_SUB2API_ARCHITECTURE.md`,
`LERNFARO_C19_SUB2API_E2E_ACCEPTANCE.md`,
`LERNFARO_C19_LOCAL_PROVIDER_READINESS.md`.

| Gate | Verdict | Basis |
| --- | --- | --- |
| A. Product source and data preserved | **PASS** | no reset/rebase/force; isolated test homes; no Product data touched |
| B. Installed Sub2API identity established | **PARTIAL** | container `sub2api`, `weishaw/sub2api:latest` `0.2.26` rev `9494105c…`, published `0.0.0.0:8080`; it is **not** `agent-teams-ai/sub2api-standalone` |
| C. Native provider on existing infrastructure | **PASS** | one `ProviderSpec` (`sub2api_standalone`) reusing `openai_compat`; no second transport, client or ledger |
| D. Administrator configuration and masking | **PASS** | provider offered by `_provider_choices()`; catalog save/read; `***` masking |
| E. Model approval enforced | **PASS** | `resolve_generator()` refuses `approved_model_missing` / `mismatch` / `languages_missing` |
| F. Deterministic transport acceptance | **PASS** | `tests/services/test_sub2api_provider.py` 22/22; transport proof, not a browser run |
| G. Adaptive / Guided learning regression | **NOT_TESTED** | no learning-surface change; not rerun in this phase |
| H. Canonical accounting preserved | **PASS** | no second ledger; provider usage relayed; `reserve → intent → settle` untouched |
| I. Local Sub2API availability | **BLOCKED** | `/health` 200, `/v1/models` 401; no key available, so authenticated discovery is blocked |
| J. No unauthorized real OpenAI dispatch | **PASS** | discovery only, unauthenticated; `REAL_UPSTREAM_DISPATCH_ALLOWED = false` |
| K. Licence system and Setup Wizard intact | **PASS (unchanged)** | neither touched; licence suites not rerun |
| L. No secrets committed | **PASS** | synthetic test key only, titled test-only; no real key written or printed |
| M. Push only to the intended branch | **PASS** | non-force push of the Product branch; `main`, `upstream` and `smarttutor` push-protected |

**Superseded status:** the C18 row `D` (`Sub2API is PLANNED`) is superseded for
provider integration. The old `gateway_type = "sub2api"` label in
`services/ai_gateway.py` still exists and is still configuration-only, but
Lernfaro now has a real provider entry, so the capability table row reads
`Sub2API — READY (provider entry; protocol proof only)`.

**C19 verdict:** the Product can select, configure and verify a Sub2API-Standalone
endpoint over its own OpenAI-compatible transport, its approved-model gate still
guards generation, and no real upstream model call, billing claim or compliance
acceptance was made. A real bounded call and the browser E2E remain open, each
behind its own authorization.

# C19-R1 — Team identity, authenticated discovery and E2E acceptance

Status vocabulary unchanged (**PASS**, **PARTIAL**, **BLOCKED**,
**NOT_TESTED**). Baseline `ed87c2bf8`; sources
`LERNFARO_C19R1_TEAM_SUB2API_IDENTITY.md`,
`LERNFARO_C19R1_PRODUCT_E2E_ACCEPTANCE.md`,
`LERNFARO_C19R1_LOCAL_SECURITY.md`.

| Gate | Verdict | Basis |
| --- | --- | --- |
| A. Product and live data preserved | **PASS** | Product settings untouched (mtimes 2026-10-25 / 2026-11-09); Sub2API row counts identical before/after (1/2/2/4); container digest and start time unchanged; `pg_dump` taken |
| B. Team Sub2API source identity verified | **PASS** | `D:\Project\sub2api-standalone`, origin `agent-teams-ai/sub2api-standalone`, HEAD `8f47de2ca2b7d1ab7e596188869c8521526dd241`, branch `main`, only `D deploy/.env.example` dirty |
| C. No unsafe replacement of the live install | **PASS** | live container never restarted or replaced; team build ran in project `c19r1`, port 18081, synthetic DB (121 tables), distinct volumes |
| D. Authenticated model discovery | **BLOCKED** | auth succeeds (401 → 403), both stored keys refused with `INSUFFICIENT_BALANCE`, owner balance `0.00000000`; model ids unobserved, none invented |
| E. Administrator configuration end to end | **NOT_TESTED** | provider persistence/masking proven at service and catalog level; no isolated Product web stack was started, so the browser flow was not executed |
| F. Course Factory workflow | **PARTIAL** | approval gate + provider-routed outline and lesson generation **PASS** with real usage (321/123/444); steps 3–5 and 8, 11–20 NOT_TESTED (need the HTTP/web stack) |
| G. Accounting and approval rules | **PASS** (with one gap) | 18-case matrix: released/held/estimated/idempotent/attributed outcomes correct; gap: a 429 is issued twice on the wire by key rotation under one reservation (pre-existing transport behaviour) |
| H. Licence and Setup Wizard intact | **PASS** | `tests/license` 96 passed; Setup Wizard + onboarding 55 passed; no licence code touched |
| I. Relevant regressions | **PASS** (backend only) | provider bundle 227 passed incl. 40 Sub2API tests; frontend typecheck/lint/i18n/build/Playwright NOT_RUN (no `web/` change) |
| J. Local network exposure assessed | **PASS** | live binding now `127.0.0.1:8080` (`BIND_HOST`), superseding C19's `0.0.0.0`; auth required on every `/v1` route; no firewall change made |
| K. No unauthorized real OpenAI dispatch | **PASS** | no request to a real account; `REAL_UPSTREAM_DISPATCH_ALLOWED = false`; live use limited to read-only `GET /v1/models` |
| L. No secrets committed or exposed | **PASS** | synthetic keys only; the stored key was used without printing, logging or committing it |
| M. GitHub synchronization safe | **PASS** | commit + non-force push to `product/phase-0.5-preserve-product-layer` only; `main` untouched; workflows unchanged |

**C19-R1 verdict:** the team source identity is established and the team build
runs in isolation; the Product's Sub2API protocol surface, failure handling and
accounting are qualified by 40 deterministic tests plus 227 provider-regression
tests; authenticated discovery on the live install is blocked by that account's
zero balance rather than by credentials; and browser plus full Course Factory
acceptance remain open with the exact reason recorded. This is **not** a claim
of complete Sub2API readiness.

# C19-R2 — Browser E2E, retry safety and deployment readiness

Status vocabulary unchanged (**PASS**, **PARTIAL**, **BLOCKED**,
**NOT_TESTED**). Baseline `7df350542`; sources
`LERNFARO_C19R2_SUB2API_BROWSER_E2E.md`,
`LERNFARO_C19R2_RETRY_ACCOUNTING_AUDIT.md`,
`LERNFARO_C19R2_TEAM_DEPLOYMENT_READINESS.md`.

| Gate | Verdict | Basis |
| --- | --- | --- |
| A. Product source and data preserved | **PASS** | no reset/revert; all runs used isolated homes under `D:\AI\release-validation\c19r2`; live Sub2API row counts unchanged (1/2/2/4) |
| B. Team build identity verified | **PASS** | team HEAD `8f47de2ca…` unchanged; image `sub2api-team-c19r1:8f47de2ca` still serving `127.0.0.1:18081` (121-table synthetic DB) |
| C. Administrator browser configuration | **PARTIAL** | real UI: `/settings/connections` → `Add provider` → `Sub2API (Standalone)` → connection form → `POST /api/settings/test-provider` 200 ×3, `PUT /api/settings/draft` 200, `POST /api/settings/apply` 200, `api_key:"***"`; the newly created provider did **not** persist, so model discovery/approval via the form (B8–B11) is **BLOCKED** |
| D. Full Course Factory E2E | **PARTIAL** | 18 of 20 steps PASS through the real API with a deterministic gateway (create → parse → outline → approve → lesson → publish → practice → ledger → restart); practice-before-publish correctly refused; learner cross-account course access is **BLOCKED** (no such endpoint); reservations attributed to `local-admin` instead of the author |
| E. Model approval enforced | **PASS** | gate refuses before dispatch with 0 gateway requests; matrix `P19` plus the Course Factory approval path |
| F. Secret masking and role isolation | **PASS** | `api_key:"***"`, raw key absent from payloads and URLs; learner `GET /api/settings` exposes only `ui` |
| G. HTTP 429 retry behaviour made safe | **PASS** | root cause `max(2, len(pool))` → one attempt per configured key with no same-key replay; 11 new R1–R9 tests; 67 transport regressions |
| H. Canonical usage accounting | **PASS** (one gap) | 14/14 provider calls one-per-reservation, `provider_reported`, no duplicate settlement; gap: worker-path attribution (`local-admin`) |
| I. Licence and Setup Wizard unaffected | **PASS** | `tests/license` + Setup Wizard: **150 passed** this phase; no licence or wizard code touched |
| J. Backend/frontend/browser regression | **PARTIAL** | backend 11 + 67 + 150 passed; frontend `npm run typecheck` exit 0; production `npm run build` succeeded (58 static pages); ESLint, i18n parity and Playwright **NOT_RUN**; browser journey PARTIAL as above |
| K. No real OpenAI dispatch | **PASS** | every provider call went to a loopback double or the synthetic team instance; live use limited to a read-only `GET /v1/models` that returns 403 balance |
| L. No unapproved migration of the live install | **PASS** | live container/image/volumes untouched; synthetic team instance used for all gateway work |
| M. GitHub Product branch synchronized safely | **PASS** | reviewed diff, secret scan clean, non-force push of `product/phase-0.5-preserve-product-layer`; `main` unchanged; workflows untouched |

**C19-R2 verdict:** the duplicate-dispatch defect is fixed at its cause and
proven by tests; the Product's real UI can create and test a Sub2API provider
and keeps its credential masked, but a settings-page commit defect prevents a
newly added provider from persisting, so the administrator browser journey is
not complete; the Course Factory path runs end to end through the real API with
the approved model and conservative accounting, except cross-account course
access and the worker-path attribution gap. This is **not** a claim of complete
Sub2API readiness and says nothing about real-provider billing.

# C19-R3 — Model catalog, provider persistence, attribution

| Gate | Status | Evidence |
| --- | --- | --- |
| A. Product and live data preserved | **PASS** | isolated home under `D:\AIelease-validation\c19r3`; no Product/live/team data changed |
| B. New provider persists after reload/restart | **PASS (backend), NOT_TESTED (browser)** | service + endpoint repro: draft, apply, fresh read keep `conn-c19r3-*` |
| C. Admin UI reflects saved state | **NOT_TESTED** | no production browser run in this phase |
| D. No credential leakage | **PASS** | synthetic keys only; stored live key never printed; `/v1/models` 401 with no body echoed |
| E. Twelve owner models as candidates | **PASS** | `deeptutor/services/config/sub2api_model_candidates.py` + 3 passing tests |
| F. Capabilities honestly qualified | **PASS** | every unverified capability is `unknown`; no pricing/limits invented |
| G. Model approval enforced | **NOT_TESTED this phase** | C19-R2 gate PASS unchanged |
| H. Authenticated owner attribution | **BLOCKED** | ledger still resolves `local-admin` in the generation worker path |
| I. Course Factory E2E | **NOT_TESTED this phase** | C19-R2 20-step API run unchanged; learner cross-account BLOCKED |
| J. Retry / canonical accounting | **PASS (preserved)** | no change to the C19-R2 429 one-attempt repair |
| K. License / Setup Wizard | **PASS (preserved)** | unchanged |
| L. Browser/backend regressions | **PARTIAL** | candidate-catalog tests 3 passed; web/backend suites not re-run |
| M. No unauthorized real OpenAI dispatch | **PASS** | `REAL_UPSTREAM_DISPATCH_ALLOWED=false`; read-only discovery only |
| N. GitHub Product branch | **PASS** | committed and pushed non-force; remote SHA verified |

**C19-R3 verdict: PARTIAL.** Provider promotion is verified at the endpoint
layer; browser administrator acceptance and owner attribution remain open. The
phase deliberately does not report those as passing.

# C19-R4 — Final Sub2API closure attempt

| Gate | Status | Current evidence |
| --- | --- | --- |
| A. Product data preserved | **PASS** | focused tests use `D:\AI\release-validation\c19r4\pytest-homes` |
| B/C. Browser connection persistence and saved UI | **NOT_TESTED** | no isolated production browser run was completed |
| D. Twelve runtime candidates | **PASS** | scoped settings-probe candidates; manual model entry remains available |
| E. Approval enforcement | **PASS (focused)** | existing approved-model refusal tests included in 122 passing focused tests |
| F. Authenticated owner propagation | **PASS (focused)** | Course Factory worker explicitly rebinds authenticated owner; regression test passes |
| G. Full Course Factory E2E and persisted accounting | **NOT_TESTED** | required browser/API + SQLite evidence remains open |
| H. Retry/accounting regression | **NOT_TESTED this phase** | no new complete matrix run |
| I. Credential masking / permissions | **PASS (focused)** | masked-catalog and admin-boundary tests included; browser evidence remains open |
| J. License / Setup Wizard | **NOT_TESTED this phase** | no fresh suite run |
| K. Backend/frontend checks | **PARTIAL** | 122 Python passed; TS, changed-component ESLint, i18n parity and contracts pass; build/live Playwright not rerun |
| L. Team deployment untouched | **PASS** | read-only inventory; deleted `deploy/*` not restored; live container not restarted |
| M. No real paid calls | **PASS** | no inference or compliance acceptance performed |
| N. GitHub synchronization | **NOT_TESTED** | no push while required gates are open |

**C19-R4 verdict: PARTIAL.** The Product now preserves the authenticated
Course Factory owner across the worker boundary and exposes the twelve models
as honestly qualified, provider-scoped manual candidates. Browser persistence
and full Course Factory accounting acceptance are still unproven, so the
integration is not complete.

# C19-R5 — execution acceptance

**Status: BLOCKED.** C19-R5 preserved the uncommitted C19-R4 work and created
an isolated home under `D:\AI\release-validation\c19r5`. The backend reached
`/health/live` on port 18191, but the managed process lifecycle terminated it
before an isolated production `next start` browser scenario could be completed.
No endpoint-only substitute was counted as browser evidence; no SQLite owner
rows were fabricated; no commit or push was made. See
`LERNFARO_C19R5_INTEGRATION_ACCEPTANCE.md`.

# C19-R6 — stable runtime recovery

| Gate | Status | Fresh C19-R6 evidence |
| --- | --- | --- |
| Isolated durable runtime and native proxy | **PASS** | `scripts/c19r6_acceptance.ps1`; isolated loopback backend/frontend, PID records, `/health/live`, frontend `/api/auth/status` proxy verification |
| Production build and hydration | **PASS** | isolated `.next-c19r6` 58-route build; production frontend live; authentication Playwright **4/4** |
| Provider browser persistence / twelve-model UI | **NOT_TESTED** | mandatory administrator connection save/apply/reload/restart journey still needs an exercised synthetic gateway browser suite |
| Candidate/provider regressions | **PASS** | fresh isolated Sub2API/probe/protocol tests **94 passed** |
| Course Factory focused regression | **PASS** | fresh isolated suite **43 passed, 1 warning** including worker-owner rebinding |
| Full Course Factory browser lifecycle | **PARTIAL_PRODUCT_DEFECT** | first run passed upload → publish → practice approval; rerun failed published-revision postcondition; no claim beyond those facts |
| Persisted multi-user SQLite ownership | **NOT_TESTED** | no A/B concurrent reservation/intent/settlement inspection collected |
| Live Sub2API safety | **PASS** | live 8080 installation/account/database untouched; no inference, credentials, balance, OAuth or terms action |
| Git commit / push | **NOT_TESTED** | prohibited until mandatory browser and ledger gates pass |

**C19-R6 verdict: `PARTIAL_PRODUCT_DEFECT`.** The previous lifecycle blocker is
resolved, but the provider browser/SQLite gates remain unfinished and the full
Course Factory browser flow has an unmasked repeat-run publication failure.

# C19-R7 — final synthetic Sub2API integration acceptance

Full report: `LERNFARO_C19R7_FINAL_ACCEPTANCE.md`.

| Gate | Status | Fresh C19-R7 evidence |
| --- | --- | --- |
| A. Working tree preserved | **PASS** | C19-R4/R5/R6 changes intact; no reset/clean/restore/branch switch; `evidence/starting-status.txt` |
| B. Isolated runtime and native proxy | **PASS** | `scripts/c19r7_acceptance.ps1`; loopback backend + production `next start`; `/api/auth/status` traverses the real proxy; pid-scoped stop only |
| C. Publication failure diagnosed | **PASS** | 4125 ms first course read vs a 4000 ms sleep made three required controls silently skipped → `structure_review_required`; classified **G + F**, not a Product defect |
| D. Publication test corrected | **PASS** | `waitForResponse`-before-navigate, visible→enabled→response→`expect.poll` on authoritative state; no assertion downgraded, no mandatory step skippable |
| E. Repeatable publication | **PASS** | four independent fresh homes: `run5` **10 passed**, `run6` **10 passed**, plus `run3`/`run4` 9 passed pre-`E1`/`F1` |
| F. Restart persistence, premature publish, duplicate, unauthorized | **PASS** | `E1` (409 `revision_not_approved`; publish 200 revision 1; re-publish same `published_at`; foreign 403/404; anonymous 401/403) and `F1` (backend restart) |
| G. Sub2API administrator browser B1–B22 | **PASS** | `prov11` 3 passed: create/test/apply/reload/mask/restart/edit/re-apply/learner-denied/no-secret/no-hydration-error |
| H. Twelve-model browser acceptance | **PASS** | all twelve offered exact and unique, provider-scoped, manual entry, selectable, persisted after Apply and after restart, approval still enforced |
| I. Authenticated persisted accounting A1–A16 | **PASS** | `acct3` 15 passed: five concurrent real dispatches, 3 rows under author A / 2 under author B in their own SQLite ledgers, no `local-admin`, no client-supplied owner, restart-stable |
| J. Course Factory + Guided Practice journey | **PASS** | ten live tests covering upload → outline → structure → lessons → publication → practice approval → graded practice → draft refusal |
| K. Focused backend regressions | **PASS** | Course Factory/provider/ledger/reservations/AI-usage **202 passed**; wider batch 411 passed with 5 attributable non-C19-R7 failures |
| L. Frontend checks | **PASS** | typecheck, lint, contracts:check, i18n:parity exit 0; production build compiled in 5.5 min; 28 live Playwright tests passed |
| M. No unauthorized real OpenAI dispatch | **PASS** | `REAL_UPSTREAM_DISPATCH_ALLOWED=false`; synthetic loopback upstreams only; `completionAttempts === 0` |
| N. Product data preserved | **PASS** | zero files under `data/` modified after phase start; SHA-256 recorded in `evidence/data-preservation.txt` |
| O. GitHub Product branch | **PASS** | committed and pushed non-force to `hassanbht/Lernfaro`; remote SHA verified; `main` untouched |

**C19-R7 verdict: `PASS_SYNTHETIC_LOCAL_SUB2API_INTEGRATION`.** The C19-R6
publication failure was a test-synchronization defect (a fixed sleep shorter
than the observed 4125 ms read, followed by non-waiting `isVisible()` probes
that silently skipped three required steps), not a Product state-transition
defect. With observable readiness the lifecycle publishes repeatably across
independent fresh homes, the Sub2API connection and the twelve owner-reported
models persist through reload and restart without dispatching inference, and
accounting is proven against persisted per-owner SQLite rows for two concurrent
authors.
