# C20-R3C — accepted Product rehearsal

**Verdict: `PASS_REHEARSAL_READY_FOR_LIVE_UPGRADE_APPROVAL`**

The build bottleneck is resolved and it was never a storage shortage. The accepted
image had already been produced; both historical build clients were gone; Docker
stores everything on `D:`; and the copied-data rehearsal has now run the full
R1–R20 matrix against the verified image.

---

## 1. Authoritative state

| Item | Value |
|---|---|
| Checkout | `D:\Project\DeepTutor-Product` |
| Branch | `product/phase-0.5-preserve-product-layer` |
| HEAD | `f6a0cbb531d649e04f8e686b5c86a85b3c8ffec3` |
| Accepted implementation | `94fc5b9a048051232fecd08f0eeb7f1187105e42` |
| Origin branch SHA | `f6a0cbb5…` (0 ahead / 0 behind) |

HEAD is the accepted implementation plus documentation only: `git diff
94fc5b9..HEAD` is 10 files, 627 insertions, 0 deletions, all under
`docs-for-dev/`. The `deeptutor/` tree hash is identical at both commits
(`ba10b6dd6877a112439297cfea2df524d397595e`).

## 2. Terminal state of both builds

The PIDs recorded in C20-R3B (`24388` obsolete, `22804` accepted) no longer exist.
Their terminal state is established from artifacts, not from process records.

| Build | Terminal status | Output |
|---|---|---|
| Accepted (`22804`) | **SUCCEEDED** | `lernfaro-c20r3:94fc5b9` = `sha256:42a7775c1aaaa92a5f242e4abc5f8172b7630c63403058b16b2817c3ee73ad7a`, created `2026-12-02T22:47:16Z`, 3,743,946,110 bytes |
| Obsolete (`24388`) | **COMPLETED_TO_AN_IMAGE, NO DEPLOYMENT EFFECT** | `deeptutor-deeptutor:latest` = `sha256:89ae119c322c…`, created `2026-12-02T22:47:43Z`, referenced by 0 containers |

They exported 27 seconds apart on 2026-12-02, consistent with the two builds
sharing package-install and cache work and finishing together.

The obsolete build's `up -d --no-deps --force-recreate deeptutor` did **not**
take over the live container: the live container still carries compose project
`lernfaro-r5`, its original creation time `2026-11-28T19:27:04Z` and its
original image `sha256:9dde2c5b…`, with `RestartCount=0`. Its remaining recovery
purpose is **none** — the rollback asset is `lernfaro-r5-deeptutor`, not this
image — but it was not deleted.

No duplicate build was started; no global cleanup, no daemon stop, and no
process cancellation was performed.

## 3. Storage: location and the real root cause

Docker was **never** using `C:`. `docker info` reports `/var/lib/docker` with
overlayfs, but the backing store is a WSL2 virtual disk on `D:`:

```
CustomWslDistroDir = D:\Project\DockerData\DockerDesktopWSL
disk\docker_data.vhdx   49.06 GiB   (images, layers, build cache, volumes)
main\ext4.vhdx           0.09 GiB   (docker-desktop rootfs)
```

| Measure | Value |
|---|---|
| `C:` free | **17.67 GiB** (C20-R3B: ~660 MiB) |
| `D:` free | 107.78 GiB |
| Docker Linux filesystem | 1006.9 G size, 38.6 G used, **917.1 G available** (4%) |
| Windows TEMP | 1.27 GB |
| Engine | 29.8.0, 12 CPUs, ~13.8 GiB memory |
| Images | 22 (7 active), 13.09 GB, 3.919 GB reclaimable |
| Containers | 9, 94.21 kB, 0 reclaimable |
| Volumes | 32 (1 active), 3.496 GB, 3.496 GB reclaimable |
| Build cache | 256 records (0 active), 24.68 GB, 17.66 GB reclaimable |

**Root cause.** The `C:` pressure was transient build-side staging — Docker CLI
build-context staging under `C:\Users\Adak\AppData\Local\Temp` plus ordinary OS
activity — and it released when the two builds exited. `C:` recovered from
660 MiB to 17.67 GiB with **no cleanup action by anyone in this phase**. This is
the best-supported explanation but was not instrumented during the builds, so it
is reported as an assessment, not a proof. It is definitively *not* Docker image
storage, which lives on `D:`.

Consequence: **no storage migration is warranted.** Docker is already on `D:`;
moving it again would add risk for no benefit. No pruning was performed. The
inventory of cleanup candidates (`17.66 GB` build cache, `3.919 GB` images,
`3.496 GB` volumes) is recorded but every item remains owner-gated, and none of
it would relieve `C:`.

## 4. Image provenance — verified, not inferred from the tag

| Proof | Result |
|---|---|
| Image `deeptutor/**/*.py` vs authoritative tree, sha256 per file, 1308 files | **IDENTICAL** — manifest digest `ab858c74…` on both sides |
| Working tree clean for source paths | yes |
| HEAD vs baseline source tree | identical (`deeptutor` tree `ba10b6dd…`) |
| Architecture | `x86_64` |
| Frontend build | `.next` present, `BUILD_ID u2m_rQ-0KzwmSjtZh-Wxl` |
| Start assets | `start-backend.sh`, `start-frontend.sh`, `supervisord` programs |
| Native `sub2api_standalone` | present — display name `Sub2API (Standalone)`, 51 registry providers |
| Twelve candidates | exactly 12, `owner_reported` / `not_verified` |
| C19-R2 retry correction | file present (covered by the identical manifest), behaviour re-proven by 11 passing tests |

