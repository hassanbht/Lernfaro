# Persistence and Migration Foundations (Phase 4.5)

## Token revocation

- Each account record stores `token_version` (integer, default 0).
- JWTs include `tv` (and `token_version`) claim set to the account's version at issue time.
- `decode_token` / `revalidate_payload` compare the token's version to the account's current
  `token_version`; mismatches are denied.
- `logout` increments `token_version` for the presented account and clears the cookie.
- Password changes (`identity.set_password`, guardian credential reset) increment `token_version`.
- `identity.set_disabled` increments `token_version` when the disabled state changes; re-enabling
  does not restore old tokens.
- Deleted accounts are denied by existing id checks.

## MarginNote 4 device ownership

- `mn4_devices` has a nullable `owner_id` column.
- Pairing records the authenticated account id as `owner_id`.
- `verify_token` requires a non-empty `owner_id` bound to an eligible account (not disabled/deleted).
- Legacy rows with NULL/empty `owner_id` are not deleted but are unusable until re-paired.
- Schema migration is non-destructive and idempotent.

## Schema migration mechanism

- SQLite: `mn4_schema_migrations(version, applied_at)` table records applied versions.
- `_init_schema` creates tables and runs `_migrate_schema`, which adds `owner_id` if missing and
  records versions `1` and `2`. Re-running is safe.

## Ownership inventory (summary)

- User accounts: explicit id in `users.json`.
- MarginNote devices: now explicit `owner_id`.
- Other resources (KB, materials, tasks, progress) retain existing path/parent-derived ownership;
  no new columns added in this phase. See commercial readiness audit for remaining gaps.

## PostgreSQL readiness (Phase 4.6)

- A bounded PostgreSQL account/security foundation is implemented in
  `deeptutor/services/persistence/postgres.py` (single authoritative module; no
  compatibility re-exports).
- Configuration: `DEEPTUTOR_POSTGRES_URL` / `DATABASE_URL`, optional `DEEPTUTOR_POSTGRES_REQUIRED`,
  optional `data/user/settings/postgres.json`.
- Driver: SQLAlchemy + psycopg 3. Production mode must be explicitly configured; no silent
  fallback to JSON/SQLite.
- Migration: `dt_schema_migrations` table, advisory lock, transactional DDL, migration `0001_accounts`.
- Verified against a disposable local PostgreSQL 18 database (not production data).
- Phase 4.6 account records are normalized (`hash`, `token_version`, `disabled`) to match
  the JSON account-store record shape.

## Phase 4.7 — operational readiness

- `/health/ready` distinguishes liveness/readiness and reflections of a configured
  (required or optional) PostgreSQL dependency: stable status codes
  (`database_unavailable`, `database_schema_missing`, `database_configuration_invalid`,
  `database_probe_timeout`); never URLs or credentials. Unconfigured stays plain `ready`.
- Non-destructive, integrity-verified data-tree backup/verify/restore:
  `deeptutor/services/ops/backup.py` + `scripts/backup_restore.py`. SQLite stores are
  snapshotted via the SQLite online backup API (WAL-safe); caches/temp excluded; manifest
  carries path/size/SHA-256; restore verifies full integrity before and after copying.
- The readiness-probe engine pool is disposed at shutdown.
- Details and the recovery runbook: `PRODUCTION_OPERATIONS_AND_RECOVERY.md`.
- The PostgreSQL account store remains **not yet wired into the production identity path**;
  that integration is a separate, explicit migration plan.

## Tests

Focused suites run (store, device binding, ws authorization) pass. No production data migrated.