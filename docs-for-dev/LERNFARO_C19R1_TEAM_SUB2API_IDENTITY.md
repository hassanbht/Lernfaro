# C19-R1 — Team Sub2API-Standalone identity reconciliation

**Status:** evidence complete; canonical distribution still an owner decision.
**Date:** 2026-12-02
**Scope:** identity and deployment provenance only. No live service was
restarted, replaced or migrated; no credentials or account rows were modified.

## 1. What the owner asked for

Integration with `https://github.com/agent-teams-ai/sub2api-standalone` at
`http://localhost:8080/v1`. C19 found the running container labelled
`weishaw/sub2api:latest` (`0.2.26`) and refused to treat it as identical to the
team's source. C19-R1 resolves what is actually installed, and qualifies the
team build separately.

## 2. Team source: present locally

| Property | Value |
| --- | --- |
| Path | `D:\Project\sub2api-standalone` |
| Remote `origin` | `https://github.com/agent-teams-ai/sub2api-standalone.git` |
| Branch | `main` |
| HEAD | `8f47de2ca2b7d1ab7e596188869c8521526dd241` |
| HEAD subject | `test: mount NVIDIA as an independent native transport profile` |
| HEAD date | 2026-11-29 15:07:57 +0200 |
| Commits in history | 8777 |
| Working tree | dirty: `D deploy/.env.example` (only) |
| Tags at HEAD | none |

