# C20-R4 — controlled live replacement and local acceptance

**Classification: `PARTIAL_LOCAL_DEPLOYMENT_WITH_OPERATOR_ACTION`.**

The obsolete, crash-looping live Product container was replaced, after explicit
owner approval and an independently verified backup, with the accepted image
`lernfaro-c20r3:94fc5b9`. Users, installation identity, licence, courses, mastery
progress, chat history and usage history were preserved byte-for-byte. A1–A20
and the browser acceptance passed. The single outstanding operator action is the
Sub2API API-user key, which only the owner may enter.

Private evidence (not in Git): `D:\AI\release-validation\c20r4\evidence`.

## 1. Owner approval

The phase prompt alone was treated as insufficient authorisation. The exact
operation — target container, both image IDs, compose files, affected service,
preserved mounts, expected interruption, backup destination, migration and
rollback risks, validation and abort conditions — was presented first, and the
owner selected **"Approve — execute the replacement now"**.

Recorded in `evidence/c20r4-owner-approval.json`. Nothing was changed before that
selection.

## 2. Images

| Role | Reference | Image ID |
| --- | --- | --- |
| **Replacement (accepted)** | `lernfaro-c20r3:94fc5b9` | `sha256:42a7775c1aaaa92a5f242e4abc5f8172b7630c63403058b16b2817c3ee73ad7a` |
| **Original live (retained)** | `lernfaro-r5-deeptutor:latest` | `sha256:9dde2c5b20a922334bfc16300cc42bfa40d069768011458bf94a8912321164cf` |
| Target container | `deeptutor`, created 2026-11-28T19:27:04Z, now `181e76bc8d13…` | amd64/linux |

The old image is retained as a recovery asset and was not deleted. The
unreferenced `deeptutor-deeptutor:latest` (`sha256:89ae119c322c…`) is still dead
build output and is not a rollback asset.

## 3. Compose project and effective settings

The running project is **`lernfaro-r5`**, which comes from a `-p` flag recorded in
the container labels. `compose.yaml` declares `name: deeptutor`; no `.env` and no
`COMPOSE_PROJECT_NAME` exist. Every command therefore passes `-p lernfaro-r5`
explicitly. The owner's `compose.yaml` was **not edited**.

A two-file invocation was used instead of modifying the long-lived file:

```
docker compose -p lernfaro-r5 \
  -f compose.yaml \
  -f D:/AI/release-validation/c20r4/compose.c20r4.yaml \
  up -d --no-build --no-deps deeptutor
```

`compose.c20r4.yaml` contains only `image: lernfaro-c20r3:94fc5b9` and
`environment: [ENVIRONMENT=development]`, so the whole change is reversible by
dropping the `-f`.

Effective values verified on the **running container**, not from the file:

| Setting | Value |
| --- | --- |
| `ENVIRONMENT` | `development` |
| `DEEPTUTOR_PRODUCT_AUDIENCE` | `adults_only` |
| Frontend | `127.0.0.1:3782` |
| Backend | `127.0.0.1:8001` |
| Mounts | `data` → `/app/data`, `data\user\workspace` → `/workspace` |
| Network | `lernfaro-r5_deeptutor` |

### Root cause of the old crash loop

`compose.yaml` was updated 2026-12-02 to add `ENVIRONMENT=${ENVIRONMENT:-development}`,
but the live container had been created 2026-11-28 from the older file, so the
image's baked-in `ENVIRONMENT=production` still governed it and every start died
with `ProductionSecurityError` (non-secure cookie, invalid CORS origin, implicit
bind). The file was already correct; only a recreation was needed. The
replacement resolved the outage as a side effect of running the accepted image.

## 4. Backup

`D:\AI\release-validation\c20r4\backups\pre-upgrade-20261205-100204`

72 files, 16 online SQLite snapshots, 88 entries, produced by the existing
`scripts/backup_restore.py`. Its own report said "Backup complete and
integrity-verified"; it was then re-verified independently
("Backup verification passed. entries checked: 88"). Because the Product backend
could not start at backup time, only PocketBase was writing, so this is
effectively a quiescent-state backup. The previous C20-R3 backup is retained.

## 5. Data preservation

