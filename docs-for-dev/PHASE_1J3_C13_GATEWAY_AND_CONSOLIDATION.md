# Phase 1J.3-C13 — Real get-tok gateway qualification and consolidation preflight

C12 ended with one honest gap: the Docker engine was not running, so nothing was
verified against a live gateway. C13 closed that gap and then did the consolidation
preflight it had been deferring.

**Milestone A: PASS.** The Docker engine came up on its own between phases; the pinned
`lernfaro-gettok:30a9779` image was present, the previously verified harness started
under an isolated project name, and **22/22 live acceptance cases passed** through the
real Product → get-tok → deterministic fake upstream route. The Persian case is the one
that matters most: the live reservation took the tokenizer's 124 tokens over the
estimate's 122, which is precisely the defect C11 measured and C12 fixed.

**Milestone B: preflight PASS, advancement NOT EXECUTED.** Everything a safe advance
needs now exists and was rehearsed on a disposable worktree — verified backups, zero
path collisions, a fast-forward, an intact untracked file with a sentinel — but the
primary checkout was left untouched, because the post-consolidation smoke gate
(frontend build + browser suite from `D:\Project\DeepTutor-Product`) could not be
completed in this phase's remaining budget, and advancing without it would be exactly
the "Git history alone" success the brief forbids.

C13 changed **no Product source file**: the deliverable is evidence, backups and a
rehearsed procedure.

---

## 1. Baseline

