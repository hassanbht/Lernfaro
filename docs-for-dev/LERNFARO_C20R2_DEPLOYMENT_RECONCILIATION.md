# C20-R2 — deployment reconciliation

**Status: PARTIAL.** The C20-R1 approved local recovery build was still running
when inspected; no second recreation, upgrade or inference was started.

| Item | Result |
|---|---|
| Authoritative Product | `94fc5b9a048051232fecd08f0eeb7f1187105e42`, `product/phase-0.5-preserve-product-layer` |
| Long-lived source | `cfd7fae51474982a904863ec0f738f4b49fd6be7`, `product/lernfaro-consolidated-j3c` |
| Deployment | Docker Compose `lernfaro-r5`, `D:\AI\integration\lernfaro` |
| Active Product container | Original `726792c1…`, old `lernfaro-r5-deeptutor` image `sha256:9dde…` |
| C20-R1 recovery outcome | Build still active; original production-mode container remained active/unhealthy |
| Frontend/backend | Frontend HTTP 200; backend unavailable; healthcheck unhealthy |
| Persistent data | Original bind mounts unchanged; backup verified twice (71 files + 16 SQLite snapshots) |
| Gateway | Existing Wei-Shaw image healthy; Docker-host route returns health 200 |

## Effective versus intended configuration

The saved local configuration is `auth.enabled=true`, `cookie_secure=false`, and
`cors_origins=["http://127.0.0.1:3782"]`. The intended Compose default is
`ENVIRONMENT=development`, but the active container still has
`ENVIRONMENT=production`; production therefore rejects the local HTTP profile.
Its preflight now reports `cookie_not_secure`, `cors_origin_invalid`, and
`bind_host_implicit`. This proves the intended correction was not applied yet,
not that the configuration is wrong for local development. Redis and PocketBase
remain healthy and unchanged.

## C19-R7 compatibility matrix for the deployed source

| Capability | Classification | Evidence |
|---|---|---|
| Native `sub2api_standalone` registration | ABSENT | No source occurrence; only legacy generic `ai_gateway` `sub2api` type |
| Provider-scoped twelve candidates | ABSENT | Candidate module/symbol absent |
| Provider Settings discovery UI/persistence | INCOMPATIBLE | C19-specific source differs; native binding absent |
| C19-R2 single-key 429 safety | ABSENT | `attempts = max(2, len(self._key_pool))` remains |
| Current model-catalog base schema | PRESENT_NOT_VERIFIED | Both default catalogs report version 1; upgrade load/migration not rehearsed |
| Course Factory exact approved-model gate | PRESENT_NOT_VERIFIED | Older source contains generator gates; C19-R7 behavior not accepted on it |
| Worker-owner propagation | PRESENT_NOT_VERIFIED | User context references exist; C19-R7 owner/accounting acceptance was not run here |
| C19-R7 Course Factory/browser acceptance | INCOMPATIBLE | Not the accepted source/image; no C19-R7 evidence applies |
| License / Setup Wizard compatibility | PRESENT_NOT_VERIFIED | Existing data and source services exist; authentic runtime verification blocked by backend |

Conclusion: **AWAITING_COMPATIBLE_RUNTIME_AND_OWNER_KEY_ENTRY.** Do not place the
Gateway API-user key into this old deployment.

## Gates to date

| Gate | Result |
|---|---|
| A recreation outcome verified | PARTIAL — build active, old container unchanged |
| B backend and authenticated settings | BLOCKED |
| C data/license/identity preservation | PASS — verified backup and selected hashes |
| D local-development profile effective | BLOCKED — saved, not active |
| E production fail-closed | PASS — old production container refuses unsafe config |
| F deployment/version reconciliation | PASS |
| G safe upgrade path | PARTIAL — plan supplied; rehearsal not run |
| H Gateway/account preserved | PASS |
| I credential handoff | BLOCKED — compatible runtime required |
| J authenticated discovery | BLOCKED — no compatible configured runtime/key |
| K no unauthorized inference | PASS |
| L GitHub handling | PARTIAL — docs pending review/commit |
