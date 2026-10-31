# Upstream reference (inert)

This private product is derived from HKUDS/DeepTutor v1.6.15. The files below are
**preserved byte-for-byte copies of upstream automation that is disabled here**.
GitHub only reads `.github/workflows/*.yml` and `.github/pull.yml`, so none of them
runs from this location. Do not move them back without a reviewed product design.

| File | Why it is disabled |
| --- | --- |
| `disabled-config/pull.yml.disabled` | Pull App config that hard-resets `main`/`dev` to `HKUDS:main`/`HKUDS:dev` and would discard product commits. |
| `disabled-workflows/docker-release.yml.disabled` | Pushes to `ghcr.io/hkuds/deeptutor` on a GitHub release. |
| `disabled-workflows/pypi-release.yml.disabled` | Publishes the public PyPI project `deeptutor` on a GitHub release. |

Removing the repository config does **not** uninstall the Pull GitHub App. The
product owner must verify the app installation and repository permissions in
GitHub separately.

## Runtime updates

The in-app self-update is disabled unconditionally:
`product_self_update_allowed()` in `deeptutor/services/app_update.py` returns `False`,
and the API, the launcher handoff and the update worker all refuse on it. No setting
or environment variable re-enables it.

The process environment variable `DEEPTUTOR_ALLOW_UPSTREAM_UPDATES=1` re-enables only
the read-only **upstream** version check (a request to the HKUDS release feed). It is
not a persisted setting, so an old `system.json` cannot enable it; do not set it in
production. A future reviewed product release mechanism should change the release
feed URLs in `deeptutor/services/app_update.py` and the pip target in
`deeptutor/runtime/update_worker.py` before any update path is reopened.

`scripts/update.py` is a manual, fast-forward-only (`git pull --ff-only`) helper. It
refuses a remote named `upstream` or any remote URL naming `HKUDS/DeepTutor` unless
`--allow-upstream` is passed, and then always asks for interactive confirmation.

## Pull GitHub App

`.github/pull.yml` is configuration for the third-party "Pull" GitHub App, not a
GitHub Actions workflow; the App runs on GitHub's side. The deletion here protects
nothing until it reaches the product repository's default branch, and whether the
App acts on a fork that has no `pull.yml` was not verified. Uninstalling the App is
the only control that does not depend on either.

The release tag-validation contract of the disabled workflows stays under test in
`tests/test_release_workflow_guards.py`; containment is asserted in
`tests/test_fork_release_containment.py`.