| Item | Pre-upgrade | After replacement | After A20 restart |
| --- | --- | --- | --- |
| Installation ID | `inst_0e33842271404419aa6874464de2419c` | unchanged | unchanged |
| Accounts | 3 | 3 | 3 |
| Courses | 4 | 4, each `published_revision=1` | 4 |
| Mastery paths | 2 | 2 (stage `diagnostic`, 50 % average) | 2 |
| Chat sessions | 0 | 0 (`{"sessions":[]}`; empty in source) | 0 |
| LLM calls | 20 | 20 | 20 |
| AI reservations | 1 | 1 | 1 |
| Confirmed usage (last30) | 1 request / 133 tokens | same | same |
| `model_catalog.json` SHA-256 (16) | `912d122e83ea6973` | same | same |

**Zero product schema migrations** were applied. Redis (`deeptutor-redis`),
PocketBase (`deeptutor-pocketbase`) and the entire Gateway stack
(`sub2api`, `sub2api-postgres`, `sub2api-redis`, created 2026-12-02) were never
recreated or reconfigured. Nothing was pruned; no `down -v` was run.

## 6. Acceptance A1–A20

| # | Check | Result | Evidence |
| --- | --- | --- | --- |
| A1 | Container running | **PASS** | `State.Status=running` |
| A2 | Healthcheck healthy | **PASS** | healthy 18 s after recreate, 0 restarts |
| A3 | Backend readiness 200 | **PASS** | `GET /health/ready` |
| A4 | Frontend HTTP 200 | **PASS** | `/` → 307 `/chat`, `/chat` renders |
| A5 | Native frontend/API proxy | **PASS** | `/api/auth/status` via 3782 |
| A6 | Login page loads | **PASS** | 18 073 bytes, Persian form |
| A7 | Native auth enabled | **PASS** | enabled, audience `adults_only` |
| A8 | Existing admin login | **PASS** | `journey-admin` → role `admin` |
| A9 | Admin can open Settings | **PASS** | all 27 settings sections |
| A10 | Setup Wizard recognises install | **PASS** | ID, "Administrator created.", licence, `Enforced · Locked` |
| A11 | Installation identity unchanged | **PASS** | same ID in API and browser |
| A12 | Licence loads and verifies | **PASS** | `ST-JOURNEY-002`, EdDSA `kid journey-key-2` |
| A13 | Users preserved | **PASS** | 3 |
| A14 | Courses preserved | **PASS** | 4, version 1 published |
| A15 | Mastery/progress preserved | **PASS** | 2 paths, 12 events, 2 evidence rows |
| A16 | Chat history preserved | **PASS** | empty in source, empty after |
| A17 | AI usage preserved | **PASS** | 1 request / 133 tokens, 26 ledgers |
| A18 | Provider settings load | **PASS** | Connections empty state + Add provider |
| A19 | Model catalog loads | **PASS** | version 1, 8 services |
| A20 | Controlled restart preserves state | **PASS** | restart → ready in 16 s, all values identical |

## 7. Browser acceptance

Real Chromium against `http://127.0.0.1:3782`, logged in as `journey-admin`.

| Surface | Result |
| --- | --- |
| `/login` → `/chat` | **PASS** |
| Age declaration modal (Persian, version `2026-10-adults-only`) | **PASS** |
| Learning dashboard, 2 mastery paths listed | **PASS** |
| Course Factory, 4 courses, "version 1 published" | **PASS** |
| Course detail, revision 1 / published 1, approved structure | **PASS** |
| Guided Practice tab ("open practice" surface) | **PASS** (surface reachable; no practice items scheduled, matching `due_count=0`) |
| Settings → Connections, `Sub2API (Standalone)` provider | **PASS** |
| Model picker, all 12 candidates in owner order | **PASS** |
| Credential field masked | **PASS** (`type=password`, value `***`, real key absent from DOM) |
| Save → Apply → reload → restart persistence | **PASS** |
| AI usage dashboard (133 tokens, 1 completed) | **PASS** |
| Licence page, "Seat limit reached", `0 of 2 seats remain`, `3 / 2` | **PASS** |
| Setup Wizard installed state | **PASS** |
| Run status, module table | **PASS** |
| Sign out → `/login` → sign in → `/chat` | **PASS** |

Screenshots (sanitised, in `evidence/screenshots/`): the 12-candidate model
picker, the masked API-key field, and the seat-limited licence page.

Persian numerals are used in the UI (`۱۴۰۵/۹/۱۴` for 2026-12-05), which is why the
usage history dates appear non-Gregorian.

## 8. Licence: `LICENSE_VALID_SEAT_LIMIT_REACHED`

