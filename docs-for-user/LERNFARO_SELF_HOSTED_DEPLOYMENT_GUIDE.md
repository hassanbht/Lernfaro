# Lernfaro — Self-Hosted Deployment Guide

**Product:** Lernfaro
**Deployment profile:** `production_self_hosted`
**Phase:** 4.54
**Date:** 2026-11-11

> **Brand transition note.** Previously branded SmartTutor. Storage paths,
> environment variables and the CLI name are unchanged.

In this mode the customer organization runs Lernfaro on its own infrastructure.
The organization is responsible for the host, the `data/` volume, backups,
network access and its AI provider accounts and costs.

---

## 1. Deployment profile behavior

Selected once during first-run provisioning and persisted in the license
deployment configuration.

| Property | Value |
|----------|-------|
| Profile id | `production_self_hosted` |
| Display label | Customer self-hosted |
| Default license enforcement | `enforced` |
| Commercial | Yes |

`enforced` means licensed generation requires a valid, installed license that
grants the requested feature, plus an administrator-enabled provider. An
organization administrator cannot downgrade a production installation to
permissive enforcement or change its profile.

## 2. Prerequisites

- A host you control (Linux server or Windows host), with Python and Node 22
  LTS as described in `LERNFARO_INSTALLATION_GUIDE.md`.
- A persistent directory for `DEEPTUTOR_HOME` (all customer data and license
  state live there).
- Outbound HTTPS to the AI provider endpoints the organization configures.
- Node.js 22 LTS on the host that builds the web frontend.

## 3. Deploy

1. Install the release (source checkout or container image) on the host.
2. Set `DEEPTUTOR_HOME` to the persistent directory.
3. Start the backend and frontend with `deeptutor start`.
4. Complete `LERNFARO_FIRST_RUN_SETUP_GUIDE.md`:
   - create the first administrator (bootstrap token),
   - select `production_self_hosted`,
   - activate the signed license,
   - configure the organization's provider.
5. Publish the frontend URL to learners.

Container option (if the release ships a compose file):

```bash
python scripts/docker_compose.py up -d
python scripts/docker_compose.py stop
```

The `data/` tree must be mounted as a persistent volume; it holds accounts,
license state and all learning records.

## 4. Network and exposure

- Terminate TLS in front of the web frontend.
- Keep the backend API on a private interface unless the frontend proxy is on
  the same host.
- Lernfaro serves the product identity it was built with; the deployment does
  not expose tenant-level branding controls.

## 5. Operational responsibilities

| Area | Owner |
|------|-------|
| Host, OS patching, TLS | Customer |
| `data/` volume and backups | Customer (procedure: `LERNFARO_BACKUP_RESTORE_GUIDE.md`) |
| AI provider accounts, API keys, spend | Customer |
| License renewal | Customer with the license issuer |
| Release upgrades | Customer (stop, back up, upgrade, verify) |

## 6. Verify the deployment

- Browser title/header show **Lernfaro**.
- Settings > Setup shows all provisioning steps complete.
- Settings > License shows status `valid`, the expected seat count and
  feature entitlements.
- A practice generation through the configured provider succeeds (this spends
  the organization's provider credits).
- Backup and restore rehearsal passes against an isolated target.

## 7. Not covered by this guide

- Ubuntu 24.04 validation is **NOT VERIFIED** for this phase (no target
  deployment was executed).
- Hosted CI is **NOT VERIFIED** unless the pipeline actually ran.
- Shared multi-tenant SaaS is out of scope.
