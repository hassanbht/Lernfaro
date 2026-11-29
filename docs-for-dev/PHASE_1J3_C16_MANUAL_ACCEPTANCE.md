# Phase 1J.3-C16 — Manual release candidate acceptance

C15 proved the release could be installed, upgraded and restored. C16 was about the
next question: **can the owner actually open the product and use it**, and is the one
remaining blocked capability blocked by the product or by our test fixture?

Answer: the fixture. A single approved model drives the whole Course Factory through a
real gateway, with receipts for every dispatch. The product's approval rule was not
touched.

**Verdict: release candidate is openable and operable.** Manual acceptance itself is the
owner's to perform — nothing here claims it.

| Gate | Result | Basis |
| --- | --- | --- |
| A — authoritative checkout protected | **PASS** | HEAD verified, tracked tree clean, 875/875 untracked files byte-identical, 3 SQLite databases `ok` |
| B — repeatable isolated manual environment | **PASS** | `scripts/manual_acceptance.ps1`, isolated home, own ports, own databases |
| C — verified start/stop commands | **PASS** | start, status, open, seed, stop exercised; restart keeps data |
| D — gateway Course Factory qualified | **PASS** | one approved model, three gateway dispatches, published course, accepted practice draft |
| E — authorization/approval rules intact | **PASS** | approval re-checked; pre-publish refusal; no bypass added |
| F — Persian manual guide complete | **PASS** | `LERNFARO_MANUAL_TEST_GUIDE_FA.md`, every journey with PASS/FAIL field |
| G — required localization valid | **PASS** | parity 0; en/de/de-AT/fa-IR/zh at 100 % of used keys |
| H — no unexplained regressions | **PASS** | `tests/api` 1223/3/23, LLM+narration+RAG compared in §6, Playwright 21/21 |
| I — cleanup strictly non-destructive | **PASS** | no worktree removed, no volume deleted, no data touched |
| J — no paid calls / quotas / licensing / Sub2API / GitHub | **PASS** | local fake upstream only, audit-only policy, no remote operations |

## 1. Starting and final SHA

| Item | Value |
| --- | --- |
| Starting HEAD | `cfd7fae51474982a904863ec0f738f4b49fd6be7` on `product/phase-0.5-preserve-product-layer` |
| Tracked changes at start | none |
| Untracked inventory | 875 files, all preserved |
| SQLite databases | 3, all `PRAGMA integrity_check` = ok |
| Restore tag | `product-pre-c13-0f4e2629e` |
| Disk | 124 GB free on D: |

The final HEAD is the commit that carries this document.

## 2. Manual acceptance environment

| Property | Value |
| --- | --- |
| Runtime home | `D:\AI\release-validation\c16\manual` |
| Backend | `http://127.0.0.1:8410` (`python -m deeptutor.api.run_server`) |
| Frontend | `http://127.0.0.1:3410` (`next start`, proxy to the backend) |
| API base mechanism | `DEEPTUTOR_API_BASE_URL` read by `web/lib/backend-runtime-config.ts`, used by `web/proxy.ts` — **not** `NEXT_PUBLIC_API_BASE` |
| Auth | `AUTH_ENABLED=true` (backend reads it at import) + `DEEPTUTOR_AUTH_ENABLED=true` (Next proxy) |
| Audience | `DEEPTUTOR_PRODUCT_AUDIENCE=adults_only` |
| Course Factory / question drafting | `deterministic-test-fake` — synthetic, spends nothing, contacts no network |
| Accounts | `manual-admin` (first user, administrator) and `manual-learner`, created through the product's own endpoints |
| Credentials | `<home>\credentials.txt`, never in Git, printed once by `-Action seed` |
| Ports | 8410/3410 chosen after confirming nothing listened on them |

Two things the environment deliberately does *not* do: it never points at
`D:\Project\DeepTutor-Product\data`, and it never starts a paid provider.

## 3. Commands (verified)

```powershell
cd D:\Project\DeepTutor-Product
.\scripts\manual_acceptance.ps1 -Action start     # backend + frontend, waits for both
.\scripts\manual_acceptance.ps1 -Action status    # pids, health, log paths
.\scripts\manual_acceptance.ps1 -Action open      # opens http://127.0.0.1:3410
.\scripts\manual_acceptance.ps1 -Action seed      # synthetic admin + learner
.\scripts\manual_acceptance.ps1 -Action stop      # stops only the recorded pids
.\scripts\manual_acceptance.ps1 -Action restart   # data kept
.\scripts\manual_acceptance.ps1 -Action reset -ConfirmReset   # archives, then fresh
```

