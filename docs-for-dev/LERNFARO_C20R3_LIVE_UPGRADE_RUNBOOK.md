# C20-R3B — live replacement approval gate

**NOT EXECUTABLE YET.** No accepted replacement image ID or successful copied-data
runtime evidence exists. Do not request live replacement approval on this basis.

Old image: `sha256:9dde2c5b20a922334bfc16300cc42bfa40d069768011458bf94a8912321164cf`.
Required source: `94fc5b9a048051232fecd08f0eeb7f1187105e42`.
Replacement image ID: **pending existing build completion and provenance check**.

Before live approval, finish the independent `lernfaro-c20r3` rehearsal with
existing-user authentication, license/install identity, course/mastery/chat/usage
reads, native Sub2API browser settings against a synthetic gateway, and restart
persistence. Capture migration/write inventory and verify original data against
pre-start evidence; distinguish live background writes from rehearsal writes.

Only after those gates pass, replace this draft with resolved commands and an
immutable accepted image ID. Required operation sequence:

1. Owner approves downtime and rollback data-loss limits; quiesce Product users.
2. Make and verify a fresh durable backup of the live data with
   `scripts/backup_restore.py backup`, then `verify`. Preserve existing license,
   installation, accounts, provider settings and all SQLite domains.
3. Stop only the Product service, not Redis, PocketBase or Gateway. Retain the old
   image and deployment config. Do not delete volumes or the original data.
4. Change only Product image reference to the verified accepted image; preserve
   current bind mounts and explicit local-only development environment, auth,
   cookies and CORS. Use `--no-build --no-deps` for the reviewed replacement.
5. Verify health, authenticated admin/settings/license, all data reads, provider
   availability and controlled restart. No real key/inference is required.
6. On failure stop the new Product; **do not run old code against upgraded data**.
   Restore the final backup to a fresh recovery directory, verify it, and switch
   mounts to that consistent recovery tree with the retained old image. Existing
   installation/license files must come from the same snapshot. User records
   written after the snapshot may be lost; measure downtime in rehearsal rather
   than inventing a duration. Reauthenticate users after recovery as needed.

The Gateway's all-interface 8080 binding remains a separate issue. Any change to
`127.0.0.1:8080:8080` requires separate review and explicit owner authorization,
including whether Docker host routing still works. No Gateway change is part of
this runbook. No real upstream inference or commercial cost guarantee is allowed.
