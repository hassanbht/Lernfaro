# Phase 1J.3-C17 — Comprehensive product-owned E2E acceptance

C17 asked two questions at once: **does the Lernfaro product actually work end to
end**, and **should anything from the newest upstream DeepTutor release be taken
into it**. The answers are recorded separately, because they have different
consequences.

- **Product acceptance: GO.** Every Lernfaro-owned flow exercised here passed
  against the authoritative checkout with real authorization, a real database,
  and a real pinned get-tok gateway in front of a deterministic upstream.
- **Upstream adoption: partial by design.** `v1.7.4` was verified and downloaded.
  Two security-relevant fixes that apply to code this product runs were adopted
  with focused tests. The rest of the 609-commit delta is deferred as a scoped
  migration, not silently merged.

Nothing was pushed. No paid provider was called. Hard quotas remain off.

---

## 1. Repository and data safety

| Item | Value |
| --- | --- |
| Branch | `product/phase-0.5-preserve-product-layer` |
| Starting HEAD | `f2df331b9f4e758e4cb8becbd955b4a278ff106b` (verified before any work) |
| Final HEAD | the tip of this branch, a docs-only commit on top of **`aeae180214595aa09d2afc5b70ce4c59f551500d`** — the code commit that carries the two adopted fixes, their tests and these reports. Both local only, not pushed; `git log --oneline -2` shows the pair. |
| Tracked tree at start | clean (0 modified) |
| Preserved untracked files | **875** at start, **877** at end (the 2 new test files are the only addition) |
| Restore/backup tags | untouched (`product-pre-c13-0f4e2629e`) |
| Product SQLite databases | `PRAGMA integrity_check` = `ok` before and after |
| Existing worktrees | not removed; the pre-existing prunable ones are untouched |
| Test services | 8417/3417 (deterministic), 8418/3418 (gateway), 8419 (restored), get-tok 18080, fake upstream 19099 — all loopback, all started by this phase |
| Containers | the historical `deeptutor*` compose project was **not** stopped or pruned; C17 used its own `lernfaro-gettok-c17` project with a fresh volume |

**One safety incident, disclosed.** The first `pytest tests/multi_user` run was
launched without `DEEPTUTOR_HOME`, so four test courses were written into the
product's real course database (2026-11-30T17:56:46Z). The database was copied to
`evidence/product-db-backup/`, exactly those four rows were removed (125 → 121
courses, `integrity_check` = ok, zero rows from that window remain), and every
subsequent run used an isolated home. No user, ledger, session or knowledge-base
record was affected. See the failure register, F3.

## 2. Isolated environment

| Property | Value |
| --- | --- |
| Test root | `D:\AI\release-validation\c17` |
| Deterministic home | `c17\home` — backend `127.0.0.1:8417`, frontend `127.0.0.1:3417` |
| Gateway-backed home | `c17\home-gateway` — backend `127.0.0.1:8418`, frontend `127.0.0.1:3418` |
| Restored home | `c17\restore-home` — backend `127.0.0.1:8419` |
| Isolated pytest home | `c17\home-pytest` |
| Gateway stack | `lernfaro-gettok-c17` (own postgres volume, own key), control API `127.0.0.1:18080`, fixture upstream `127.0.0.1:19099` |
| Approved model | `lernfaro-r8-mini` → gateway → `fake-gpt-mini` (one approved model for every stage) |
| Credentials | `c17\home\credentials-c17.txt` and `c17\home-gateway\credentials.txt`, outside every Git checkout |
| Evidence | `D:\AI\release-validation\c17\evidence` |

Identities, all created through the product's own endpoints: `manual-admin`
(installation administrator, first account), `manual-learner`, `c17-author`,
`c17-learner-a`, `c17-learner-b`, `c17-unauthorized`, `c17-gw-admin`. There is no
separate organization-administrator role in this product, so no synthetic one was
invented.

## 3. What was executed, by level

**Level 1 — browser E2E** (real Next.js → real API → isolated database, Playwright,
no mocked product API): 26 page/viewport checks across 13 shipped pages at 1440 px
and 402 px, 12 locale checks (de, de-AT, fa-IR, zh × 3 pages), 3 authorization
probes, and a second pass against the gateway-backed backend for the dashboards.

**Level 2 — gateway E2E** (real backend → real get-tok → deterministic fake
upstream that records receipts): 39 checks covering the whole author journey,
accounting parity, and three malformed-output refusals.

**Level 3 — data lifecycle E2E** (real API → persistent data → process restart →
verification): 10 checks after a real backend restart, plus a separate
backup → verify → restore → login/retention pass.

| Suite | Result |
| --- | --- |
| Gateway journey, author phase | **39 / 39 PASS** |
| Gateway journey, post-restart verify | **10 / 10 PASS** |
| Browser page/viewport checks | **25 / 26 PASS**, 1 responsive defect |
| Browser locale checks | **12 / 12 PASS** (fa-IR `dir="rtl"` confirmed) |
| Backup → verify → restore | PASS (44 entries hash-verified; restored instance logs in, retains courses and ledger) |

## 4. Headline evidence

The author journey ran against `127.0.0.1:8418`, whose only reachable provider is
the pinned gateway:

