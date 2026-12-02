<div align="center">

# Lernfaro

**A self-hosted, Persian-first learning platform for turning course material into reviewable, adaptive teaching.**

Built on [DeepTutor](https://github.com/HKUDS/DeepTutor) · Private product repository · Python 3.11+ / Node.js 22 LTS

</div>

---

Lernfaro is a product layer built on top of the DeepTutor agent runtime. It keeps
DeepTutor's turn engine, capabilities and tools, and adds the parts a real
teaching institution needs: organizations and roles, an installation-bound
licence, a course factory that turns a PDF into an approved course, adaptive
practice, a grounded tutor, AI usage accounting, and a Persian-first interface.

This repository is the **authoritative Product**, not a mirror of upstream.
`upstream` is fetch-only; nothing is ever pushed to it. See
[Upstream relationship](#upstream-relationship).

## What the Product adds

| Area | What exists |
| --- | --- |
| Installation & admin | Setup wizard, first-administrator provisioning, organization settings, roles (admin / learner), per-user isolation, bootstrap-token access before the first admin exists |
| Licence | Ed25519-signed, installation-bound licence (JWS-like artifact), install-id identity, activation/renewal API, deployment profiles, seat ceiling, feature entitlements, grace period, admin UI, fail-closed verification |
| AI integration | Native OpenAI-compatible providers, installation AI gateway (`direct` / `tokenrouter`; legacy `sub2api` gateway label), Sub2API-Standalone as a dedicated provider entry (`sub2api_standalone`) over the same OpenAI-compatible transport: see `docs-for-dev/LERNFARO_C19_SUB2API_ARCHITECTURE.md`, model catalogue, model approval per purpose, masked installation secrets, structured-output validation |
| Course Factory | Source ingestion (PDF/whole book), outline generation, lesson drafts and approval, revisioned courses, practice authoring, publication |
| Learning | Adaptive Learning (mastery paths, events, recommendations), Guided Practice, grounded tutor (`/api/tutor/context`), Visual Tutor (provider-independent local rendering), knowledge bases |
| Accounting | AI usage ledger with reserved / confirmed / estimated / released capacity, reconciliation, admin and learner dashboards, CSV export, no hard-quota enforcement |
| Operations | Backup/restore of the product home, installation upgrade/restore validation, localized UI (en, de, de-AT, fa-IR, zh), offline/local gateway support through a loopback OpenAI-compatible endpoint |

The statuses (implemented and tested, partial, planned) for every row above are
recorded in `docs-for-dev/LERNFARO_C18_PRODUCT_FEATURE_INVENTORY.md`.

## Quick start (from source)

```bash
# 1. Python environment
python -m venv .venv
.venv\Scripts\activate            # Windows
python -m pip install -r requirements/full.txt
python -m pip install -e . --no-deps

# 2. Frontend
cd web && npm ci --legacy-peer-deps && cd ..

# 3. First run (creates the data home and starts backend + frontend)
deeptutor start
```

The application writes everything it owns under `DEEPTUTOR_HOME` (default
`./data`): the SQLite stores, settings, uploads, the installation identity and
the licence. Keep it out of Git — it is ignored by design.

For a container deployment use `podman compose` / `docker compose` with the
provided compose file; the host-side ports live in `.env` (copy `.env.example`),
the in-container ports in `data/user/settings/system.json`.

## Configuration

- **Runtime settings** live in `data/user/settings/*.json`; a project-root
  `.env` is deliberately *not* read by the runtime.
- **AI credentials** are installation secrets managed through
  `/settings/ai` (admin only) and are never returned by an API — they come back
  masked as `********`.
- **Gateway**: an installation may route model calls through a local or remote
  OpenAI-compatible gateway; the   accepted types are `direct`, `tokenrouter`
  (get-tok), and the dedicated `sub2api_standalone` provider entry (see
  `docs-for-dev/LERNFARO_C19_SUB2API_ARCHITECTURE.md`). URLs must be HTTPS unless
  loopback, and literal private/link-local IPs are refused.
- **Licence**: `POST /api/settings/license/activate` with a signed artifact;
  `GET /api/settings/license` reports status and entitlements. Private signing
  keys never exist inside an installation — only public keys under
  `data/system/license/public_keys.json`.

## Testing

```bash
# Python: isolated home, never the developer's data
DEEPTUTOR_HOME=D:/tmp/test-home python -m pytest tests/services tests/multi_user tests/license

# Frontend
cd web
npm run typecheck && npm run lint && npm run i18n:check
npx playwright test --project=live-e2e     # needs a running backend + frontend
```

Guidelines that the suite depends on:

- Tests must set `DEEPTUTOR_HOME` to a temporary copy and
  `DEEPTUTOR_TEST_ROOT` to a directory that contains it; the isolation guard
  fails closed otherwise.
- On Windows with `LongPathsEnabled=0`, run `tests/multi_user/test_kb_move.py`
  with a short `--basetemp` (for example `--basetemp=D:/t`).
- Never point a test at `data/` of a real installation.

## Repository layout

```
deeptutor/            Python runtime: turn engine, capabilities, tools, services
deeptutor/license/    Ed25519 licence: claims, crypto, installation, provisioning
deeptutor/learning/   Course Factory, adaptive learning, tutor, practice
deeptutor/multi_user/ Accounts, isolation, per-user stores
deeptutor/services/   AI gateway, usage ledger, storage, config, auth
web/                  Next.js frontend (App Router, i18nexus-less JSON locales)
tests/                Unit, integration, multi-user and licence suites
docs-for-dev/         Engineering records: phase reports, audits, decisions
docs-for-user/        Product-facing documentation
```

## Data and backups

`scripts/backup_restore.py` produces and verifies a portable archive of the
product home. Backups are *application* backups; they are not Git artifacts and
must never be committed. Recovery of historical development data was explicitly
closed by the owner in phase C18: the current stores are authoritative and no
live recovery will be performed (see
`docs-for-dev/LERNFARO_C17R2_RECOVERY_DECISION_FA.md` for the preserved
evidence).

## Security

- Report vulnerabilities privately to the repository owner; do not open a public
  issue with reproduction data.
- Never commit credentials, `.env` files, installation secrets, licence signing
  keys, database files or user records. `.gitignore` excludes the data home,
  local evidence and scratch files.
- The repository is private. Publishing it publicly requires an explicit owner
  decision and a fresh secret scan of the full history.

## Upstream relationship

Lernfaro is derived from [HKUDS/DeepTutor](https://github.com/HKUDS/DeepTutor).
The two histories stay separate:

- `upstream` → `https://github.com/HKUDS/DeepTutor.git` (fetch only; push URL is
  disabled on purpose).
- `origin` → this repository, which holds the Product history.

Upstream sync is documented in `docs-for-user/UPSTREAM_SYNC.md` and runs through
a dedicated integration branch; upstream releases are never merged directly into
the product branch.

## Documentation

| Document | Purpose |
| --- | --- |
| `docs-for-user/UPSTREAM_SYNC.md` | Upstream sync procedure and product invariants |
| `docs-for-dev/LERNFARO_RELEASE_READINESS_MATRIX.md` | Current capability status |
| `docs-for-dev/LERNFARO_C18_PRODUCT_FEATURE_INVENTORY.md` | Verified feature inventory |
| `docs-for-dev/LERNFARO_C18_LICENSE_ACCEPTANCE.md` | Licence acceptance results |
| `docs-for-dev/LERNFARO_C18_GITHUB_SYNC.md` | Repository, history and sync record |
| `docs-for-dev/AGENT_SETUP.md` | Developer setup and verification |

## Licence of the code

The Product source follows the upstream repository's licensing terms; the
*commercial* Lernfaro licence (the signed artifact above) is a separate product
entitlement and does not change the source licence.