## 5. Rehearsal startup

`docker compose -f compose.yaml up -d --no-build` on project `lernfaro-c20r3`,
image `lernfaro-c20r3:94fc5b9`, data mount
`D:\AI\release-validation\c20r3\data`, loopback ports 4801/4802/8501,
`ENVIRONMENT=development`, `REAL_UPSTREAM_DISPATCH_ALLOWED=false`. The live data
directory is not mounted. Compose `config --images` confirms the service
references the verified image.

## 6. Acceptance results R1–R20

| # | Gate | Status | Fresh evidence |
|---|---|---|---|
| R1 | Backend healthy | **PASS** | `/health/ready` → 200 `{"status":"ready"}` in 10 s |
| R2 | Frontend + native API proxy | **PASS** | `/` → 307→`/chat`; `4802/api/auth/status` → 200 through the Next proxy |
| R3 | Existing administrator login | **PASS** | `journey-admin` → 200, `role=admin`, `is_admin=true`, `must_change_password=false`, copied bcrypt hash unchanged |
| R4 | Native auth still enabled | **PASS** | `enabled=true`; `/api/auth/register` → 403; `cookie_secure=false`; CORS `http://127.0.0.1:4802` |
| R5 | Installation identity | **PASS** | `inst_0e33842271404419aa6874464de2419c`, identical to pre-start file |
| R6 | License state | **PASS** | `ST-JOURNEY-002`, `org-journey`, organization plan, expires 2027-11-28, 3 features, `verified_at 2026-12-05T08:43:06Z` |
| R7 | Courses + revisions | **PASS** | 4 courses, each `published_revision=1` |
| R8 | Mastery / progress | **PASS** | 2 paths, `avg_mastery_pct=50`, stage `diagnostic`; practice overview returns a practicable recommendation |
| R9 | Chat history | **PASS** | `/api/sessions` → `[]`; live source and copy both `sessions=0 messages=0`, so empty is the source's real state |
| R10 | Historical AI usage | **PASS** | `last30`: 1 confirmed request, 133 tokens, `{completed:1}`, 8 ledgers read |
| R11 | Setup Wizard recognises upgrade | **PASS** | `is_first_user=false`; all 8 provisioning steps true; `provisioning_completed=true` |
| R12 | Model catalog loads | **PASS** | version 1, 8 services, 0 connections pre-save, no error |
| R13 | Native Sub2API in Settings | **PASS** | `sub2api_standalone` / `Sub2API (Standalone)` in-image |
| R14 | Twelve candidates | **PASS** | exactly the 12 owner-reported IDs, in-image |
| R15 | Synthetic connection saves | **PASS** | `apply/provider` → 200, `active_profile_id=prof-synthetic-c20r3`, key masked `***`, draft null, on-disk persisted |
| R16 | Restart preserves connection | **PASS** | restart → ready in 34 s; profile/model/base_url/key intact; admin session still valid |
| R17 | C19-R2 retry safety | **PASS** | `test_gateway_retry_safety.py` **11 passed**, exit 0 |
| R18 | Copied DB integrity | **PASS** | `PRAGMA integrity_check` **19/19 ok** |
| R19 | Migrations classified | **PASS** | 0 product schema migrations; see `LERNFARO_C20R3_DATA_COMPATIBILITY.md` |
| R20 | Live data unchanged | **PASS** | 6 durable DBs logically identical to the verified backup; no Product DB written since it |

Only synthetic fixtures were used. No real gateway credential was configured and
no real model request was dispatched.

**R17 runtime note.** The production image has a deliberately read-only rootfs
and no `pytest`, so the suite could not execute inside the container. It ran on
the authoritative checkout whose `deeptutor` tree is byte-identical to the image
(manifest `ab858c74…`), which is why that result transfers.

## 7. Findings the upgrade plan must carry

1. **Age declaration is unaccepted on every existing account.** The copied
   settings declare `adults_only`, and none of the three accounts had an
   acceptance record — authenticated settings reads were refused with
   `audienceAgeDeclarationRequired` until `POST /api/audience/acknowledge`
   succeeded. The live data has the same flag and the same unaccepted accounts,
   so after the upgrade each existing account (admin included) must accept the
   18+ declaration before settings/licence pages work. A designed first-login
   step, not a defect — but it must be in the operator checklist.
2. **The licence seat limit is already exceeded.** `ST-JOURNEY-002` allows
   `max_users=2`; there are 3 accounts, so status is `seat_limit_reached` with
   `seats_available=0`. Pre-existing and identical live. Seat-limited features
   stay gated after the upgrade until an account is disabled or the licence is
   updated.
3. **Saved provider ≠ approved provider.** After R15 the catalogue persists but
   `/api/tutor/provider-status` still reports `unconfigured` ("No approved AI
   provider is configured in this build"). Persistence and approval are separate
   gates by design.
4. **The live deployment is currently unable to serve a healthy backend** — see
   the runbook. This is pre-existing and already recorded in C20-R2.

## 8. What this does not establish

No live upgrade was performed. No live data was migrated. Live upgrade approval
is now reasonable, but it is still the owner's decision and requires both the
backup step and the current live-backend failure to be handled (see the
runbook). Capacity, latency and billing under real inference remain untested —
that belongs to the separately gated real-Sub2API work, not this phase.

Detailed evidence: `D:\AI\release-validation\c20r3\evidence\c20r3-*.json`.