| Step | Observed |
| --- | --- |
| factory status | `provider: configured-llm`, `model: lernfaro-r8-mini` |
| source upload | real PDF through `POST /api/knowledge-bases` (sources-only), became `ready` |
| outline | 1 module, evidence entries `verified: true`, quote matches page 1 of the uploaded document |
| pre-publication practice | **404 `not_published`** — the publication gate holds |
| publish | `published`, revision 1 |
| practice draft | `batch.status: completed`, `validation {proposed: 1, accepted: 1}`, `quote_matched: true`, two progressive hints |
| duplicate request id | **0 extra dispatches**, no additional draft |
| malformed output ×3 | `batch.status: generation_failed` with `malformed_output` / `no_valid_drafts`, **no draft persisted** |
| gateway receipts | 3 dispatches, all `model: fake-gpt-mini`, `auth: present`, `response_format: json_object` |
| ledger | confirmed-request delta **3 == 3 receipts**; unknown-usage 0; held 0 |
| shadow policy | reported, `enforced: false` |
| learner view | no `correct` / `explanation` / answer keys in the learner payload |
| cross-owner | learner A gets 404 on the author's course; course list empty; installation usage 404; own spend 0 |

Rendered dashboards against that same home showed **288 confirmed tokens across 16
completed requests**, attributed to `lernfaro-r8-mini` and `OpenAICompatProvider`,
with estimation, held and released capacity all at 0 — the numbers the ledger
actually settled.

## 5. Multi-user and security

- Real concurrent identities, not one admin wearing every hat: author, learner A,
  learner B, an unauthorized account, anonymous, and an invalid token.
- Learner A and learner B cannot see the author's course or each other's spend.
- Anonymous and invalid-token requests to `/api/ai/usage/me` answer **401**.
- Learner requests to `/admin/users` and `/admin/ai-usage` are redirected to
  `/chat`; the admin API answers 404 and no user table is rendered.
- Learners already reach the chat voice endpoints (`POST /api/voice/tts|stt`
  answer 422 validation, not 403), so upstream's learner-voice fix is not needed.
- Seat limit: the repository's synthetic licence (`ST-JOURNEY-002`,
  `max_users: 2`) is enforced — the third account receives
  `generation_not_licensed`. That is licensing working, not a defect. The C17
  homes carry no licence and are unlimited.

## 6. Runtime, backup and safety

- Backup: `backup_restore.py backup` → 33 files + 11 SQLite databases, integrity
  verified. `verify` re-checked all 44 entries. `restore` into a fresh directory
  was hash-verified against the manifest.
- The restored instance was then started on its own port: login **200**, 4 courses
  retained (3 published), ledger **16 confirmed requests** retained.
- Restart of the live gateway backend: course, published revision, approved
  lessons, learner isolation and ledger all survived (`J1`–`J4`, `G6`).
- No hard quota was enabled; the shadow layer reports `enforced: false`.
- No paid provider was contacted. No licence was created or modified. No Sub2API
  terms were accepted. No GitHub push or PR was made.

## 7. Release decision

| Gate | Result |
| --- | --- |
| A — product repository and user data preserved | **PASS** (with the disclosed 4-course test write, corrected and backed up) |
| B — latest official upstream verified and downloaded separately | **PASS** (`v1.7.4`, `341af371b`) |
| C — exact ancestry and relevant differences inspected | **PASS** (`merge-base` = `f7aed0744`) |
| D — no blind upstream merge | **PASS** (2 surgical patches, everything else deferred) |
| E — Lernfaro feature inventory complete | **PASS** (see the coverage matrix) |
| F — real browser/API/database E2E | **PASS** (25/26 page checks, 1 defect) |
| G — gateway acceptance on real get-tok + fake upstream | **PASS** (39/39) |
| H — authentication and multi-user isolation | **PASS** |
| I — accounting and approval rules preserved | **PASS** (ledger parity; approval gate untouched) |
| J — installation, upgrade and restore | **PASS** for backup/restore/restart; **PARTIAL** for a version upgrade (no upgrade target exists in this phase) |
| K — frontend quality inspected | **PARTIAL** (overflow at 402 px on admin users; two untranslated Persian strings) |
| L — no paid providers, hard quotas, licensing, Sub2API or public GitHub activity | **PASS** |

**GO** for the Product as it stands, on the strength of the evidence above.
**NO-GO** for "merge v1.7.4 because it is newer": the remaining delta is a feature
migration, not a security patch. Its scoped follow-up is named in
`LERNFARO_C17_UPSTREAM_COMPARISON.md`.

## 8. What this phase did not establish

- That a **commercial** model answers every Course Factory stage as reliably as
  the fixture does. That needs a paid provider and is out of scope by gate L.
- The 21-test `ai-usage.live.ts` suite was **not** re-run: its fixture hardcodes
  `D:\AI\gateway-r8\state.json`, and pointing it at the C17 stack would have meant
  overwriting that historical phase's evidence. A C17-native browser sweep was
  used instead and is recorded above.
- No upgrade path between product versions was exercised (there was no newer
  product release to upgrade to).
- The historical `deeptutor` container remains unhealthy for the reason C16
  documented; it is not part of this product's runtime.

## 9. Next justified action

1. Fix the two Persian strings and the 402 px admin-users overflow (small,
   independent UI work).
2. Decide the `v1.7.2`–`v1.7.4` integration as its own scoped phase, using the
   matrix in `LERNFARO_C17_UPSTREAM_COMPARISON.md`.
3. Keep the owner's manual walk (`LERNFARO_MANUAL_TEST_GUIDE_FA.md`) as the last
   acceptance step; C17 raises the automated floor under it.
