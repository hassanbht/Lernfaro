# Production Operations and Recovery (Phase 4.7)

Operational deployment, health/readiness semantics, resource limits, and a
non-destructive backup/restore procedure for DeepTutor's **mixed persistence
architecture**. This document describes what is implemented and verified in the
repository today; it does **not** claim commercial release readiness, RPO/RTO
targets, or legal clearance.

## 1. Status

Implemented in Phase 4.7 (verified by tests listed in §10):

- Readiness (`/health/ready`) now reflects a **configured-but-unavailable
  required PostgreSQL service** and **missing schema migrations** (stable codes,
  no secrets) instead of reporting a false-positive "ready".
- A non-destructive, integrity-verified **backup/verify/restore tool** for the
  application data tree (`scripts/backup_restore.py`, backed by
  `deeptutor/services/ops/backup.py`).
- Graceful shutdown disposes the readiness-probe PostgreSQL engine pool.
- This operations/recovery runbook.

Still open (not implemented in this phase's scope): wiring the PostgreSQL
account store into the production identity path (Phase 4.6 left it as an
explicitly testable foundation), secret-management infrastructure
(Vault/KMS-style), external monitoring, TLS, and load balancing. See §11.

## 2. Persistence and deployment inventory

Sources: code inspection of the current checkout (no production data touched).

| Component | Store / location | Required? | Persists? | Backup | Notes |
| --- | --- | --- | --- | --- | --- |
| FastAPI backend | process | required | — | — | entry: `deeptutor/api/main.py`; lifespan runs production checks first |
| Next.js frontend | static build inside container (`web/`) | required | — | rebuilt from source, not backed up | served on port 3782; talks to API over configured base URL |
| Runtime settings | `data/user/settings/*.json` | required | yes | yes | provider catalog, system/auth/integrations settings; credentials live here and must never be printed or committed |
| Accounts | `data/system/auth/users.json` (+ grants) | required (until PostgreSQL adoption) | yes | yes | identity, roles, `token_version`, disabled state; PG foundation not yet the authoritative store |
| MarginNote 4 devices | `data/user/marginnote4/<kb>.db` (SQLite) | optional feature | yes | yes (SQLite snapshot) | device tokens bound to `owner_id`; legacy unbound rows stay unusable |
| Chat/session history | `data/user/chat_history.db` (SQLite) | required | yes | yes (SQLite snapshot) | per-owner scoped records |
| Workspace session/catalog/activity SQLite | per-account trees under `data/users/`, `data/system` | required | yes | yes (SQLite snapshot) | created on demand |
| Learning stores (`mastery.sqlite3`, practice) | `data/users/<u_>/learning/...` | required | yes | yes (SQLite snapshot) | created on demand |
| Reading catalogs | `_catalog.sqlite3` under reading root | required | yes | yes (SQLite snapshot) | created on demand |
| Knowledge bases | `data/knowledge_bases/<name>/` | required | yes | yes | manifests + raw files + derived indexes |
| Memory / partners / cron | `data/memory/`, `data/partners/`, `data/cron/` | optional features | yes | yes | `memory/trace/` excluded (debug artifact) |
| Original uploads & derived assets | under `data/users/`, `data/user/workspace` | required | yes | yes | file bytes stay in files, not in a database |
| PocketBase (optional sidecar) | `data/pocketbase/` where deployed | optional | yes | yes (file tree) | enabled only when `integrations.pocketbase_url` set; **write quiesce recommended during backup** (see §6) |
| Redis | container, AOF `./data/redis` | optional dev/prod coordination | partially | optional | runtime coordination state; loss is recoverable by design |
| Sandbox runner | sidecar container, `data/cli-apps` read-only | required for exec tools | binaries only | optional | app **fails closed** without it — it never falls back to host execution |
| PostgreSQL (account/security foundation) | server, `dt_accounts` + `dt_schema_migrations` | optional until identity integration | yes | via `pg_dump` (recommended once authoritative) | migrations are operator-run; see §5 |
| Logs / temp | `data/user/logs/`, `user/.runtime/`, `parse_cache/` | required to run | regenerable | **excluded** | disposable caches/temp trees |

Boundary summary: **PostgreSQL holds nothing authoritative yet** — the account/
security foundation (Phase 4.6) is not wired into identity resolution. All
durable product data lives in the `data` tree (JSON + SQLite + files); PocketBase
and Redis are optional coordination/auth sidecars. A PostgreSQL-only dump is
**not** a complete product backup until that changes.

## 3. Deployment paths (reproducible, product-owned)

- **Product path:** build from the reviewed local checkout.
  `python scripts/docker_compose.py -f docker-compose.ghcr.yml up -d` — despite
  the historical name, this manifest **builds the production image from this
  checkout**; no upstream `ghcr.io/hkuds/deeptutor` pull happens for the app.
  The default `compose.yaml` additionally carries Redis, PocketBase and the
  sandbox-runner sidecars.
- **Do not re-enable** upstream synchronization, in-app self-update, or release
  publishing; `DEEPTUTOR_ALLOW_UPSTREAM_UPDATES` must be unset in production.
- Optional model/provider services are **not** configured or approved by
  default: the Phase 4.3 external-provider approval list remains empty.
- Startup ordering: sidecars get healthchecks; the app starts after they are
  healthy (`depends_on: condition: service_healthy`). There is no PostgreSQL
  service in compose until the account store is integrated.
- Persistent volumes: everything durable lives under `./data` — one tree to
  mount and back up. The runner gets a deliberately narrower slice (never
  `data/system`) and a read-only view of the workspace except `outputs/`.
- Writable paths run as the unprivileged `deeptutor` user (`PUID`/`PGID`
  remap supported by the entrypoint); the runner root filesystem is read-only
  with tmpfs scratch, `pids_limit: 256`, `mem_limit: 1g`.
- Dependency-versus-lockfile honesty: installs use `pyproject.toml` +
  requirements files; pinning/reproducibility across machines has not been
  verified (no lockfile). This is recorded as an unresolved deployment blocker;
  no lock file was created in this phase.

## 4. Production configuration and secrets

- Single production switch: process env `ENVIRONMENT=production` (or `prod`).
  The validator (`deeptutor/services/security/production.py`) runs **first in
  the FastAPI lifespan** and refuses to start with a diagnosis naming settings,
  never values: auth enabled + token secret, HTTPS-only cookie, explicit
  https origins, explicit `BACKEND_HOST`, SSL verification on, no upstream
  updates, provider approval list valid, PocketBase host approved if used.
- No new production-mode flag was added; development defaults never become
  production settings.
- Secrets come from `data/user/settings/*.json` (operator-managed) or process
  environment; committed example files contain placeholders only. Secrets are
  **never** printed in logs, errors, health responses, or documentation.
- Required PostgreSQL configuration is explicit:
  `DEEPTUTOR_POSTGRES_URL` / `DATABASE_URL` (+ `DEEPTUTOR_POSTGRES_REQUIRED=1`
  for documented production mode, or `data/user/settings/postgres.json`).
  There is **no silent fallback** to JSON/SQLite; a required, unavailable
  database turns readiness red instead of silently degrading identity checks.
- Status endpoints expose state **codes only** (`unavailable`,
  `configuration_invalid`, `probe_timeout`, `schema_missing`), never URLs,
  tokens, or full environment dumps.

## 5. Startup, readiness, health, and shutdown semantics

Liveness (`/health/live`): process responds. No dependency probing.

Readiness (`/health/ready`), in order:

1. `503 not_ready` until the lifespan has completed initialization
   (`app.state.ready`).
2. `503 coordination_unavailable` if the application container/turn
   coordination is not healthy.
3. When PostgreSQL is **configured**:
   - a bounded (≤10 s) worker-thread probe `SELECT 1` + schema-version check;
   - **required** + unavailable OR missing migrations → `503
     database_unavailable` / `database_schema_missing` /
     `database_configuration_invalid` / `database_probe_timeout`;
   - **optional** + degraded → `200 ready` with
     `dependencies: {database: <code>}` (a disabled/unconfigured optional
     service never makes the app unhealthy);
   - unconfigured → unchanged `200 {"status": "ready"}`.
4. Responses contain no URLs, credentials, paths, or user data.

Startup sequencing and migrations:

- Application initialization ≠ migration execution. The PostgreSQL
  `0001_accounts` migration is **not** run by importing modules, starting the
  API, or any unrelated command; only an explicit operator invocation applies
  migrations. Documented operator form (build the engine from your own URL and
  call `apply_migrations`):

  ```bash
  python -c "import os; from sqlalchemy import create_engine; \
    from deeptutor.services.persistence.postgres import apply_migrations; \
    engine = create_engine(os.environ['DEEPTUTOR_POSTGRES_URL']); \
    print(apply_migrations(engine))"
  ```

  Repeated runs are idempotent and guarded by an advisory lock
  (`pg_advisory_xact_lock(4606046)`) with transactional DDL.
- The Mn4 SQLite `owner_id` migration remains startup-idempotent with recorded
  versions `1,2` in `mn4_schema_migrations`; repeated starts never duplicate or
  rewrite data.
- A required deployment must not report readiness while migrations are
  incomplete — enforced by the `schema_missing` code above.

Shutdown: background supervisor, cron/partners/sync services, MCP, LLM pools,
EventBus stop first; then the PostgreSQL engine pool is disposed — connections
close deterministically instead of waiting for interpreter GC.

## 6. Backup, restore, and recovery

Tool: `scripts/backup_restore.py` (module
`deeptutor/services/ops/backup.py`), exit codes `0` success / `2`
configuration-safety error / `3` integrity failure.

### What is backed up

Everything under one data root (`--source ./data`), i.e. all durable product
data from §2 except deliberately excluded disposable paths (defaults recorded
in every manifest):

```
parse_cache/            memory/trace/           user/.runtime/  user/logs/
__pycache__/  *.pyc  *.tmp  *.temp  *.pid  *.lock
```

`--exclude` accepts additional patterns (`dir/` subtree or fnmatch).

### Consistency boundary (documented limits)

- **SQLite databases** (chat history, workspace/learning/cron/web-source/
  reading stores, Mn4 devices) are snapshotted through the SQLite online
  backup API from a read-only connection: one consistent committed state per
  database at copy time, including un-checkpointed WAL content (test-proven).
  `-wal`/`-shm` sidecars are deliberately excluded — they belong to the live
  database, not the snapshot.
- **Plain files** are byte-copied individually; the `data` tree is NOT frozen
  as a whole (no atomic cross-store snapshot exists without quiescing the
  application). For a strictly consistent point-in-time backup, quiesce writes
  first (stop the API/container, or accept best-effort per-file consistency for
  a live backup).
- **PocketBase** (file sidecar in-tree): stop the PocketBase container before
  `backup` when it is deployed and running, or accept the same best-effort
  caveat it would have for any file copy.
- **PostgreSQL** is not authoritative for any domain yet, so it is not part of
  this tool. Once adopted, use `pg_dump` for a consistent server snapshot; the
  tool's JSON exports (`export_accounts`) remain a fixture/parity mechanism,
  not a substitute backup.
- Cross-store restore is **not** atomic by definition; see §7.

### Commands

```bash
# Backup (non-destructive; refuses overlap with source / overwriting)
python scripts/backup_restore.py backup --source ./data --dest /backups/deeptutor-2026-10-24

# Verify an existing backup (hash + count + unmanifested-file check)
python scripts/backup_restore.py verify --backup /backups/deeptutor-2026-10-24

# Restore into a FRESH, empty directory (dry-run first)
python scripts/backup_restore.py restore --backup /backups/deeptutor-2026-10-24 \
  --dest /restore/scratch --dry-run
python scripts/backup_restore.py restore --backup /backups/deeptutor-2026-10-24 \
  --dest /restore/scratch
```

### Hard guarantees

1. Source is opened read-only; the source tree is **never modified or
   reordered** (test-verified byte equality after backup).
2. Refuses: destination == source, destination inside source, source inside
   destination, destination non-empty (backup and restore alike).
3. Backup writes into a staging directory and atomically renames — a torn
   backup can never be mistaken for a finished one (`.building-*` left in place
   is clearly not a completed backup).
4. Manifest (`manifest.json`, format `deeptutor-backup` v1) lists every file
   with relative path, size, SHA-256 and kind (`file`/`sqlite`).
5. A backup only reports success after **every written file re-hashes equal**
   to its manifest entry.
6. Restore verifies the backup fully **before** copying anything; a tampered,
   truncated, or incomplete backup fails with a count+first-listed-entry error
   and copies nothing (test-verified for hash tamper, missing entry file,
   torn manifest).
7. After copying, every installed file is re-hashed against the manifest;
   mismatch aborts the restore result loudly.
8. Staging and destination are never overwritten; no source mutation, ever.

### Restore verification and recovery procedure

After restore into scratch (never in place, never over the live tree):

1. Count and hash parity are already enforced by the tool; walk `manifest.json`
   `counts` against the operator's expectation.
2. Confirm expected top-level shape (settings/auth/grants present; user workspaces present).
3. Start the application pointed at the restored tree (isolated home for
   testing, e.g. `DEEPTUTOR_HOME=/restore/scratch`); check `/health/ready` and
   `/health/live` and the logs.
4. If the restored tree is older than an applied schema version, run the store
   migrations explicitly (Mn4 startup migration is idempotent; PostgreSQL
   `apply_migrations(engine)` is explicit-only) **after** taking a fresh
   backup of the restored state.
5. Spot-check (fixtures/temporary accounts only): token-version-driven
   revocation, disabled state, and Mn4 device `owner_id` survive restart.
   Restored accounts keep their identifiers, so old tokens are still revoked
   exactly as the source tripped them — no accidental revalidation.
6. Only after verification swap the live tree over (operator decision
   documented; never in-place overwrite without a fresh backup first).

## 7. Cross-store consistency policy (no atomicity claims)

- The restore of a SQLite snapshot plus newer/older file metadata plus an
  external PocketBase/Redis state is **not one transaction**. Recovery policy:
  restore all stores from the same backup instance, then (a) rerun idempotent
  migrations, (b) treat per-owner isolation and revocation contracts as the
  acceptance criteria (they are structural in the data, not runtime state),
  (c) accept that in-flight, post-backup writes are lost by definition — that
  is the best-provable boundary without quiescing.
- Where a strictly consistent point-in-time copy is mandatory: quiesce the
  application (stop the container) before `backup`. The tool's per-store
  consistency then becomes an instance-consistent whole-tree backup.
- Never mark product restore "successful" from a single store; use §6's
  verification steps.

## 8. Resource limits and operational safeguards (current state)

Measured from existing code/tests (not introduced by this phase, documented here as the operational contract):

- Upload/input caps enforced by explicit checks and errors (never silently
  empty results): documents 200 MB uniform cap (`utils/document_validator`),
  reading materials cap, audio 25 MB, visualizer package 25 MB, avatar 1 MB,
  import file 2 MB, image tooling 10 MB, web fetch response 4 MB.
- Per-command runner resource enforcement in `Dockerfile.runner`-built sidecar:
  `pids_limit`, `mem_limit: 1g`, read-only rootfs, tmpfs scratch, `no-new-privileges`,
  all caps dropped; plus in-server RLIMIT wall — production never falls back to
  host execution when a runner is missing (fail-closed).
- Temp files are cleaned on success, failure, cancel, and timeout throughout
  the parsing stack; `parse_cache` is regenerable, so excluded from backup.
- DB connection pools are the engine default + `pool_pre_ping`; the readiness
  probe engine is disposed at shutdown.
- Log growth is bounded in containers by the deployment environment's rotation
  (daemon-driven). DeepTutor itself currently has **no** built-in rotation — an
  owner decision (platform/volume approach) is recorded in §11.
- No arbitrary stricter limits were invented; unchanged file-format/PDF and
  page-scoped extraction architecture.

## 9. Monitoring and diagnostics

- Structured-enough logging through the project logger; startup, shutdown,
  legacy migrations, LLM/EventBus/partners/cron events, and
  production-security violations are logged; backup/restore CLI prints counts
  and paths but never contents or secrets.
- No external telemetry, metrics, or tracing currently exists. Extension
  point: the lifespan's startup/shutdown hooks are the natural place for a
  metrics facade; do not bolt on a third-party SaaS without an owner decision.
- Redaction rules for any future operational tooling: same as this document —
  code-only messages, never values, never user content.

## 10. Test evidence (Phase 4.7 runs)

Isolated venv `C:\Users\Adak\dt441-testenv`, `PYTHONDONTWRITEBYTECODE=1`,
`-p no:cacheprovider -q`; disposable fixtures in temp; disposable
`deeptutor_test` PostgreSQL database (dropped afterwards).

| Suite | Result |
| --- | --- |
| `tests/services/ops/test_backup_restore.py` | 12 passed (round-trip, WAL-committed rows survive, non-SQLite file with `.db` suffix is refused explicitly, tamper/missing/torn-manifest/extra-file rejected, overwrite/overlap refusals, non-empty-dest refusal, dry-run) |
| `tests/api/test_health_ready_dependencies.py` | 5 passed (required+unavailable 503 database_unavailable; required+schema_missing 503; optional degradation reported 200; required+healthy plain ready; no URL/credential in responses) |
| `tests/api/test_canonical_route_surface.py` | 2 passed (health semantics regression intact) |
| `tests/services/persistence/test_postgres_foundation.py` (integration, disposable DB) | 9 passed (migrations idempotent, probe readiness states, CRUD + `token_version` bumps across connections, unique constraint, dry-run conflict parity, credential-redaction of URLs) |
| `tests/multi_user/test_account_revalidation.py` + `test_marginnote_device_binding.py` (Phase 4.5 regression after shim cleanup) | 40 passed |
| Phase 4.3 security/egress/exec-isolation regression: `tests/test_production_build_egress.py`, `tests/services/security/`, `tests/services/sandbox/test_production_exec_isolation.py` | 128 passed in 46 s |
| Phase 4.4/4.4.1 focused authorization regression: `test_device_credentials`, `api/test_security_guard`, `multi_user/test_ws_account_authorization`, `multi_user/test_resource_authorization_isolation` | 80 passed, 23 skipped (skip set is the pre-existing optional-SDK/fixture skip pattern of this environment; not introduced here) |
| CLI smoke on fixture tree (backup/verify/dry-run/restore + tamper) | exit codes 0/0/0/0; manifest honored; cache excluded |
| Final union of changed operational paths (backup, health, canonical routes, PostgreSQL integration, Phase 4.5 revocation/device suites) | 68 passed in 34 s |

## 11. Blockers and open decisions (not implementation gaps)

1. **PostgreSQL identity integration** — the account store is not yet the
   authoritative identity path; until then `/health/ready` treats it as the
   explicitly-configured optional/required dependency it actually is, and
   `pg_dump` remains untested against real deployments.
2. **Reverse proxy/TLS** — the app's production-secure cookie/origin contract
   assumes HTTPS termination by the deployment; TLS is the proxy's
   responsibility, not DeepTutor's to claim.
3. **Lockfile reproducibility** — no `requirements.txt`-level lock/SBOM yet;
   owner decision before claiming reproducible builds.
4. **Log growth policy** — no built-in rotation; needs a platform decision.
5. **RPO/RTO** — no established targets; the runbook intentionally promises
   only verified restore-into-scratch plus cross-store consistency limits.
6. **No production data was touched** — all work used fixtures and a
   disposable PostgreSQL database; no real store was migrated, rewritten,
   deleted, or inspected beyond code-level structure.
7. **PyMuPDF commercial license** — the purchase remains the *intention*;
   nothing was bought and legal clearance remains outstanding. ⏳
8. **External provider approval list stays empty** — no provider was approved
   to enable monitoring; monitoring stays local-only until an owner decision.

### Environment remediation performed by this phase (disclosed)

9. A disposable fixture PostgreSQL cluster at port 5433 (Phase 4.6 leftover in
   Temp) was stopped and deleted; a leftover log file handle remains in Temp
   (`pgdata/logfile`, harmless, freed by system cleanup). The disposable
   `deeptutor_test` database on the local PostgreSQL 18 service was dropped.
10. **Requires one owner action, elevated:** during Phase 4.6 debugging, the
    local PostgreSQL 18 service's `pg_hba.conf` was temporarily switched to
    `trust` and was *not* actually reverted then. This phase restored the file
    contents to the original `scram-sha-256` configuration (the restore took
    place this run, and a backup `pg_hba.conf.bak` exists), but the running
    service must be reloaded/restarted once to load it:
    ```powershell
    Restart-Service postgresql-x64-18   # from an elevated PowerShell
    ```
    Until that elevated reload, the running instance still behaves with the
    in-memory `trust` rules it loaded earlier.