The checkout is the team's own history, not a branch of the upstream repository
(the initial commit `569f4882e` is dated 2025-12-18 and is the team's own root).
It carries team-only work (native provider parity, joined-retry authority,
native admission attestation, NVIDIA transport profile) that the upstream image
does not contain. The only local modification is a deleted `deploy/.env.example`,
which is a template file: no source code is modified.

**State: `TEAM_SOURCE_PRESENT`.**

## 3. What is actually running

| Property | Value |
| --- | --- |
| Container | `sub2api` (plus `sub2api-postgres`, `sub2api-redis`) |
| Image | `weishaw/sub2api:latest` |
| Image digest | `sha256:2fae951d1050f0e0d4c62c1691af9ff919439201f3fec0b5ab7f4aefee83a8fa` |
| Image revision label | `9494105c7e350937a61bd78b3f913a5a10867f58` |
| Image version label | `0.2.26` |
| Image source label | `https://github.com/Wei-Shaw/sub2api` |
| Image maintainer label | `Wei-Shaw <github.com/Wei-Shaw>` |
| Compose project | `deploy` |
| Compose file | `D:\Project\sub2api-standalone\deploy\docker-compose.local.yml` |
| Published port | `127.0.0.1:8080 -> 8080/tcp` |
| Started | 2026-12-02T08:40:54Z |
| Data | `deploy/data` (979K), `deploy/postgres_data` (73M), `deploy/redis_data` (1.6M) |

The live database holds real state: 1 admin user, 2 provider accounts, 2 API
keys, 4 groups. **This installation was not touched.**

**State: `UPSTREAM_IMAGE_RUNNING`.**

## 4. Why the compose file is the team's, but the image is not

`deploy/docker-compose.local.yml` ships inside the team repository and still
pins `image: weishaw/sub2api:latest`. The team repository is a full source
distribution with its own `Dockerfile`; running it from Docker Hub's upstream
tag is a documented convenience of the inherited deploy folder, not an identity
claim. The mismatch is therefore a *distribution* mismatch, not a
mis-configuration: the same compose contract, a different binary.

**State: `TEAM_IMAGE_NOT_BUILT` (before this phase) → `TEAM_IMAGE_BUILT_LOCALLY` (this phase).**

## 5. Isolated team build (preferred qualification path)

Built from the team checkout with the team's own root `Dockerfile` (no edits):

```
docker build -t sub2api-team-c19r1:8f47de2ca -f Dockerfile .
```

| Property | Value |
| --- | --- |
| Image tag | `sub2api-team-c19r1:8f47de2ca` |
| Image ID | `sha256:8bbf291a458348083a16c59ec1e3123d896af7bbf9b88044b93b6fce92a11532` |
| Size | 196,150,576 bytes |
| Build log | `D:\AI\release-validation\c19r1\team-build.log` |
| Frontend build | pnpm 9.15.9 → vitest → typecheck (app + providers) → vite production build |
| Backend build | Go 1.27.4-alpine, `-tags embed`, embedded frontend, `CGO_ENABLED=0` |

Labels on the locally built image still say `Wei-Shaw` because the team's
Dockerfile inherits them verbatim. **Image labels therefore cannot establish
team provenance in either direction.** The provenance of this build is the
source SHA above and the build log, not the label.

### Isolated runtime

A dedicated stack (project `c19r1`) was started from
`D:\AI\release-validation\c19r1\docker-compose.team.yml`: distinct container
names, distinct network, distinct named volumes, **port 18081**, synthetic
credentials, `AUTO_SETUP=true`.

| Check | Result |
| --- | --- |
| `GET /health` | `200 {"status":"ok"}` |
| Migrations against an empty database | 121 tables created |
| Admin bootstrap | `POST /api/v1/auth/login` → 200, role `admin`, active |
| `GET /api/v1/user/profile` | 200 (balance 0, concurrency 5) |
| `GET /v1/models` without a key | 401 `API_KEY_REQUIRED` |
| `POST /v1/chat/completions` without a key | 401 `API_KEY_REQUIRED` |
| `POST /v1/responses` without a key | 401 `API_KEY_REQUIRED` |
| `POST /v1/messages` without a key | 401 `API_KEY_REQUIRED` |
| Admin endpoints on a fresh install | 423 (locked until administrator setup) |

Operational notes discovered by running it (not by reading code):

* `TOTP_ENCRYPTION_KEY` must be **hex-encoded bytes**; free text aborts startup
  with `invalid totp encryption key`.
* `postgres:18-alpine` requires `PGDATA=/var/lib/postgresql/data` (the team's
  own compose pins it).
* Startup logs `security.url_allowlist.enabled=false` — SSRF/allowlist checks
  are disabled in this configuration; relevant only if the gateway is exposed.

The isolated stack is **not** wired to the live database and **not** the owner's
deployment. It is qualification evidence only.

## 6. Exact comparison

| Dimension | Team source (built here) | Running service |
| --- | --- | --- |
| Repository | `agent-teams-ai/sub2api-standalone` | `Wei-Shaw/sub2api` |
| Revision | `8f47de2ca2b7d1ab7e596188869c8521526dd241` | `9494105c7e350937a61bd78b3f913a5a10867f58` |
| Version | build-time `resolve-version.sh` (no release tag) | `0.2.26` |
| Distribution | local build, 2026-12-02 | published image |
| Team work included | yes (native provider parity and later) | no |
| Database | synthetic (`c19r1`, 121 tables) | live (1 user, 2 accounts, 2 keys) |
| Port | `127.0.0.1:18081` | `127.0.0.1:8080` |
| Compose contract | team `docker-compose.local.yml` semantics | team `docker-compose.local.yml` |

## 7. What was deliberately not done

* No `docker pull` of `latest` to make versions match.
* No replacement, upgrade or restart of the live container.
* No migration of the live database to the team build.
* No edit of the team source, compose file or Dockerfile.
* No change to accounts, OAuth custody, quotas or billing.

## 8. Preservation evidence

* Live `pg_dump` before any work: `D:\AI\release-validation\c19r1\sub2api-pre-c19r1.dump` (558,552 bytes, exit 0).
* Row counts before/after this phase are identical: users 1, accounts 2, api_keys 2, groups 4.
* Live container image digest and start time unchanged (`sha256:2fae951…`, started 2026-12-02T08:40:54Z).
* No volume was deleted or recreated.

## 9. Decision left to the owner

Which distribution is canonical for Lernfaro:

1. **Team build** (recommended for the stated integration): requires a
   maintenance window, `pg_dump`/restore into a new database, and a one-time
   cutover of `sub2api` to `sub2api-team-c19r1:<sha>`. Not executed here.
2. **Upstream image** as the supported distribution, with the team repository
   read as a source of protocol expectations only.

Until that decision is recorded, Lernfaro's provider entry points at the
protocol surface both distributions serve, and no claim of "running the team
build" is made.