Observed during C16: `status` reports both services `serving`; `stop` frees 8410 and
3410; `seed` created both accounts on a fresh home and wrote
`D:\AI\release-validation\c16\manual\credentials.txt`; `reset` archives the previous home
as `<home>-reset-<timestamp>` instead of deleting it.

Two defects found and fixed while verifying:

* `-Home` collided with PowerShell's read-only `$HOME`, so the parameter is `-TestHome`.
  `-Action` values are unchanged.
* The frontend root answers `307 → /login`, so a health check for exactly `200` made
  `start` wait out its timeout on a working server. Readiness now accepts any status
  below 400.

## 4. Containers — inventory and the unhealthy one

| Container | Project | Compose file | Image | Ports | Health |
| --- | --- | --- | --- | --- | --- |
| `deeptutor` | `lernfaro-r5` | `D:\AI\integration\lernfaro\compose.yaml` | `lernfaro-r5-deeptutor` | 8001, 3782 | **unhealthy** |
| `deeptutor-redis` | `lernfaro-r5` | same | `redis:7.4-alpine` | — | healthy |
| `deeptutor-pocketbase` | `lernfaro-r5` | same | `ghcr.io/muchobien/pocketbase:latest` | 8090 | healthy |

**Diagnosis.** The health check is `curl -fsS http://localhost:8001/health/ready`, exit
code 7 for 334 consecutive probes. It is not a networking problem: the backend process
inside the container exits during startup —

```
ProductionSecurityError: Production security requirements are not met; refusing to start
(auth_disabled, cookie_not_secure, cors_origins_missing, bind_host_implicit)
```

The container's environment predates the production security gate and cannot satisfy it.
This is a **failing developer container from the historical integration checkout**, not a
product fault: the gate is doing exactly what it was written to do, and the authoritative
Product does not use these containers (it runs natively).

Safe remediation, for the owner to run when they want the port back:

```powershell
docker compose -f D:\AI\integration\lernfaro\compose.yaml stop deeptutor
```

Nothing was stopped or removed in C16, no volume was touched, and no
`docker system prune` / `docker volume prune` was run. The manual environment uses
**no** containers.

For the gateway qualification a separate Compose project was used,
`lernfaro-gettok-c16` (see `compose.c16.yml`), reusing the seeded C14 tokenrouter volume
by name rather than sharing the stale `lernfaro-r5` project.

## 5. Gateway-backed Course Factory — qualified

The C15 block was the fixture, not the product. Evidence:

| Condition | `resolve_generator()` |
| --- | --- |
| provider `configured-llm`, approved model == configured model | generator, approved |
| different approved model | `None`, `approved_model_mismatch` |
| no provider | `None`, `provider_not_approved` |

The fixture used to pick a stage by *upstream model name*, which one approved model
cannot express. It now reads the **request**: the outline schema asks for `"modules"`,
the lesson schema for `"blocks"`, the practice-authoring prompt carries `evidence_id="…"`,
and question drafting asks for `Number of questions:` with `"hints"` and quotes sources as
`<source page="N">`. The detection lives in the fixture only; the product gained no test
bypass and its approval rule is byte-identical.

Journey, against `http://127.0.0.1:8411` (Product) → `http://127.0.0.1:18116/v1`
(get-tok) → `fake-gpt-mini`:

| Step | Observed |
| --- | --- |
| approved model | `lernfaro-r8-mini`, catalog `r8-model-mini` |
| factory status | `enabled`, `provider: configured-llm`, `model: lernfaro-r8-mini`, `test_provider: false` |
| course create | `course_895c4cf6bd20472a`, state `created` |
| outline | 1 module, evidence quotes `verified: true` against the seeded PDF page 1 |
| outline approve | `outline_approved` |
| lessons | 1 lesson, 1 block, `ready_for_publication` after approval |
| practice before publication | **404 `not_published`** — the gate holds |
| publish | `published`, revision 1, three verified evidence entries |
| practice draft | 201, batch `completed`, `validation.proposed: 1, accepted: 1` |
| gateway receipts | 3 dispatches, **all** `model: fake-gpt-mini`, `response_format: json_object`, prompt sizes 1363 / 1267 / 1770 |
| usage settlement | confirmed requests and tokens recorded on the admin ledger (270 total tokens at capture) |
| ownership | every request ran as `r8admin` / `u_46acfea677594f5bab4732e5f80b2862` |

