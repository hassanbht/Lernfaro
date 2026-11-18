# SmartTutor Backup & Restore Procedure

This document describes the backup and restore procedure for a SmartTutor
installation (customer self-hosted or SmartTutor-managed dedicated).

SmartTutor persists everything under one tree: ``<runtime-home>/data``. Backing
up this one directory backs up the entire installation: accounts, grants,
audit, licenses, provider settings, user workspaces, knowledge bases, memory
and source documents.

## What is backed up

| Path | Contents |
|---|---|
| ``data/system`` | Deployment state: accounts, grants, audit, per-owner secrets, **license artifact**, trusted public keys, license config, provisioning state, installation ID |
| ``data/system/license`` | License state (signed artifact, public keys, config, installation ID, provisioning state) |
| ``data/user`` | Admin workspace: runtime settings (system, auth, integrations, model catalog, ...), interface settings, main/agents config |
| ``data/user/settings`` | All runtime JSON settings including provider/model configuration |
| ``data/users/<uid>`` | Per-user workspaces: knowledge bases, memory, notebooks, chat, practice items, learning progress |
| ``data/knowledge_bases`` | Shared knowledge bases |
| ``data/memory`` | Shared memory |
| ``data/partners`` | Partner (synthetic-user) workspaces |
| ``data/cli-apps`` | Installed CLI applications (sandbox runner) |
| ``data/redis`` | Redis AOF (turn coordination state, internal only) |

## What is NOT backed up (by design)

- Private signing keys used to issue licenses. These never enter a customer
  installation and must be backed up separately through the owner-controlled
  key-management process (see `scripts/issue_license.py`).
- Provider API keys are stored in `model_catalog.json` under `data/user/settings`
  and ARE backed up with the data tree. They are redacted (shown as `***`) on
  API reads but persisted in plain JSON on disk — protect the backup
  accordingly.

## Backup procedure

### 1. Stop the application (recommended)

For a consistent backup, stop the SmartTutor container/process first so no
writes are in flight::

    # Docker Compose
    python scripts/docker_compose.py stop

### 2. Copy the data tree

Back up the entire ``data`` directory::

    # Linux/macOS
    tar czf smarttutor-backup-$(date +%Y%m%d).tar.gz data/

    # Windows (PowerShell)
    Compress-Archive -Path data\* -DestinationPath smarttutor-backup.zip

### 3. Verify the backup

Confirm the archive contains the license state::

    tar tzf smarttutor-backup.tar.gz | grep data/system/license

## Restore procedure

### 1. Install SmartTutor

Deploy SmartTutor using the same Docker image or source checkout version.
Do NOT start the application yet.

### 2. Restore the data tree

Extract the backup over a fresh ``data`` directory::

    # Linux/macOS
    rm -rf data
    tar xzf smarttutor-backup-$(date +%Y%m%d).tar.gz

    # Windows (PowerShell)
    Expand-Archive -Path smarttutor-backup.zip -DestinationPath .

### 3. Verify installation identity and license binding

Start the application and open Settings > Setup. Confirm:

- The **Installation identifier** matches the one from the original
  installation (it is persisted in `data/system/license/installation.json`).
- The **License status** shows `valid` and the license is bound to the same
  installation ID.
- **Seat usage** and **feature entitlements** match the original.

If the installation ID differs (e.g. restoring to a new server), the existing
license will report `installation_mismatch`. In that case:

1. Copy the installation ID shown on the Setup page.
2. Ask your license administrator to reissue the license bound to the new
   installation ID (using `scripts/issue_license.py` with the owner-controlled
   private key).
3. Import the reissued license through Settings > License.

### 4. Start the application

::

    # Docker Compose
    python scripts/docker_compose.py up -d

### 5. Post-restore verification

- Sign in as the administrator.
- Confirm users, seats and license status are correct.
- Confirm the provider configuration is intact (Settings > Language models).
- Run a health check: http://<host>:8001/health/ready

## Database migrations

SmartTutor uses SQLite/PocketBase with file-based storage. There are no
separate migration scripts to run: the application normalizes settings files
on first load (see `deeptutor.services.config.RuntimeSettingsService`).
Schema changes are applied automatically on startup.

## Disaster recovery limitations

- This is a file-level backup procedure, not a measured disaster-recovery
  solution. Restore time has not been benchmarked at production scale.
- Offline installations cannot instantly learn about remotely revoked
  licenses. Immediate revocation requires an online activation/renewal
  mechanism (future phase).
- Do not export private signing keys into a customer backup unless explicitly
  required by the owner-controlled key-management process.
