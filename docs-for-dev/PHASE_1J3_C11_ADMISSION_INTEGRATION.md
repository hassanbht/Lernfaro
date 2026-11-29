# Phase 1J.3-C11 — Transactional admission integration, model-bound qualification and provider usage evidence

C10 proved the installation admission authority was atomic **on its own**. That is the
easy half. A counter that can be incremented atomically says nothing about whether a
real dispatch can be held against it, because the counter and the reservation live in
two different SQLite files and no transaction spans them.

C11 answers the three questions C10 left open, with executable evidence rather than
another document:

1. Can the authority be wired to the **real** reservation lifecycle without any path
   from production? (`admission_integration.py`)
2. At each crash point between the two writes, is the surviving state conservative —
   capacity retained, or released only with proof of non-dispatch? (A7–A15)
3. Can a **defensible pre-dispatch token bound** be computed for any routed model, and
   is the Product's `characters / 3.5` estimate one? (`model_bounds.py`, Q1–Q10)

The answers are: yes, test-only; yes at all five crash points; and **no, the estimate
is not a bound — for Persian it under-counts by 23 % on this phase's fixtures.**

---

## 1. Baseline

| Item | Value |
| --- | --- |
| Integration worktree | `D:\AI\integration\lernfaro` |
| Branch | `product/lernfaro-consolidated-j3c` |
| Git common directory | `D:/Project/DeepTutor-Product/.git` (Product-owned) |
| Starting HEAD | `10df4802e30cbacfcc1639a896f6447733582299` (C10 docs) |
| Feature commit (this phase) | `9172dc613` |
| Original Product checkout | `D:\Project\DeepTutor-Product` at `0f4e2629ef6a5600548ffdd2001b68661b965ee2`, 152 untracked entries, untouched |
| Worktree before starting | clean; C10 an ancestor of HEAD |

## 2. The real lifecycle, and where an authority could sit

Traced through `reservations.py`, `usage_ledger.py`, `usage_reporting.py`,
`metrics.py`, the narration service and the gateway adapters:

```
authenticated owner
  -> policy + model resolution        (usage_policy, config.py, gateway mapping)
  -> reserve()                        owner ledger, BEGIN IMMEDIATE   <- atomic
  -> mark_dispatch_intent()           durable possible-dispatch mark  <- atomic
  -> provider transport               (not transactional, not ours)
  -> usage measurement                (provider-reported or unknown)
  -> settle()                         owner ledger                   <- atomic
  -> reporting + reconcile()          read-only comparison of files
```

The installation authority can only participate at the boundaries of that sequence.
It cannot make the sequence atomic, and C11 does not pretend otherwise.

### Ownership matrix

| Concern | Owner | C11 position |
| --- | --- | --- |
| Installation capacity | `admission_authority` | **admission gate only**; never the record of what was consumed |
| Per-owner consumption | `reservations` / `usage_ledger` | authoritative for settlement and for provider-reported usage |
| Request correlation | `reservations.idempotency_key` + `claim_key` | both required; the link row stores the pair |
| Provider dispatch identity | the C5 `dispatch_state` on the reservation row | unchanged; the authority records a parallel *stage*, never a dispatch identity |
| Settlement | owner ledger first, then the claim | owner first, so a crash leaves "settled but unreconciled", which recovery can resolve |
| Recovery | `IntegratedAdmission.recover()` (test) / `recover_stale()` (product) | evidence-driven; timestamps are never the deciding input |
| Audit | `ai_shadow_decisions` + `ai_admission_links` + claim `detail_json` | three separate records, each readable on its own |

The authority must not become a second source of truth for consumption. It stores
`amount` as *admitted capacity*, and once settled that number is copied from the
owner ledger's figure — never recomputed from provider responses.

## 3. Test-only integration boundary

`deeptutor/services/llm/admission_integration.py` is the adapter. Three properties,
each with a test that would fail if it stopped being true:

1. **Constructor gate.** `IntegratedAdmission` requires a `HarnessTicket`; the
   constructor raises `ProductionActivationRefused` for anything else (A1b).
2. **No selection path.** The module reads no environment variable, settings file,
   request field or feature flag (A1c). There is no switch to flip.