Fail-closed behaviour was observed rather than assumed: with question-drafting approval
absent the same call returned `409 provider_not_approved`, and before the fixture learned
the drafting schema the product returned `malformed_output` with `drafts: []` — no draft
was persisted from an invalid answer.

**Classification: PASS for a single approved model and a stage-aware fixture.** Not
claimed: that a real commercial model answers all three stages as reliably; that requires
a paid provider and is out of scope by gate J.

## 6. Regression (C16, not copied from C15)

| Check | C16 result | C15 |
| --- | --- | --- |
| `pytest tests/api` | **1223 passed, 3 failed, 23 skipped** (9:30) | 1223 / 3 / 23 |
| `pytest tests/services/llm tests/services/narration tests/services/rag` | **2124 passed, 3 failed, 46 skipped** (14:22) | 2124 / 3 / 46 |
| `npm run typecheck` / `lint` / `contracts:check` / `build` | **0 / 0 / 0 / 0** | same |
| Playwright `ai-usage.live.ts` | **21/21** (1.2 min) | 21/21 |
| Required localization parity | parity 0 | 0 |

The six failures are the same six as C15, each with its own traceback:

| Test | Classification | Why it cannot run here |
| --- | --- | --- |
| `tests/api/test_plugins_router.py::test_real_wheel_http_flow_uses_managed_worker_subprocess` | missing package | isolated `pip` install exits 1 in this sandbox |
| `tests/api/test_render_storage.py::test_chat_output_reveal_requires_local_browser` | missing browser | no locally installed browser for the reveal path |
| `tests/api/test_subagents_router.py::test_connect_list_and_disconnect_roundtrip` | Windows path behaviour | asserts POSIX `/tmp`, Windows normalises to a backslash path |
| `tests/services/llm/test_claude_code_provider.py::test_missing_login_is_reported_as_error_response` | missing CLI | Claude Code CLI not installed |
| `tests/services/llm/test_github_copilot_provider.py::test_unavailable_model_does_not_send_inference[False]` / `[True]` | missing provider account | no Copilot credentials or proxy |

No test was skipped, weakened or suppressed. The Windows path case is a portability
gap in the test rather than in the product: it compares a normalised Windows path to
a POSIX literal. Changing the assertion changes what it guarantees, so it belongs in a
focused change with its own review; C16 documents it instead of loosening it.

## 7. Locales

Shipped and fully supported: `en`, `de`, `de-AT`, `fa-IR`, `zh` — all at 100 % of used
keys, and the dashboards were inspected in four of them.

Incomplete and **not** release languages: `ja`, `pl`, `pt`, `vi` (103–107 `t()` literals
each without a locale entry), plus `fr` (96.5 % of the English catalogue, above its 65 %
floor), `uk`, `tr`. The selector comes from `web/i18n/languages.ts` →
`APP_LANGUAGES`, so a locale can be hidden by removing its entry there while keeping its
bundle. C16 recommends that and deliberately does not apply it: it changes what the owner
sees at login, and the owner should choose.

## 8. Worktrees

Nothing removed. The full inventory, classification and the exact safe future commands
are in `LERNFARO_WORKTREE_CLEANUP_REPORT.md`.

## 9. User data preservation

`875/875` inventoried untracked files are byte-identical to C13's manifest, the three
Product SQLite databases pass `integrity_check`, no restoration was performed on the
Product home during C16, and the manual environment runs on its own home. Backups under
`D:\AI\release-validation\c15\backup` were not touched.

## 10. Remaining blockers

1. **Owner's manual acceptance** — the only evidence C16 cannot produce.
2. The stale `deeptutor` container still fails its health check; safe stop command above.
3. `ja/pl/pt/vi` remain incomplete; the selector still offers them unless the owner
   enables the policy in §7.
4. Six environment-dependent backend tests cannot run here.
5. Hard quotas and commercial billing guarantees remain unsupported (unchanged, gate J).
6. `next start` warns that the build uses `output: standalone`. It serves correctly
   (307 to `/login`, all 21 browser tests pass), but the launcher path the product
   documents for production is the standalone server; worth confirming before a
   container-based deployment.

## 11. Next justified action

The owner opens `http://127.0.0.1:3410`, signs in as `manual-admin`, and walks
`LERNFARO_MANUAL_TEST_GUIDE_FA.md`, which turns this into real acceptance evidence. The
only engineering follow-up that matters afterwards is whatever that walk marks FAIL.
