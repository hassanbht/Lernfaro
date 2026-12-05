# C20-R3C — live replacement runbook (executed as C20-R4)

**EXECUTED 2026-12-05 AS C20-R4 — see `LERNFARO_C20R4_LIVE_DEPLOYMENT_ACCEPTANCE.md`. The procedure below was followed; the owner approved it explicitly and the replacement is healthy and accepted.** The copied-data rehearsal passed all
of R1–R20 against a provenance-verified image, so this runbook is now executable.
It is still not authorised: the owner must approve downtime, backup retention and
the seat/declaration consequences below. That approval was granted, and the replacement was performed and verified. Note that the running compose project is `lernfaro-r5` (a `-p` flag recorded in the container labels); `compose.yaml` declares `name: deeptutor`, so every command must pass `-p lernfaro-r5` explicitly. The actual invocation used a second override file (`D:/AI/release-validation/c20r4/compose.c20r4.yaml`, carrying only the image pin and `ENVIRONMENT=development`) rather than editing the owner's `compose.yaml`.

## Images

| Role | Reference | Image ID |
|---|---|---|
| **Replacement (accepted)** | `lernfaro-c20r3:94fc5b9` | `sha256:42a7775c1aaaa92a5f242e4abc5f8172b7630c63403058b16b2817c3ee73ad7a` |
| **Current live** | `lernfaro-r5-deeptutor:latest` | `sha256:9dde2c5b20a922334bfc16300cc42bfa40d069768011458bf94a8912321164cf` |
| Container to replace | `deeptutor` (`726792c1dbbb…`), project `lernfaro-r5` | created 2026-11-28T19:27:04Z |
| Source of replacement | `94fc5b9a048051232fecd08f0eeb7f1187105e42` | proven byte-identical to the image |

`deeptutor-deeptutor:latest` (`sha256:89ae119c322c…`) is dead output from the
obsolete build, is referenced by nothing, and is **not** a rollback asset.

## Read this first: the live deployment is already down

The current `deeptutor` container is crash-looping and has never served a healthy
backend since today's Docker Desktop restart (14,877 logged startup failures):

```
ProductionSecurityError: Production security requirements are not met;
refusing to start (cookie_not_secure, cors_origin_invalid, bind_host_implicit)
```

Its environment still says `ENVIRONMENT=production` while the saved local profile
is `cookie_secure=false` and `cors_origins=["http://127.0.0.1:3782"]`. The
frontend answers (307), the backend does not. This is pre-existing and was
already recorded in C20-R2.

Two consequences:

* The replacement is **also the fix** for a currently broken deployment, which
  changes the risk calculus in the owner's favour — there is little working
  service to interrupt.
* The replacement must **not** inherit `ENVIRONMENT=production`. The verified
  rehearsal ran `development`; production mode will fail the same preflight.
  Step 4 is the step that matters most.

## Exact compose changes

File: `D:\AI\integration\lernfaro\compose.yaml`, service `deeptutor`.

1. **Pin the image.** Add an `image:` line beside the existing `build:` block and
   keep `build:` for provenance:

   ```yaml
   deeptutor:
     image: lernfaro-c20r3:94fc5b9      # ADD — verified accepted image
     build:
       context: .
       dockerfile: Dockerfile
       target: production
   ```

2. **Force the local-development profile.** The file already defaults to
   `ENVIRONMENT=${ENVIRONMENT:-development}`, so the production value is coming
   from the invoking shell or an env file, not the compose file. Start with it
   explicitly set and confirm it takes effect:

   ```bash
   ENVIRONMENT=development docker compose -f compose.yaml up -d --no-build --no-deps deeptutor
   ```

3. **Change nothing else.** Do not touch ports (`127.0.0.1:8001`, `:3782`), the
   `read_only`/`tmpfs` hardening, `userns_mode`, the PocketBase or Redis
   services, the Gateway, or the healthcheck.

4. **Data mounts are preserved verbatim** — the upgrade is image-only:

   ```yaml
   volumes:
     - ./data:/app/data:U
     - ${DEEPTUTOR_WORKSPACE_HOST:-./data/user/workspace}:/workspace:U
   ```

   If a true production profile is wanted later (secure cookies + HTTPS CORS),
   that is a separate change with its own review; do not bundle it here.