3. **No import.** Nothing under `deeptutor/` imports it (A1) — the only isolation
   claim that can actually hold in a language without module-level enforcement.

The honest framing: A1 is an **accident guard**, not a security boundary. A caller
that constructs the ticket directly can use the adapter. What protects production is
that production never calls it, and the test above makes an accidental call a review
failure rather than a silent one.

### The integrated flow

```
claim  (authority, atomic)          -> stage=claimed
owner reservation (ledger, atomic)  -> stage=linked   + ai_admission_links row
dispatch intent (ledger, atomic)    -> stage=intent
transport                           -> only if may_dispatch (stage==intent)
settlement (ledger then authority)  -> stage=settled
```

**This is not a cross-database transaction.** It is five commits in two files with
durable evidence between them. A reader who needs one sentence: *the sequence is not
atomic; it is recoverable, and every intermediate state has a defined conservative
resolution.*

## 4. Cross-ledger failure semantics

The load-bearing design decision is that each stage is written into the **claim row's
own** `detail_json`, inside the same `BEGIN IMMEDIATE` transaction domain as the
capacity it describes. That is what makes recovery a lookup rather than a guess.

| Stage | Capacity | Owner ledger | Resolution | Test |
| --- | --- | --- | --- | --- |
| `claimed` | held | no row | release (provably never dispatched) | A7b |
| `owner_write_failed` | held | no row or unlinked | release (annotated proof of non-dispatch) | A16b |
| `linked` | held | row `reserved`, `dispatch_state=not_attempted` | release — the ledger itself proves nothing left | A7b |
| `linked` | held | row `settled` | settle the claim at the owner's figure | A13b |
| `intent` / transport crash | held | row `intent` | **hold**; never auto-release | A8–A11, A14 |
| `settled` | settled | row `settled` | consistent | A2 |

Six dispatch states, as C5 defined them, and C11 adds no seventh: *never dispatched*,
*may have occurred*, *confirmed*, *settled*, *held*, *released with evidence*. A claim
is released only by the fourth-to-last of those and never by a timeout.

### Invariants, and where each is checked

| Invariant | Evidence |
| --- | --- |
| No dispatch before durable admission evidence | `LinkedAdmission.may_dispatch` is false until `stage==intent`; the worker refuses transport otherwise (A2) |
| A claim absent from the owner ledger stays recoverable | A16b: capacity `reserved`, stage annotated, released only after the failure is proven |
| A crash cannot erase admitted capacity | A7–A11: every crash leaves `committed >= 60` |
| A duplicate attempt cannot create a second claim | A5: `duplicate=True`, same `reservation_id`, one row |
| A new dispatch cannot reuse a completed identity | A6: distinct attempt identities → distinct claims and reservations |
| Settlement cannot double-count | `admission_authority.settle()` is idempotent on a settled claim (C10 R-series, still green) |
| Ambiguous delivery stays conservative | A14: a claim at `intent` survives recovery as `held` |
| Recovery does not guess from timestamps | `recover()` branches on stage + owner `dispatch_state`; the clock is recorded, not consulted |
| An inconsistency is never success | `sync_status()` returns `consistent=False` with a reason (A13, A13b) |

## 5. Failure-mode contract

| Failure | Isolated harness | Production (audit-only, unchanged) |
| --- | --- | --- |
| Installation database locked | `BEGIN IMMEDIATE` waits up to the busy timeout, then raises; nothing is reserved | n/a — no authority call exists |
| Installation database unavailable | raises; the owner write never happens (A16) | n/a |
| Owner database unavailable | claim annotated `owner_write_failed`, capacity retained, released by recovery | existing `AccountingUnavailable` behaviour |
| Malformed policy | existing policy validation rejects before reservation | unchanged |
| Model not qualified | `model_bounds.qualify()` → `UNVERIFIED`; the harness does not reserve from a ratio | unchanged: production still uses the estimate for audit |
| Unknown reservation envelope | existing `reservations` validation | unchanged |
| Claim ok, owner write fails | stage annotated, capacity held (A16b) | n/a |
| Owner write ok, sync fails | link write failure → `admitted=False`, `unlinked=True`, no dispatch | n/a |
| Provider timeout | existing conservative settlement; claim follows the owner row | unchanged |
| Recovery finds inconsistency | `consistent=False` with a typed reason; nothing is silently fixed | unchanged |

