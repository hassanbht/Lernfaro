# C20-R3C — copied-data compatibility evidence

The copied data at `D:\AI\release-validation\c20r3\data` was exercised by the
verified accepted image (`sha256:42a7775c1aaa…`). This document supersedes the
C20-R3B pre-start-only evidence, which is retained in the phase history.

## Integrity

`PRAGMA integrity_check` over every discovered database in the copy:
**19 / 19 ok**. No read errors, no corruption, after a full start/stop/restart
cycle and an authenticated write.

## Migrations: none applied, no schema change

46 inventoried files were hashed before startup and re-hashed after the full
acceptance run. **43 were unchanged; exactly 3 changed**, and none of the three
is a product schema migration.

| File | Before → after | Classification | Cause |
|---|---|---|---|
| `user/settings/model_catalog.json` | 889 → 1432 B | **Application write by this rehearsal** | The R15 synthetic provider save. Expected. |
| `pocketbase/auxiliary.db` | 4,120,576 → 4,186,112 B | **Sidecar log growth** | PocketBase request log (`_logs=7357`); 1 table, 0 added/removed, schema identical. |
| `user/chat_history.db` | 212,992 → 212,992 B | **SQLite-internal only** | SQLite created its internal `sqlite_sequence` table on first open. All 14 product tables and their schemas are unchanged; 0 rows. |

Migration markers found in the tree:

| Marker | Classification |
|---|---|
| `cron/.jobs.sqlite3.migration.lock` (1 byte, 2026-12-03 22:07) | **Harmless lock marker** written by the upgrade's first start; `jobs.sqlite3` itself is unchanged |
| `user/.runtime/data-migrations` | Pre-existing copied state |
| `user/archive/legacy-chat/.migration.lock` | Pre-existing copied state |
| `user/workspace/learning/.mastery-v2-migration.lock` | Pre-existing copied state |

`mastery_schema_migrations` still contains only its pre-existing row,
`learning_evidence_projection_v1` at epoch `1795877109.9325047`
(2026-11-28, source-data era).

**Conclusion: the accepted image is schema-compatible with this data. It applied
zero product migrations and altered no table schema.** An upgrade therefore does
not risk a data rewrite — but the reverse also holds: because no migration ran,
*downgrading the image later still requires restoring the backup*, not just
retagging.

## Domain-by-domain read acceptance

| Domain | Source truth in the copy | API result |
|---|---|---|
| Accounts | 3 bcrypt records (`bootstrap-admin`, `journey-admin`, `journey-learner`) | Existing hash authenticated as admin, unchanged |
| Installation identity | `inst_0e33842271404419aa6874464de2419c` | Returned identically |
| License | `ST-JOURNEY-002`, organization plan, 3 features, expires 2027-11-28 | Verified fresh; `seat_limit_reached` (3 seats used, max 2) |
| Courses | 4 courses, 2 chunks | 4 courses, each `published_revision=1` |
| Mastery | 2 paths, 12 events, 2 evidence rows | 2 paths at 50 %, stage `diagnostic` |
| Chat history | 15 tables, 0 rows (also 0 in the live source) | Empty, correctly |
| AI usage | `llm_calls=20`, `ai_reservations=1` | `last30`: 1 confirmed request, 133 tokens, `{completed:1}`, 8 ledgers |
| Library / cron / workspace | `library.db` empty, `cron_meta=1`, 6 workspaces | Opened without error |

## Two copied-data conditions carried into the live plan

1. **No account had accepted the 18+ declaration.** The copy declares
   `adults_only`, and all three accounts had no acceptance record, so
   authenticated settings reads were refused (`audienceAgeDeclarationRequired`)
   until `POST /api/audience/acknowledge` succeeded. The live data is identical
   here: every existing account will need to accept the declaration after the
   upgrade before settings/licence pages work.
2. **The licence seat limit is already exceeded.** 3 accounts against
   `max_users=2`. Pre-existing and identical live; not caused by the upgrade.

## Downgrade position

**`DOWNGRADE_REQUIRES_BACKUP_RESTORE`** remains the standing assumption. This
phase proved schema *compatibility* (no migration, no schema change) but did not
run an isolated downgrade rehearsal — retagging the old image and pointing it at
this tree has therefore not been demonstrated. What the rehearsal does establish
is that a backup-restore rollback is safe to rely on: the copied tree survived a
full acceptance run with integrity intact, and the original tree was never
touched (see `LERNFARO_C20R3_UPGRADE_REHEARSAL.md` §6, R20).

No restore was performed over the original tree, and no original database was
migrated. Detailed hashes and counts are private evidence under
`D:\AI\release-validation\c20r3\evidence`; no personal content is in Git.
