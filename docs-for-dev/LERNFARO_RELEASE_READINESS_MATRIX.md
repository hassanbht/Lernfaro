# Lernfaro release readiness matrix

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