The separation is structural: the harness cannot run without a ticket, and the
production path never obtains one, so there is no runtime flag whose misconfiguration
could turn audit-only into enforcement.

## 6. Multi-process evidence

Real OS processes, real SQLite files, no mocks in the concurrency path.

| Scenario | Result |
| --- | --- |
| Six processes, one slot (`limit=100`, `amount=60`) | exactly **1** admitted, `committed=60`, 1 owner row (A4) |
| Two owners, last unit | first admitted, second `capacity_exceeded`, 1 row (A3) |
| Duplicate key | `duplicate=True`, same reservation, 1 row, `committed=60` (A5) |
| Distinct attempts | 2 claims, 2 reservations, distinct ids (A6) |
| Crash after claim / reserve / intent / transport / settle | stages `linked`, `linked`, `intent`, `intent`, `settled`; capacity never below 60 (A7–A11) |
| Concurrent recovery | first holds, second is a no-op, `committed` unchanged (A12) |
| Delayed settlement | claim stays `reserved`; reconciliation settles it from the owner row (A13b) |
| Released never-dispatched claim | `released`, `committed=0` (A15) |
| Held ambiguous claim | `held`, `committed=60` (A14) |
| Restart with outstanding reservations | worker processes exit and a fresh adapter recovers (A7b) |

Admitted dispatches, claim counts and ledger rows are **counted independently** in each
test; no assertion infers one from an aggregate.

Not covered: the simultaneous UTC hour/day boundary inside the *integrated* path. The
window arithmetic is covered in C9/C10 (`T20`, `T21`, `R`-series) and C11 does not
re-test it, so this is `NOT_TESTED` for C11 rather than inherited as a pass.

## 7. Model-bound qualification

Full detail in [`LERNFARO_MODEL_BOUND_QUALIFICATION.md`](LERNFARO_MODEL_BOUND_QUALIFICATION.md).
Summary:

* `tiktoken` is available **offline** in this environment (`o200k_base`,
  `cl100k_base` both load with no cache download), so a real tokenizer-backed bound
  exists for documented OpenAI model families.
* Qualification is per `(provider, model, protocol)`. A gateway protocol is
  `CONDITIONALLY_ELIGIBLE` even when the encoding is known, because the serialized
  shape the provider receives is chosen by the gateway.
* An unrecognised model returns `UNVERIFIED` and `bound_for()` raises rather than
  falling back to a ratio (Q5).
* The measured finding: for the Persian fixture the Product estimate is **26** tokens
  against **32** actual — an under-count, before framing. English and German
  over-count in this fixture, which is why the estimate looked acceptable.

## 8. Gateway and failover limitations

| Limitation | Consequence |
| --- | --- |
| Gateway may rewrite the request | `CONDITIONALLY_ELIGIBLE`; the encoding count is a lower bound on the gateway's payload, not an upper bound |
| Gateway may retry or fail over internally | one logical dispatch can become two provider calls; the *installation* claim cannot see the second |
| Output cap is a request, not a measurement | `assess_output_cap()` returns `CONDITIONALLY_ELIGIBLE` at best, with `adherence_verified=False` (Q6, Q7) |
| The pinned gateway stack was not restarted in this phase | live chat dispatch/routing through the gateway is **UNVERIFIED** here; nothing in C11 was tested against a running gateway |

That last row is the one that matters for a GO decision: C11 qualifies an encoding, not
a deployment.

## 9. Speech provider usage findings

| Provider | Response | Provider-reported usage? | C11 treatment |
| --- | --- | --- | --- |
| Azure Speech | audio bytes + `x-requestid` | **no** — no usage document in the response | characters are client-known (measured), duration measured from bytes, no receipt claimed |
| Google Gemini TTS | `steps[type=model_output]` audio blocks | **no** in the contract we can verify | `last_usage` keeps `input_tokens_are_estimated: True`; audio tokens are derived from measured duration |

`NarrationResult` has no field in which a provider receipt could arrive (P1), so no
charge is ever labelled provider-confirmed. `tts_audio_seconds` is `measured`,
`tts_audio_tokens` is `derived` (P2), and the 25-tokens-per-second conversion stays a
derivation from a price table, not a provider unit (P3).

