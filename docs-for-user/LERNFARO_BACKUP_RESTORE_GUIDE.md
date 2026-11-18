# Lernfaro — Backup & Restore Guide

**Product:** Lernfaro
**Phase:** 4.54
**Date:** 2026-11-11

> **Brand transition note.** Previously branded SmartTutor. This guide supersedes
> `docs-for-user/BACKUP_RESTORE_PROCEDURE.md` for current customers; the older
> document is kept unchanged as a historical record. Paths and file names are
> unchanged.

Lernfaro persists everything under one tree: `<runtime-home>/data`. Backing up
that directory backs up the installation.

---

## 1. What is in `data/`

| Path | Contents |
|------|----------|
| `data/system` | Deployment state: accounts, grants, audit, per-owner secrets, license state, provisioning state, installation identity |
| `data/system/license` | Signed license artifact, trusted public keys, license config, installation id |
| `data/user` | Admin workspace and runtime settings |
| `data/user/settings` | Runtime JSON settings, including `model_catalog.json` (provider keys) |
| `data/users/<uid>` | Per-user workspaces: knowledge bases, memory, notebooks, chats, practice items, progress |
| `data/knowledge_bases` | Shared knowledge bases |
| `data/memory` | Shared memory |
| `data/partners` | Partner (synthetic-user) workspaces |
| `data/cli-apps` | Installed CLI applications |
| `data/redis` | Internal turn-coordination state |

## 2. What is not in `data/`

- Private license signing keys. They never enter an installation; back them up
  through the owner's key-management process.
- Provider credentials outside `model_catalog.json`.

## 3. Backup

1. Stop the application for a consistent snapshot:

   ```bash
   python scripts/docker_compose.py stop     # container deployments
   ```

2. Archive the tree:

   ```bash
   tar czf lernfaro-backup-$(date +%Y%m%d).tar.gz data/        # Linux/macOS
   ```

   ```powershell
   Compress-Archive -Path data\* -DestinationPath lernfaro-backup.zip   # Windows
   ```

3. Verify the archive contains license state:

   ```bash
   tar tzf lernfaro-backup-*.tar.gz | grep data/system/license
   ```

4. Store the archive where provider API keys are protected (the catalog stores
   them in plain JSON).

## 4. Restore

1. Install the same Lernfaro release on the target. Do not start it yet.
2. Restore the tree over a fresh directory:

   ```bash
   rm -rf data && tar xzf lernfaro-backup-YYYYMMDD.tar.gz
   ```

3. Start the application.
4. Open Settings > Setup and verify:
   - the installation identifier matches the original
     (`data/system/license/installation.json`),
   - license status is `valid` and bound to that identifier,
   - seat usage and feature entitlements match the original.
5. Open Settings > Language models and confirm provider profiles and models.
6. Sign in as administrator and check users, courses, practice items and
   learning progress.

## 5. Restoring onto a different installation

If the installation identifier differs (fresh install, new server without the
old `data/` tree), the restored license reports `installation_mismatch`.

1. Copy the new installation identifier from Settings > License.
2. Ask your license issuer to reissue the license bound to it.
3. Import the reissued artifact.

Do not hand-edit `installation.json` to force a match.

## 6. Migrations

Storage is file-based (SQLite/PocketBase plus JSON settings). There are no
separate migration scripts: settings are normalized on load and schema updates
apply at startup. Restoring an older tree into a newer release upgrades it in
place; restore a backup first.

## 7. Rehearsal checklist

- [ ] Backup archive created while the app was stopped.
- [ ] Archive contains `data/system/license`.
- [ ] Restore into an isolated target succeeds.
- [ ] Installation identifier, license status, seats and entitlements match.
- [ ] Provider configuration intact.
- [ ] Learning records and practice items present.
- [ ] `GET /health/ready` returns healthy.

## 8. Limitations

- No off-site replication is built in.
- Backups are only as good as the storage protecting provider API keys.
- Restores across different installations require license reissue.
