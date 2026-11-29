# Installation, upgrade and restore validation (Phase 1J.3-C15)

Three separate installations were built under `D:\AI\release-validation\c15`, each with
synthetic data. The Product checkout's own `data/` tree was never used as a migration
target and never written to.

---

## 1. Fresh installation — PASS

Fixture: `D:\AI\release-validation\c15\fresh` (empty directory), backend started from
`D:\Project\DeepTutor-Product` on `127.0.0.1:18400` with
`DEEPTUTOR_HOME`, `AUTH_ENABLED=true`, `DEEPTUTOR_PRODUCT_AUDIENCE=adults_only`.

| Step | Result |
| --- | --- |
| Backend start, `/health` | 200 |
| `/api/auth/is_first_user` | `{"is_first_user": true}` |
| `/api/auth/status` | `enabled: true`, `authenticated: false`, adults-only policy `2026-10-adults-only` |
| Initial licence read (signed out) | refused with `Not authenticated` — no licence is minted by installing |
| First administrator | `POST /api/auth/register` → 201, `role: admin`, `is_first_user: true`, id `u_22b6b7c158334cb6a5653e0e3f91914f` |
| Login | 200, `dt_token` cookie |
| Gate before declaration | `/api/auth/profile`, `/api/auth/users`, `/api/settings/usage` all **403** `audienceAgeDeclarationRequired` |
| Gate after `POST /api/audience/acknowledge` | 200 |
| Provider/gateway configuration | `PUT /api/ai-gateway` → 200, credential returned masked (`********`) |
| Data directories | created by the backend under the isolated home |

Self-registration closes after the first account: a later `POST /api/auth/register`
against the C15 browser home returned **403**, which is the intended first-user-wins
behaviour rather than an error.

The installation procedure itself is the documented one (source checkout + `uvicorn`
backend + `next build`/`next start` frontend); nothing new was invented for the test.

---

## 2. Upgrade — PASS for the tested baseline

Fixture: `D:\AI\release-validation\c15\upgrade\home`, a copy of the C13-era data tree
written by the pre-consolidation code (`D:\AI\gateway-r8\home`). This is the oldest
supported baseline available with real content, and it is the schema this phase can
honestly claim.

| Property before start | Value |
| --- | --- |
| Migration markers | `data/user/.runtime/data-migrations/default-adoption-v1.json`, `…-backup.json` |
| Accounts | 1 (`r8admin`, `u_46acfea677594f5bab4732e5f80b2862`) |
| Usage ledger | `data/user/usage.sqlite3` — `llm_calls` 174, `ai_reservations` 3 |
| Courses | 6 `course_*.json` files (8 listed by the API, two created by earlier probes) |
| Chat history | `data/user/chat_history.db` |

| Step | Result |
| --- | --- |
| New code served over the old data | `/health` 200 |
| Login with the pre-existing account | 200, same account id |
| Accounts readable | 1 |
| Courses readable | 8 |
| Learner usage (`/api/ai/usage/me`) | 200 |
| Administrator usage (`/api/admin/ai/usage/requests`) | 200 |
| Licence state | 200, unchanged; no enforcement activated |
| Ledger after start | still 174 calls / 3 reservations — nothing rewritten |
| `users.json` md5 before restart | `1c30d39e8bdcd5a807000c9549091206` |
| `users.json` md5 after full stop and restart | `1c30d39e8bdcd5a807000c9549091206` |
| Counts after restart | 1 account, 8 courses, 6 course files, 174 calls, 3 reservations |

**Idempotence:** the second start produced byte-identical account state and identical
ledger counts, with no duplicate/rewritten rows. No downgrade or destructive reset was
performed at any point.

Not claimed: upgrade support from any schema older than this C13-era tree, or from a
schema this repository has no fixture for.

---

## 3. Backup and restore — PASS

Supported mechanism: `scripts/backup_restore.py` over the installation's `data` tree, as
described in `docs-for-user/BACKUP_RESTORE_PROCEDURE.md`. A Git bundle is **not** what was
used — this is an application-data backup.

| Step | Result |
| --- | --- |
| Backup | `backup --source upgrade/home/data --dest release-validation/c15/backup` → "Backup complete and integrity-verified", **39 files + 6 SQLite databases = 45 entries** |
| Verify | `verify --backup …` → "Backup verification passed", 45 entries |
| Restore | `restore --backup … --dest release-validation/c15/restore/data` → "Restore complete and hash-verified against the backup manifest", 45 entries |
| Restored app start | backend on the restored tree, `/health` 200 |
| Re-authentication | login 200 with the original credentials |
| Identity semantics | restored account id is still `u_46acfea677594f5bab4732e5f80b2862` — no new accounts minted |
| Accounts / courses | 1 account, 8 courses |
| Ledger | learner usage 200, administrator usage 200 |
| Settings | licence 200, gateway settings 200 (credential masked) |
| Secrets in logs | none: the tool prints counts and paths only, and the backend log was inspected for key material |

Excluded by the tool's own policy and documented here rather than glossed over:
`parse_cache/`, `memory/trace/`, `user/.runtime/`, `user/logs/`, `__pycache__`, `*.pyc`,
`*.tmp`, `*.pid`, `*.lock`. Provider API keys inside `model_catalog.json` **are** in the
backup, so the archive itself must be protected.

Restore note from the tool's own output: store migrations are not applied automatically by
`restore`; the application applies them on start, which the restored instance did.

---

## 4. What this does not prove

* No restore into a *different* machine or a fresh container.
* No large-installation timing or size measurement (the fixture is 7.9 MB).
* No upgrade path from versions before the C13-era tree.
* No backup encryption or off-site replication.