**P1 is `NOT_APPLICABLE` for these two providers**: there is no authoritative usage
metadata to parse. That is a finding, not a gap in the test.

## 10. Narration USD budget

Preserved and re-verified (P4): the per-lesson ceiling is checked before dispatch,
raises `budget_unconfigured` when unapproved and `budget_exceeded` when the next
request would cross it, charges only on success, and records `spent_usd`,
`requests`, `characters`. It is not a dimension in the native-unit policy
(`narration_usd` does not exist there), so no token cap is derived from it and no
installation-wide monetary ceiling is claimed (P4c).

The C10 narration accounting suite (`tests/services/narration/test_narration_accounting.py`,
T1–T27) is unchanged and green in the C11 regression; P1–P4 add the boundary claims on
top rather than duplicating it.

## 11. Acceptance matrix

| ID | Case | Verdict | Evidence |
| --- | --- | --- | --- |
| A1 | Isolation from production dispatch | **PASS** | `test_a01*` — no importer, no env/settings read, ticket required |
| A2 | Reservation linked to claim | **PASS** | `test_a02` — link row + `dispatch_state=intent` only after `mark_intent` |
| A3 | Two users, last unit | **PASS** | `test_a03` — second refused, one row |
| A4 | Six-process race | **PASS** | `test_a04` — exactly one complete, `committed=60` |
| A5 | Duplicate claim idempotent | **PASS** | `test_a05` |
| A6 | Distinct dispatches, distinct claims | **PASS** | `test_a06` |
| A7 | Crash after installation claim | **PASS** | `test_a07_to_a11_a_crash_leaves_a_conservative_state[claim]` |
| A8 | Crash after owner reservation | **PASS** | `…[reserve]` |
| A9 | Crash after dispatch intent | **PASS** | `…[intent]` — `held` on recovery |
| A10 | Crash during transport | **PASS** | `…[transport]` |
| A11 | Crash after provider completion | **PASS** | `…[settle]` — claim `settled` |
| A12 | Concurrent recovery | **PASS** | `test_a12` |
| A13 | Sync failure detectable | **PASS** | `test_a13`, `test_a13b` |
| A14 | Unknown delivery retains capacity | **PASS** | `test_a14` |
| A15 | Never-dispatched release | **PASS** | `test_a15`, `test_a16b` |
| A16 | Authority unavailable fails safe | **PASS** | `test_a16` |
| Q1 | Exact tuple qualification | **PASS** | `test_q01*` |
| Q2 | Multilingual estimates | **PASS** | `test_q02*` — Persian under-count measured |
| Q3 | Tool/schema overhead | **PASS** | `test_q03` |
| Q4 | Aliases and mappings | **PASS** | `test_q04` |
| Q5 | Unknown tokenizer unqualified | **PASS** | `test_q05` |
| Q6 | Output cap adherence | **PARTIAL** | `test_q06` — parameter verified, adherence cannot be shown without a paid call |
| Q7 | Ignored cap not qualified | **PARTIAL** | `test_q07` — modelled for an unsettable cap; a provider that ignores a set cap is `UNVERIFIED` |
| Q8 | Gateway failover uncertainty | **PARTIAL** | `test_q08` — recorded as ineligible for a cap; live failover not exercised |
| Q9 | Missing provider usage unknown | **PASS** | `test_q09*` — nothing is `provider_reported` |
| Q10 | No guarantee from fixtures | **PASS** | `test_q10` — `universal=False`, `scope=fixture_set_verified` |
| P1 | TTS usage parsed where supported | **NOT_APPLICABLE** | `test_p01*` — neither provider returns usage; no field exists |
| P2 | Missing usage stays unconfirmed | **PASS** | `test_p02` |
| P3 | Derived units stay estimates | **PASS** | `test_p03` |
| P4 | Narration USD budget preserved | **PASS** | `test_p04*` + narration accounting suite |
| P5 | Chat accounting unchanged | **PASS** | C11 regression of `tests/services/llm` (baseline count + known failures) |
| P6 | Embedding accounting unchanged | **PASS** | same regression (`embedding_*` cases) |
| P7 | Image/video accounting unchanged | **PASS** | same regression + media suite |
| P8 | Shadow policy audit-only | **PASS** | `test_the_integrated_path_leaves_shadow_evaluation_audit_only` — `would_deny` recorded, dispatch allowed |
| P9 | Reconciliation constraints intact | **PASS** | C10 R10 re-run; `sync_status` adds a second, independent comparison |
| P10 | Product checkout and data unchanged | **PASS** | `git status` in the Product: 152 untracked entries, HEAD unchanged |