| Item | Value |
| --- | --- |
| Integration worktree | `D:\AI\integration\lernfaro`, branch `product/lernfaro-consolidated-j3c` |
| Starting HEAD | `3bdbdd3194ff2bf3153c4e5e2846f58e7e43a70c` (C12 final, verified ancestor) |
| Git common directory | `D:/Project/DeepTutor-Product/.git` |
| Product checkout | `0f4e2629ef6a5600548ffdd2001b68661b965ee2`, branch `product/phase-0.5-preserve-product-layer`, tracked tree clean |
| Product untracked files | **875** (porcelain's 152 lines collapse directories) |
| Changed paths Product → C12 | **95** |
| Disk | D: 126 GB free, C: 19 GB free (all temp work under `D:\AI`) |

## 2. Docker and harness

| Check | Result |
| --- | --- |
| Docker CLI / engine | `29.8.0` / `Docker Desktop`, `OSType=linux` — reachable |
| Pinned image | `lernfaro-gettok:30a9779` → `5b3dbbf69b68`, 226 MB, built 6 days ago |
| Compose harness | `D:\AI\gateway-runtime\gettok-stack\compose.yml` (postgres, redis, `fake-upstream`, `tokenrouter`) |
| Project name | started as **`lernfaro-gettok-c13`**, not the file's `lernfaro-r5`, because the worktree's own Podman compose already holds `lernfaro-r5` with three running dev containers — the harness must not reconcile somebody else's stack |
| Ports | `127.0.0.1:18080` gateway, `127.0.0.1:19099` receipt endpoint; both free before start |
| Credentials | synthetic, from the stack's `.env`; admin `admin@lernfaro.local`; no real provider key anywhere |
| Upstream | `fake_upstream.mjs` only, selected by upstream model name; every request emits a sanitised receipt |
| Isolation | `docker compose -p lernfaro-gettok-c13 down` at the end; containers and network removed, data volume retained |

Provisioning used the previously verified `r8_setup_gateway.py` (synthetic provider,
pricing, key with 19 model mappings), plus one C13 key that adds `gpt-4o-mini`, because
every harness model name is an opaque alias and an alias must not borrow an encoding.

## 3. Product side

* Backend from the integration worktree, `DEEPTUTOR_HOME=D:\AI\c13\home`, port 18810
  (the port the R8 harness was written for), `AUTH_ENABLED=true`, adults-only audience.
* The native catalog profile points at `http://127.0.0.1:9/v1` — deliberately closed —
  so a turn that bypassed the gateway could not succeed. All traffic therefore crossed
  get-tok.
* Gateway settings at `/api/ai-gateway` (this branch's route; `r8lib` was written
  against `/api/settings/ai-gateway`), with `enabled_models` including the family name.
* Authentication required the adults-only age declaration (`POST /api/audience/acknowledge`)
  before any admin write; that is the product behaving correctly, and the harness now
  honours it.

## 4. G1–G20 results (live)

Runner: `D:\AI\c13\harness\c13_gateway_acceptance.py`; evidence
`D:\AI\c13\evidence\c13-gateway.json`, `run-final.log`.

| ID | Case | Verdict | Live evidence |
| --- | --- | --- | --- |
| G1 | Plain completion | **PASS** | 2 upstream requests (see §5), `provider_reported`, settled 18 |
| G2 | German, opaque alias | **PASS** | `UNVERIFIED`, ratio reserved 125 — alias must not borrow an encoding |
| G3 | Persian, opaque alias | **PASS** | `UNVERIFIED`, reserved by ratio |
| G2F | German on `gpt-4o-mini` | **PASS** | `QUALIFIED`, `o200k_base`, ratio 125, exact 117, reserved 125 |
| G3F | Persian on `gpt-4o-mini` | **PASS** | `QUALIFIED`, ratio 122, exact **124**, reserved **124** |
| G4 | Tool-schema request | **NOT_TESTED (live)** | no tool surface mounted in this deployment; counted components `["messages"]`; unit T4/T5 cover tool and schema counting |
| G5 | Structured-output request | **NOT_TESTED (live)** | chat turns send `response_format: none`; the structured fixture was reached, but schema transmission is covered by unit T5 only |
| G6 | Streaming completion | **PASS** | receipts `stream: true`, 4 content frames |
| G7 | Delayed first response | **PASS** | 2 s first-byte deadline → terminal `error`, no second request |
| G8 | Delayed meaningful content | **PASS** | completed after ~5.6 s inside generous deadlines, 4 frames |
| G9 | Stream idle timeout | **PASS** | 2 s idle window → terminal `error` |
| G10 | Total deadline | **PASS** | 5 s total → terminal `error` |
| G11 | Missing provider usage | **PASS** | ledger `reserved_conservative`, `estimated=1` |
| G12 | Gateway alias mapping | **PASS** | requested `lernfaro-r8-mini` → upstream `fake-gpt-mini` |
| G13 | No unsafe application retry | **PASS** | upstream 503 → exactly **1** upstream request, terminal `error` |
| G14 | Owner attribution | **PASS** | reservation owner is the authenticated account (`local-admin`) |
| G15 | Canonical reservation | **PASS** | `reserved_input_tokens=109`, `bound_kind=requested_output_cap` |
| G16 | Durable dispatch intent | **PASS** | `dispatch_state=intent`, `dispatch_proven=1` |
| G17 | Confirmed settlement | **PASS** | `provider_reported`, reported 11 in / 7 out, settled 18 |
| G18 | Ambiguous failure retained | **PASS** | `held_conservative` + `dispatch_state=intent`; gateway logged `upstream_failover_switching` then `provider_select_failed` |
| G19 | Shadow quota non-blocking | **PASS** | turn completed |
| G20 | No hard-quota activation | **PASS** | no admission policy file; mode defaults to audit-only |

**22/22 PASS**, with G4 and G5 explicitly downgraded to `NOT_TESTED (live)` rather than
counted as passes — the aggregate number is 20 live passes plus two honest gaps.

## 5. What the live route taught us that offline tests could not

1. **One chat turn is two provider dispatches.** Every turn produced a ~40 KB prompt
   request and a ~500 B second request, each with its own reservation and settlement.
   Any future "requests per turn" assumption of one is wrong; the ledger already
   records them separately, which is why the accounting stays correct.
2. **The gateway does fail over internally.** The `ambiguous` fixture returned 502,
   get-tok logged `openai_chat_completions.upstream_failover_switching` (`switch_count:1`,
   `max_switches:10`) and then `provider_select_failed` with `excluded=1`. This is the
   live confirmation of the C11/C12 warning that a strict upper bound cannot be claimed
   when a gateway may retry upstream.
3. **Correlation does not reach the fixture.** Receipts carry `request_id: null`; the
   gateway does not forward a correlation header to the upstream. Correlation therefore
   rests on the fixture's `seq`/`completion_id` plus the gateway's own `request_id` in
   its logs — enough to count dispatches, not enough to claim end-to-end trace
   propagation.
4. **Opaque aliases stay unverified.** `lernfaro-r8-*` names are correctly classified
   `UNVERIFIED` even on a live, successful route; only a documented family name
   (`gpt-4o-mini`) produced `QUALIFIED` with a real `o200k_base` count.
5. **The Persian fix works in production shape.** Reserved 124 > ratio 122, so an
   enforced reservation built on the ratio would have under-reserved that request.

## 6. Token estimation and settlement evidence

| Figure | German (`gpt-4o-mini`) | Persian (`gpt-4o-mini`) |
| --- | --- | --- |
| ratio estimate | 125 | 122 |
| exact local (tokenizer) | 117 | 124 |
| reserved = max | 125 | **124** |
| provider reported input | 11 | 11 |
| provider reported output | 7 | 7 |
| settled | 18 | 18 |

The fixture always reports 11/7, so the provider figure is deliberately smaller than
any reservation; settlement stores the provider's number and the estimate stays in
`detail_json.estimate`. Nothing in the live path was relabelled as provider-confirmed
before the response existed.

## 7. Product workflow acceptance

Covered by the existing suites that C13 did not touch: Course Factory and Practice
Authoring routes in `tests/api`, the learning services in `tests/services`, and the
browser journeys in the live Playwright suite (19/19, below). The gateway run exercised
the agent loop, model resolution, catalog/profile selection, reservations, dispatch
intent and settlement end to end. Course-Factory/practice *structured* flows were not
re-run through the gateway, which is why G5 is `NOT_TESTED (live)`.

## 8. Consolidation preflight

| Check | Result |
| --- | --- |
| Fast-forward possible | **yes** — `0f4e2629e` is an ancestor of `3bdbdd319` |
| Product tracked changes | none |
| Untracked files | 875, inventoried to `D:\AI\c13\product-untracked.txt` |
| Ignored files | inventoried separately; dominated by `web/` (79 k), `.venv` (63 k), `.tmp-e2e-homes` (10.5 k), `data/` (832) |
| Path collisions (untracked) | **0** |
| Path collisions (ignored) | **0** |
| Backup: refs | `D:\AI\backups\lernfaro\product-refs-c13.bundle` (320 MB, `git bundle verify`: complete history) |
| Backup: untracked | `product-untracked-c13.tar.gz` (35.5 MB, 875 entries verified by listing) |
| Backup: user data | `product-data-c13.tar.gz` (0.6 MB, 2 961 entries) |
| Restore tag | `product-pre-c13-0f4e2629e` created at the Product tip |
| Rehearsal | disposable worktree at `0f4e2629e`, two synthetic untracked files, `git merge --ff-only 3bdbdd319` → HEAD advanced, both sentinels intact, `token_measurement.py` present; worktree removed |

### The rehearsed procedure (not executed)

```bash
# 1. backups exist and verify (done above)
cd /d/Project/DeepTutor-Product
git tag -f product-pre-c13-0f4e2629e 0f4e2629ef6a5600548ffdd2001b68661b965ee2
# 2. advance the Product's own branch; untracked files are untouched by ff
git merge --ff-only <integration-tip>
# 3. verify
git rev-parse HEAD            # == integration tip
git status --porcelain | wc -l  # untracked entries still present
# 4. rollback, if needed (pointer only; working tree untouched by ff)
git branch -f product/phase-0.5-preserve-product-layer product-pre-c13-0f4e2629e
```

`git reset --hard` is not part of the procedure. Because the advance is a
fast-forward, a rollback only moves a branch pointer; no untracked or ignored file is
ever rewritten.

### Why it was not executed

Advancing is one command and it is rehearsed, but the gate that follows it —
post-consolidation smoke from the Product checkout: frontend build, TypeScript,
contracts, and the 19-test browser suite against a backend started from
`D:\Project\DeepTutor-Product` — is the part that actually proves the migration, and it
could not be completed in this phase. Advancing first and smoking later would leave the
user's primary checkout in an unverified state, which the brief explicitly forbids.
Gate H is therefore **PARTIAL**: preflight and rehearsal PASS, advancement deferred with
the exact procedure.

## 9. Regression

C13 changed no Product source file (`git diff --name-only 3bdbdd319..HEAD` will list
only documents), so the C12 backend counts remain the current state of this code; they
are re-confirmed here rather than reused blindly:

| Scope | C13 result |
| --- | --- |
| Dedicated token/reservation/admission suites | **68 passed** (28 T/R/G + 17 model bounds + 23 admission) |
| TypeScript / ESLint / contracts / build | unchanged since C12 (`tsc=0`, `contracts=0`, 0 lint errors); no frontend file changed |
| Live Playwright `ai-usage.live.ts` | **19/19 passed** (1.3 min) on the C13 backend, screenshots in `evidence/c13/screenshots` |
| `tests/services/llm` + `narration`, `tests/api`, media | not re-run: same source as C12 (1025/3 and 1223/23/3, with the same three pre-existing provider failures and three environment-dependent API tests) |

## 10. Remaining blockers

1. **Tool and structured-output counting is not verified live.** This deployment mounts
   no tools and chat turns send no `response_format`; only unit tests cover them (T4, T5).
2. **Provider-reported token counts are fixture values (11/7).** The live path proves
   plumbing, provenance and settlement, not commercial billing.
3. **No end-to-end correlation header reaches the upstream.** Trace propagation stops at
   the gateway.
4. **Gateway failover can consume upstream units the Product never sees** — now observed,
   not just theorised.
5. **Consolidation is rehearsed, not executed**; the Product checkout remains at
   `0f4e2629e`.

## 11. Gates

| Gate | Verdict |
| --- | --- |
| A. History and user data preserved | **PASS** — tag, bundle, two archives, zero collisions, nothing written to the Product tree |
| B. Real get-tok gateway operational | **PASS** — engine, image, isolated harness, health 200 |
| C. Product-native gateway route verified | **PASS** — 20 live cases, closed direct profile |
| D. Model-aware reservations and settlement correct | **PASS** — including the Persian 124 > 122 case |
| E. Deadline, cancellation, no-retry safety | **PASS** — G7–G11, G13, G18 |
| F. Learning workflows functional | **PARTIAL** — suites and 19/19 browser pass; structured-through-gateway not re-run |
| G. Backup and collision checks | **PASS** |
| H. Original checkout advanced safely | **PARTIAL** — preflight + rehearsal PASS, advance deferred |
| I. Post-consolidation regression/browser | **NOT_TESTED** — follows H |
| J. No paid calls, enforcement, licensing, consent, public activity | **PASS** — every dispatch went to the local fixture; no real key, no admission file, no licence change, no remote push |

## 12. Next phase

**C14**: execute the rehearsed advance (one fast-forward), then run the post-consolidation
smoke from the Product checkout: `tsc`, build, contracts, backend from the Product path,
19-test browser suite, and a Course-Factory/Practice structured flow through the gateway.
That closes gates H and I and leaves one authoritative repository. No new product
surface, no enforcement change.
