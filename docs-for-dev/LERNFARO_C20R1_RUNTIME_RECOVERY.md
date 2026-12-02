# C20-R1 — local runtime recovery and Sub2API discovery

**Status: in progress — local recovery authorized; provider credential awaiting
owner configuration.** No real model inference is authorized or has been sent.

## Deployment identity and diagnosis

The C20-inspected service is the long-lived Docker Compose deployment at
`D:\AI\integration\lernfaro`, project `lernfaro-r5`, not the C19-R7 isolated
acceptance runtime and not the authoritative Product checkout. Container
`deeptutor` uses local image `lernfaro-r5-deeptutor`, image ID
`sha256:9dde2c5b20a922334bfc16300cc42bfa40d069768011458bf94a8912321164cf`,
created 2026-11-28. Its source checkout is commit
`cfd7fae51474982a904863ec0f738f4b49fd6be7` on
`product/lernfaro-consolidated-j3c`, older than the authoritative C19-R7
Product HEAD `94fc5b9a048051232fecd08f0eeb7f1187105e42`. This is a deployment
version mismatch, not evidence of a new failure in the C19-R7 source.

The deployment runs FastAPI and Next.js in one container; Redis and PocketBase
sidecars are healthy. Its data bind mount is
`D:\AI\integration\lernfaro\data` → `/app/data`, and workspace bind is
`D:\AI\integration\lernfaro\data\user\workspace` → `/workspace`. Backend and
frontend ports are loopback-only `127.0.0.1:8001` and `127.0.0.1:3782`.

Root cause: startup preflight, before backend bind, refused an unintended
`ENVIRONMENT=production` configuration with `auth_disabled`,
`cookie_not_secure`, `cors_origins_missing`, and `bind_host_implicit`. The
healthcheck correctly reported curl exit 7 because no backend listener existed;
it is not itself defective. Frontend still returned HTTP 200 but could not proxy
to the unavailable backend. There was no evidence of database, storage,
dependency or port failure.

## Data preservation

Before the authorized correction, non-destructive backup, verification and
restore dry-run passed against the actual data tree:

* Backup: `C:\Users\Adak\AppData\Local\Temp\opencode\c20r1-lernfaro-data-backup-20261202-230642`
* 71 regular files and consistent snapshots of 16 SQLite databases; 87 entries
  verified.
* Source inventory included existing users, course/mastery, library, chat and
  usage databases, license and installation records, and the empty model
  catalog. Live PocketBase databases were included by online SQLite snapshot.
* Data tree size was 32,812,173 bytes with 115,856,691,200 bytes free on D:.

No source data, accounts, licenses, Gateway data, OAuth records or balances were
deleted, recreated or copied from another installation.

## Local-only correction

The owner confirmed this is a Windows local-development/testing deployment with
no HTTPS domain. The supported local profile, rather than a production-security
bypass, is therefore:

* Docker Compose `ENVIRONMENT=${ENVIRONMENT:-development}` for the Product
  service. A production deployment must explicitly set `production` and meet all
  production preflight requirements.
* Existing `auth.json`: `enabled: true`, `cookie_secure: false` for loopback HTTP
  only.
* Existing `system.json`: CORS restricted to `http://127.0.0.1:3782`.
* Existing Compose loopback-only published ports are retained. Development's
  default explicit backend bind is `0.0.0.0` inside the container; Docker
  publishes it only to loopback.

This does not relax production security: production mode remains fail-closed,
requires an exact HTTPS origin and secure cookies, and must not be used until a
real HTTPS reverse-proxy origin is supplied. The correction requires recreating
only the `deeptutor` container; Redis, PocketBase, Gateway and bind-mounted data
are preserved. Post-restart results and provider configuration are recorded
after the restart completes.

## Provider, discovery and security status

Before recovery, the observed model catalog had zero connections/profiles and
the Course Factory approval environment was unset. The healthy Gateway remains
the Wei-Shaw upstream image at host port 8080; from the Product container
`host.docker.internal:8080` is reachable. The intended Docker backend endpoint
is `http://host.docker.internal:8080/v1`; it is not `127.0.0.1` inside the
container. The Gateway remains published on `0.0.0.0:8080`; PostgreSQL and
Redis have no published host ports. Host firewall profiles are enabled, but no
LAN reachability conclusion can be made from profile defaults alone.

No Product API-user key is saved. **AWAITING_OWNER_CREDENTIAL_CONFIGURATION:**
after admin sign-in, use Settings → Connections → Add provider → Sub2API
Standalone, name it `Sub2API Local`, use the Docker endpoint above, enter the
existing API-user key in the masked form, Test provider, then Save and Apply.
The key must not be supplied in chat, logs or screenshots. The next operation is
one Product-mediated authenticated read-only discovery (`GET /v1/models`), with
no generation request. No automatic model approval or default-provider change
is permitted.

Course Factory live dispatch remains unbounded for the reasons in the C20 plan:
its normal path has an 8,000-token cap, 120-second timeout and application/
compatibility retry paths, while Gateway internal retry/failover is not proven
controllable. `LIVE_DISPATCH_NOT_BOUNDED` remains the correct classification.

## C20-R2 follow-up

The first `docker compose up -d --no-deps --force-recreate deeptutor` did not
reach recreation: it entered a long Docker build from the old deployment
checkout. At C20-R2 inspection the original container ID, image ID, creation
time and `ENVIRONMENT=production` were still active, so the recovered local
profile was not yet effective. No duplicate recreation was launched. The build
must finish or fail before its result can be inspected; it is not evidence that
the old service has recovered.

The backup still exists and passed a second verification (87 entries). Selected
license, installation, catalog, chat, usage, course and mastery hashes matched
the pre-recovery snapshot. The long-lived source contains only the older generic
`ai_gateway` `sub2api` label; it does not contain native
`sub2api_standalone`, the twelve-candidate catalog, or the C19-R2 single-key
429 retry correction (`max(2, len(key_pool))` remains). It is therefore not a
safe target for API-user credential entry or live Sub2API qualification.