## 12. Regression

| Scope | Result | Against C10 |
| --- | --- | --- |
| `tests/services/llm` + `tests/services/narration` | **997 passed, 3 failed** | baseline 950 passed / 3 failed, plus exactly the 47 new C11 tests; same three failures (claude_code login copy, two `github_copilot` unavailable-model cases) |
| `tests/services/embedding` + `tests/services/media` + `tests/services/narration` | **243 passed** | no failures |
| `tests/api` | **1223 passed, 23 skipped, 3 failed** (421 s) | identical counts to C10, and the same three tests (`test_real_wheel_http_flow_uses_managed_worker_subprocess`, `test_chat_output_reveal_requires_local_browser`, `test_connect_list_and_disconnect_roundtrip`) reproduce at the C10 parent `10df4802e` in a detached worktree, so they are environmental and pre-existing |
| C11 acceptance suites (with C10's readiness suite) | **78 passed** (A: 23, Q: 16, P: 8, C10 R: 31) | new |

Frontend: **no frontend file was changed in C11** (`git diff --name-only 10df4802e..HEAD`
touches only `deeptutor/services/llm/` and `tests/services/llm/`). TypeScript, ESLint,
build, OpenAPI contracts, i18n and Playwright were therefore not run and are reported as
`NOT_APPLICABLE`, not as passes.

## 13. Remaining hard-enforcement blockers

1. **Installation capacity has no second-party verification.** A gateway that retries
   internally consumes provider units the installation claim never sees.
2. **Input bounds are per-encoding, not per-deployment.** A gateway rewrite or an
   alias that changes the upstream model invalidates the count, and the Product cannot
   currently prove which model served a request.
3. **The production estimator is not a bound.** It under-counts non-Latin scripts
   (measured above). Until `model_bounds` is wired into `reserve()`, any enforced input
   cap would admit requests short.
4. **Output adherence is unverified.** `max_tokens` is a request; no offline test can
   show a provider honoured it.
5. **No provider usage receipt for speech.** Speech caps can only be count/character
   based, and the USD budget stays per lesson.
6. **Cross-database reconciliation is detection, not correction.** `reconcile()` and
   `sync_status()` report divergence; neither repairs it automatically.
7. **Live gateway dispatch was not exercised in C11**, because the pinned get-tok
   stack is not restartable in this environment.

## 14. Acceptance gates

| Gate | Verdict |
| --- | --- |
| A. Repository preserved, checkout untouched | **PASS** |
| B. Authority integrated in the isolated harness | **PASS** |
| C. No false cross-database atomicity claim | **PASS** — five commits, stage evidence, §4 states it plainly |
| D. Crash/retry/recovery conservative | **PASS** at five crash points and concurrent recovery |
| E. Model bounds grounded in provider/protocol evidence | **PARTIAL** — encoding grounded, deployment and adherence not |
| F. Speech usage provenance classified | **PASS** (P1 `NOT_APPLICABLE` is the classification) |
| G. Narration USD budget preserved | **PASS** |
| H. Product features and accounting preserved | **PASS** |
| I. No unexplained regressions | **PASS** for backend; frontend `NOT_APPLICABLE` |
| J. No paid calls, enforcement, licensing, consent, data loss, public activity | **PASS** |

## 15. Proposed C12 scope

C12 should be the smallest phase that converts one dimension from *qualified* to
*enforceable in audit-double-entry*: wire `model_bounds` into the reservation estimate
for the models it qualifies, keep the shadow verdict reading the new bound, and prove
the enforced-mode arithmetic on a fixture set without turning enforcement on. Live
gateway verification belongs in the same phase, because every remaining blocker in §13
is a statement about the deployment rather than about the database.

**C12 GO** for that scope. **Hard quotas remain NO-GO.**
