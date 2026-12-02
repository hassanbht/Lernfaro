# C20-R3B — copied-data compatibility evidence

The original temporary C20-R1 backup still verifies (87 entries). Its isolated
restore into `D:\AI\release-validation\c20r3\data` was hash-verified. A new
durable backup was created with the supported online SQLite snapshot tool:

`D:\AI\release-validation\c20r3\backups\pre-upgrade-20261202`

Fresh backup verification: **72 regular files, 16 SQLite snapshots, 88 entries**.
The rehearsal root ACL was restricted to the current Windows owner and SYSTEM.
Both the restored rehearsal copy and fresh durable backup independently passed
SQLite `integrity_check`: **16/16 databases each**, with zero inventory read
errors. Detailed hashes, table counts and schemas are private evidence under
`D:\AI\release-validation\c20r3\evidence`; no personal contents are in Git.

The 88-entry backup is a later snapshot than the earlier 87-entry backup; do not
claim byte identity between them. The original source remains open to its own
background writes. No accepted-image startup, migration or copied-data API
acceptance occurred yet because the image build is incomplete. Account, course,
chat, usage and mastery schema/count inventories are pre-start evidence only,
not an authenticated read acceptance. License and installation files are in the
verified backups; their post-start identity and valid-license status remain to
be verified.

**DOWNGRADE_REQUIRES_BACKUP_RESTORE** until an isolated downgrade rehearsal
proves otherwise. Image rollback alone cannot roll back data. No restore was
performed over the original tree and no original database was migrated.