## Final backup procedure

1. Quiesce Product users; announce downtime.
2. `python scripts/backup_restore.py backup` against the live tree, then
   `verify` it. Record the file count and the 16 SQLite snapshot results.
3. Confirm the backup holds `system/license/*`, `system/auth/users.json`,
   `system/installation` identity, `user/settings/*` and every SQLite domain.
4. Retain the previous verified backup (`D:\AI\release-validation\c20r3\backups\pre-upgrade-20261202`)
   as the second line of defence.

## Expected migration effects

**None, by evidence.** The identical image applied zero product schema
migrations to a 46-file copy, changed no table schema, and left
`mastery_schema_migrations` at its pre-existing row. The only first-start
artefact is a 1-byte `cron/.jobs.sqlite3.migration.lock`. Expect the same on the
live tree.

## Authentication and licence checks after replacement

Do these in order; the first is not optional.

1. **Accept the age declaration for every account that needs settings access.**
   No copied account had an acceptance record, so authenticated settings reads
   fail with `audienceAgeDeclarationRequired` until
   `POST /api/audience/acknowledge {"accept":true,"policy_version":"2026-10-adults-only"}`
   succeeds. Expect the same live. The declaration modal on first login is the
   intended path; the API call is the operator fallback.
2. Log in as an existing administrator; confirm `role=admin` and
   `must_change_password=false`.
3. `GET /api/settings/license/installation-id` must still return
   `inst_0e33842271404419aa6874464de2419c`.
4. `GET /api/settings/license` must verify fresh with `ST-JOURNEY-002`,
   `expires_at 2027-11-28` and the same three features.
5. **Pre-existing licence condition:** `max_users=2` against 3 accounts gives
   `status=seat_limit_reached`, `seats_available=0`. Seat-limited features stay
   gated after the upgrade until an account is disabled or the licence is
   updated. Decide this before announcing success.
6. Read courses (4), mastery (2 paths), chat history (empty by source) and AI
   usage to confirm data reads.
7. `GET /api/settings/catalog` must load; Settings must show
   `Sub2API (Standalone)` with the twelve owner-reported candidates.
8. A saved provider is **not** an approved provider — `/api/tutor/provider-status`
   stays `unconfigured` until approval is granted per purpose. Do not read that
   as a failed upgrade.

## Rollback limitations

**`DOWNGRADE_REQUIRES_BACKUP_RESTORE`** stands. The rehearsal proved the image is
schema-compatible (no migration), but no isolated downgrade run was performed, so
"retag the old image and point it at the upgraded tree" is **not** a proven
fallback. Treat image rollback as unsupported until such a test exists.

Concretely: image rollback alone cannot roll back data. Recovery means restoring
the final backup to a fresh directory, verifying it, and switching the mount to
that consistent tree while running the retained old image. Installation and
licence files must come from the same snapshot. User records written after the
snapshot may be lost.

Additional limitations:

* The old image cannot serve a healthy backend under `ENVIRONMENT=production`
  either — a rollback must also fix that configuration, or it restores a
  still-crash-looping deployment.
* Downtime duration was not measured in rehearsal; do not invent one.

## Operator validation and recovery steps

1. After `up -d --no-build --no-deps deeptutor`, wait for
   `GET 127.0.0.1:8001/health/ready` → 200 and `docker ps` health `healthy`
   (the rehearsal reached ready in ~34 s from a restart).
2. Confirm the container's `image` is `sha256:42a7775c1aaa…` and that
   `ENVIRONMENT=development` is in its environment.
3. Run the checks in the previous section.
4. **On failure:** stop only the new Product container. Do **not** run the old
   code against upgraded data. Restore the final backup to a fresh recovery
   directory, verify it, point the mount at it, and bring up the retained old
   image with a non-production profile. Reauthenticate users.

## Retained, not deleted

Keep the old image `sha256:9dde2c5b…` and every volume. Delete nothing until the
replacement has run successfully and the owner has signed off.

## Out of scope

The Gateway's all-interface `8080` binding is a separate issue; narrowing it to
`127.0.0.1:8080` requires its own review and explicit authorisation. No real
upstream inference, no commercial spend and no Gateway credential is part of this
runbook.