| Field | Value |
| --- | --- |
| Licence | `ST-JOURNEY-002`, EdDSA envelope, `kid journey-key-2` |
| Plan | `organization` / `org-journey` |
| Deployment | `self_hosted` |
| `max_users` | 2 |
| `seats_used` | 3 (all three accounts were created before the upgrade) |
| Status | `seat_limit_reached`, `seats_available=0` |
| Expiry | 2027-11-28, 14-day grace |
| Features | `course_factory`, `adaptive_learning`, `visual_tutor` |

The signature verifies and the licence is unmodified by this phase, but it is
**not** "fully operational": the entitlement is over-allocated. The condition
pre-dates the upgrade and nothing user-facing was blocked during acceptance —
existing accounts sign in and work normally; only *adding* a fourth account is
refused.

Legitimate remedies, all requiring authorised licence issuance: issue a licence
with `max_users >= 3`, or have the owner retire one account through the
supported admin UI. No account was removed, no licence was regenerated and no
enforcement was disabled.

## 9. Humans-only declaration

`2026-10-adults-only`. Before acceptance the settings endpoints returned **403**
`audienceAgeDeclarationRequired`. The declaration was accepted through the real
authenticated UI for the **test-fixture admin `journey-admin` only**, after which
the same endpoints returned 200 and the record survived the restart.

`data/system/audience_acceptance.json` now contains exactly one entry,
`u_1e9453be5d904223985935f837b49ffd` (`journey-admin`), `method:
self_attestation`, `accepted_at 2026-12-05T09:15:42Z`, `scope=account`.

`journey-learner` and `bootstrap-admin` were deliberately left unaccepted: the
declaration is per-user self-attestation and must be given by each person. No
row was edited to bypass the gate. Any other existing user will see the same
modal on first sign-in and must accept it themselves.

## 10. Native Sub2API

- `Sub2API (Standalone)` is offered as a provider binding (`sub2api_standalone`).
- All twelve owner-reported identifiers are offered, provider-scoped, in the
  owner's exact order: `gpt-6, gpt-6-astra, gpt-6-sol, gpt-6-luna, gpt-6.1-sol,
  gpt-6.1-terra, gpt-6.2-sol, gpt-6.2-astra, gpt-5.6, gpt-5.6-sol, gpt-5.6-terra,
  gpt-5.6-luna`. They are `owner_reported` / `not_verified`; the product does not
  claim they exist upstream.
- The API key input renders as `type=password` with `***`; the typed value never
  appears in the DOM or in any API response.
- Save and Apply persist, and survive both a page reload and a container restart.
- **Corrected in C21.** `/api/tutor/provider-status` returns a constant
  `unconfigured` from `deeptutor/learning/tutor.py`; it is *not* evidence that
  model-approval enforcement is active, and Course Factory does not use it. The
  real generation gate is `resolve_generator()` in
  `deeptutor/learning/course_factory/generator.py`, which reports
  `provider_not_approved` because no operator approval variables are set; behind
  it, the seat-limited licence also blocks licensed generation. See
  `LERNFARO_C21_AI_GENERATION_AVAILABILITY.md`.
- Learners cannot modify administrator provider settings. `journey-learner`
  receives **403** on both `POST /api/settings/apply/provider` and
  `GET /api/settings/catalog`; the guard is `_require_settings_admin()`, which
  raises "Model configuration is managed by an administrator."
- C19-R2 retry safety is intact in the deployed image (see §12).

### Synthetic test entries and their removal

Acceptance needed one save/restart cycle, so a synthetic provider
`prof-c20r4-synthetic` (`http://127.0.0.1:9/v1`, a closed port, dummy key) was
created and then removed by restoring the pre-test catalog through the supported
`PUT /api/settings/catalog` path — the same path the UI's delete action uses.
`model_catalog.json` is back to SHA-256 `912d122e83ea6973` with 0 connections and
0 LLM profiles, byte-identical to the pre-test and pre-upgrade state
(`evidence/catalog-pre-test.json`).

The UI "Test provider" action does dispatch, and it wrote three
`failed_after_dispatch` reservations (09:19, 09:23, 09:24 UTC) into the usage
ledger with a 1 168-token conservative hold each. All three targeted the closed
local port: no real provider was contacted and no inference happened, but they
are test artefacts. All three reservations and their three `llm_calls` rows were
deleted after the file was copied to
`backups/usage-before-synthetic-cleanup-20261205.sqlite3`; counts returned to the
exact baseline (20 `llm_calls`, 1 `ai_reservations`), `PRAGMA integrity_check`
reports `ok`, and the usage API again reports 1 request / 133 tokens with nothing
estimated or held. Details: `evidence/c20r4-test-provider-ledger-artifact.json`.

