# Lernfaro — Installation Guide

**Product:** Lernfaro
**Phase:** 4.54
**Date:** 2026-11-11

> **Brand transition note.** Previously branded SmartTutor; the internal
> `deeptutor` package, CLI command, environment variables and storage paths are
> unchanged.

This guide covers a source installation on a machine you control. For
container-based deployment see `LERNFARO_SELF_HOSTED_DEPLOYMENT_GUIDE.md`.

---

## 1. Requirements

| Requirement | Notes |
|-------------|-------|
| Python | Version required by the checkout's `pyproject.toml` |
| Node.js | 22 LTS for the web frontend |
| Disk | Space for `data/` (sources, knowledge bases, learning records) plus models you run yourself |
| Network | Outbound access only for AI providers you configure and for version checks (optional) |

A source Web installation needs both the Python backend and the Node frontend.
CLI-only use needs the Python dependencies only.

## 2. Install the Python dependencies

From the repository root:

```bash
python -m pip install -r requirements/full.txt
python -m pip install -e . --no-deps
```

Verify the CLI is available:

```bash
deeptutor --help
deeptutor module list
```

`deeptutor` is the internal CLI command name and is intentionally unchanged by
the rebrand.

## 3. Install the frontend dependencies

```bash
cd web
npm ci --legacy-peer-deps
```

## 4. Choose the runtime home

Lernfaro stores everything under one tree:

```
<runtime-home>/data
```

The runtime home defaults to the package root and can be set explicitly with
`DEEPTUTOR_HOME`. For a production installation, point it at a dedicated
persistent directory, for example:

```bash
export DEEPTUTOR_HOME=/srv/lernfaro        # Linux/macOS
setx DEEPTUTOR_HOME "D:\Lernfaro"          # Windows (new shell required)
```

`DEEPTUTOR_HOME` is a technical identifier and is not renamed by the rebrand.

## 5. Start the application

```bash
deeptutor start
```

This starts the backend and the web frontend together and prints the URLs.
Backend-only:

```bash
deeptutor serve --port 8001
```

## 6. Verify the installation

- Open the URL printed by the launcher.
- The browser title and header show **Lernfaro**.
- A fresh installation shows the first-run setup flow; continue with
  `LERNFARO_FIRST_RUN_SETUP_GUIDE.md`.
- Backend health: `http://<host>:8001/health/ready`.

## 7. Configuration files

Runtime settings are JSON files under `data/user/settings/` (for example the
model catalog, auth settings and interface settings). Project-root `.env` files
are intentionally ignored by the runtime; use the settings files or the
documented process-environment overrides.

## 8. Upgrades

- Installing a new release does not move `data/`.
- Take a backup before upgrading (`LERNFARO_BACKUP_RESTORE_GUIDE.md`).
- Stop the running instance before changing modules or dependencies.

## 9. What the rebrand did not change

- Python package and module paths (`deeptutor/`).
- CLI command name (`deeptutor`).
- Environment variable prefix (`DEEPTUTOR_*`).
- Runtime storage layout (`data/system`, `data/user`, `data/users`, ...).
- Authentication cookies and session identifiers.
- Database files and any existing migration identifiers.

## Troubleshooting

| Symptom | Check |
|---------|-------|
| Frontend cannot reach the backend | Backend port, and the proxy settings in `web/proxy.ts` |
| Login loop | `data/user/settings/auth.json` and the account store under `data/system/auth` |
| Wrong product name in a browser tab | `web/lib/productIdentity.ts` and a fresh `npm run build` |
| Providers unavailable | `LERNFARO_PROVIDER_MODEL_CONFIGURATION_GUIDE.md` |
