# C20-R2 — safe upgrade plan to the accepted Product

**No live upgrade is authorized by this plan.** The existing deployment source
is older than accepted C19-R7 and cannot safely configure the native Sub2API
connection. Perform this plan only after separate owner approval.

## Rehearsal first

1. Retain the verified C20-R1 backup and create a fresh second backup immediately
   before rehearsal. Store it outside the data source and verify it.
2. Make an access-controlled copy of `D:\AI\integration\lernfaro\data` into an
   isolated rehearsal directory. Do not use the live tree. Copy/restore only via
   the Product backup tool so SQLite data is consistent.
3. Create an isolated Compose project with the authoritative checkout
   `D:\Project\DeepTutor-Product` at `94fc5b9…`; use distinct loopback ports,
   distinct copy mounts and no live Gateway credentials. Build the accepted
   Dockerfile production target from that checkout. Do not reuse the old image.
4. Match the local-development profile only for rehearsal: `ENVIRONMENT=development`,
   loopback ports, native auth enabled, local HTTP cookie, exact loopback frontend
   CORS origin. Do not invent an HTTPS production origin. Keep all production
   requirements intact for a future production deployment.
5. Start only the rehearsal dependencies and accepted Product. Record image IDs,
   mounts, effective environment names and migrations. A migration must occur
   only in the copied tree.
6. Smoke test through the browser/API with an existing copied administrator:
   authenticated login, settings read, license/installation identity, course read,
   mastery/progress read, chat-history availability, AI-usage read, provider
   settings load and model catalog load. Do not add a real Sub2API key or send
   inference. Validate the catalog is still empty/preserved unless intentionally
   configured in the copy.
7. Run focused source tests on the authoritative checkout: provider discovery,
   Sub2API provider and protocol matrices, retry safety, Course Factory generator
   resolution, license/setup tests appropriate to changed paths. Record current
   result rather than relying on C19 history.
8. Stop the rehearsal, compare its copied data inventory to the pre-rehearsal
   manifest, identify expected migrations/writes, and verify the original live
   data hashes have not changed. Determine whether old-version rollback after
   new-version writes is supported; assume **not rollback-safe** unless tested.

## Decision gate for a live upgrade

Proceed only after the owner explicitly accepts downtime, user session invalidation,
the reviewed migration/write list, verified backup location, recovery owner and
rollback limits. Quiesce users, make/verify a final backup, stop only the
`lernfaro-r5` Product service, and deploy the accepted image using the exact same
live bind mounts. Never delete volumes, initialize a new data directory, replace
PocketBase/Gateway databases, or run `compose down -v`. Keep the prior image
tag/ID for container rollback; restore data only from the verified backup and
only into a fresh recovery procedure. The old code must not be restarted against
newly migrated data unless rehearsal proves that downgrade safe.

After deployment, verify health, authenticated administrator settings, license,
course/mastery/chat/usage reads, data hashes where no expected write occurred,
and persistence across a controlled restart. Only then ask the owner to add the
Sub2API Local connection through the UI with
`http://host.docker.internal:8080/v1`, a masked existing API-user key, and one
read-only Product discovery. No approval/default selection or generation call
is part of the upgrade.

## Dispatch restriction

`REAL_UPSTREAM_DISPATCH_ALLOWED=false` remains mandatory. The accepted Course
Factory path’s normal 8,000-token limit, 120-second timeout and retry behavior,
plus unproven Gateway internal retry/failover controls, mean
`LIVE_DISPATCH_NOT_BOUNDED`. A future live test needs a separate approved control
design, terms review and budget authorization.