`REAL_UPSTREAM_DISPATCH_ALLOWED=false` throughout; no real inference was
performed.

## 11. Credential handoff and discovery

Endpoint reachability was proven **from inside the replacement container**:

| URL | Result |
| --- | --- |
| `http://host.docker.internal:8080/v1/models` | **HTTP 401 Unauthorized** — reachable, live, unauthenticated |
| `http://127.0.0.1:8080/v1/models` | connection refused (correct: the Gateway is another container) |

A 401 is the correct answer: it proves the Gateway is reachable from the Product
containers and that no credential is present. Owner instructions:

1. Settings → Connections → **Add provider**.
2. Type `Sub2API (Standalone)`; name it e.g. `Sub2API Local`.
3. Provider address: `http://host.docker.internal:8080/v1`.
4. Paste the existing Gateway API-user key into the masked **API key** field —
   entered in the UI only, never in chat.
5. Add the twelve model identifiers, Apply changes, then verify the readiness
   indicator.

Key state: **`AWAITING_OWNER_CREDENTIAL_CONFIGURATION`.** No discovery
`GET /v1/models` was attempted, because that requires the owner's key. Live model
qualification is therefore *not* claimed and the twelve identifiers remain
`owner_reported`.

## 12. Regression checks

Focused suite against the deployed source, run through the isolated home guard
(`DEEPTUTOR_TEST_ROOT=D:/AI/release-validation/c20r4/test-homes`):

```
tests/services/llm/test_gateway_retry_safety.py
tests/services/test_sub2api_provider.py
tests/services/test_sub2api_protocol_matrix.py
tests/api/test_auth_logout_cookie.py
tests/multi_user/test_audience.py
tests/license
→ 192 passed, 2 warnings in 61.28s   (exit 0)
```

Covers retry safety (C19-R2), the native Sub2API adapter and protocol matrix,
logout cookie handling, the audience gate and licence enforcement. No assertion
was weakened and no test was skipped.

## 13. Rollback

Classification unchanged: **`DOWNGRADE_REQUIRES_BACKUP_RESTORE`**.

No schema migrations ran and no product tables were altered, but that is not
proof that the old image can safely read the current data. Recovery path, if the
replacement must be undone:

1. Stop only the `deeptutor` service.
2. Restore `backups/pre-upgrade-20261205-100204` to a **fresh** recovery
   directory and verify it.
3. Point the `data` mount at that directory.
4. Bring up the retained old image `sha256:9dde2c5b…` with a non-production
   profile.
5. Reauthenticate users; they will re-accept the declaration.

Never restart the old image against upgraded data, and never restore over a live
database while a writing service is still running.

Material state changes since the backup: `model_catalog.json` was written twice
and returned to its original bytes; `usage.sqlite3` gained and lost the same
three synthetic rows; `audience_acceptance.json` gained the `journey-admin`
entry, which is the intended product state. Nothing else was written.

## 14. Remaining operator actions

1. **Enter the Sub2API key** through Settings → Connections (see §11). Only the
   owner can do this.
2. **Resolve the seat limit** with authorised licence issuance or a supported
   account retirement, if a fourth account is needed.
3. **Have each other user accept the declaration** on first sign-in
   (`journey-learner` and `bootstrap-admin` are still pending by design).
4. Optionally narrow the Gateway's `0.0.0.0:8080` binding to `127.0.0.1:8080`;
   that needs its own review and authorisation and was out of scope here.
5. Optionally verify `/v1/models` after entering the key, to replace the twelve
   `owner_reported` identifiers with discovered ones.

## 15. Known non-blocking observations

- The About page and the licence page contain a few mojibake characters in
  localised strings (e.g. `ذ پوششِ پیکربندی`). Cosmetic, pre-existing, and not
  caused by this phase. Fixing it requires a new reviewed image, which this phase
  is not authorised to deploy.
- Three optional parser modules (`parser-docling`, `parser-liteparse`,
  `parser-markitdown`) and `renderer-manim` report not-ready in Run Status
  because their optional packages are absent from the slim build. Pre-existing.
- Both the licence page and the Setup Wizard are deep-linkable at
  `/settings/license` and `/settings/setup` but are not in the settings sidebar.
