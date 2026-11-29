# Phase 1J.3-C12 — Qualified token reservation, gateway verification and consolidation preflight

C11 built the measurement and left it unwired, on purpose. C12 wires it into the one
place reservations are actually made, and then answers the question that decides
whether any of it matters: **does the Product's canonical path now reserve a figure
that a tokenizer produced, and is that figure still honestly described as an estimate
rather than a bill?**

It does, and it is. The seam is one function — `bound_for_request` — so the change is
small where it counts and the labelling is where the care went.

Real get-tok execution is **BLOCKED**: the Docker engine is not running on this host, so
the pinned image cannot be inspected or started. That is reported as such, not replaced
by a direct call to a fake provider.

---

## 1. Baseline and commits

| Item | Value |
| --- | --- |
| Integration worktree | `D:\AI\integration\lernfaro` |
| Branch | `product/lernfaro-consolidated-j3c` |
| Git common directory | `D:/Project/DeepTutor-Product/.git` |
| Starting HEAD | `690cb31d5b7b780da1421e3e0159ee22e5e5429b` (C11 final) |
| Original Product checkout | `0f4e2629ef6a5600548ffdd2001b68661b965ee2`, 152 untracked entries, untouched |
| Worktree at start | clean; C11 an ancestor of HEAD |

## 2. Token measurement semantics

`deeptutor/services/llm/token_measurement.py` separates four things that were previously
one number:

| Provenance | Meaning | Confidence |
| --- | --- | --- |
| `exact_local_tokenization` | the serialization this process built, counted with the model's encoding, covering every component the seam could see | `exact_local` |
| `exact_local_tokenization_partial` | counted, but a component was unseen or a gateway mapping changed the model | `exact_local` |
| `estimated_char_ratio` | no tokenizer applies; the historical `chars / 3.5` ratio | `estimated` |
| `unverified_unknown` | nothing usable to count | `unknown` |

`TokenMeasurement.provider_confirmed` is a property that returns `False` and has no setter.
There is no code path that can produce a pre-dispatch measurement claiming to be a provider
figure, which is the whole point of typing it.

The reservation takes `max(ratio, exact)`. Both directions matter:

* taking the **larger** means C12 can never reserve less than C11 did, so no request that
  used to be admitted becomes refused by this change;
* it also means the Persian under-count (ratio 41 < exact 43) and the invisible tool
  schemas (ratio 28 < exact 74) can no longer reach the reservation.

## 3. Tokenizers actually used

`tiktoken` is present and both encodings load **offline** (no cache download), so the
counts are real tokenizer output:

| Model family | Encoding |
| --- | --- |
| `gpt-4o*`, `gpt-4.1*`, `gpt-4.5*`, `gpt-5*`, `o1/o3/o4*` | `o200k_base` |
| `text-embedding-3*`, `text-embedding-ada*`, `gpt-3.5*`, `gpt-4` | `cl100k_base` |
| anything else | none → `UNVERIFIED` |

No model is qualified because a sibling is: each name resolves its own encoding, and an
unknown name resolves to `None`.

## 4. Where the measurement enters

```
CallMeasurement (metrics.py)
  -> admit_dispatch(tools=..., response_format=..., resolved_model=...)
    -> bound_for_request(model=..., provider=..., tools=..., response_format=...)
      -> token_measurement.measure_input(...)
        -> reservations.reserve(request)          [unchanged]
```

* **One seam, not two.** `bound_for_request` is the only place a reservation's input
  figure is computed, so there is no second estimation path to drift.
* **Components.** `CallMeasurement` now accepts `tools` and `response_format`, and both
  instrumentation seams (`measure_provider_call` for native providers, `instrument_client`
  for the raw OpenAI-compatible client the Agent Loop builds) pass them from the provider
  kwargs. Tool schemas stop being invisible on the agent path as a result.
* **Persistence without a schema change.** The measurement is written into the existing
  `ai_reservations.detail_json` under `estimate`, beside the existing `admission` key. No
  column, migration or frontend contract changed.
* **Nothing else moved.** `mark_dispatch_intent` still precedes the transport, settlement
  still reads provider usage where it exists, and unknown usage still settles
  conservatively.

### The audit record now looks like this

```json
{"admission": "audit_only",
 "estimate": {"requested_model": "gpt-4o-mini", "resolved_model": "gpt-4o-mini",
              "provider": "openai", "protocol": "openai_chat", "encoding": "o200k_base",
              "qualification": "QUALIFIED", "ratio_estimate": 41,
              "exact_local_tokens": 59, "reserved_input_tokens": 59,
              "provenance": "exact_local_tokenization", "confidence": "exact_local",
              "components_measured": ["messages", "tool_schemas"],
              "components_omitted": [], "provider_confirmed": false}}
```

## 5. Gateway alias and failover handling

| Situation | Handling |
| --- | --- |
| Requested model resolves to a different model through a gateway mapping | `resolved_model` is recorded, `gateway_mapping_changed_model: true`, and the provenance downgrades from exact to partial — the encoding described the requested name |
| Gateway protocol in general | `CONDITIONALLY_ELIGIBLE`: the count is a lower bound on what the provider receives |
| Possible internal failover between models | unverified; no strict upper bound is claimed, and no attempt is made to infer the upstream model from the alias name |
| Provider-reported model | recorded at settlement from the response, never inferred |

The rule the code follows: an alias changing the model **invalidates the strict
qualification**, and the measurement says so in the record rather than dropping a
confident-looking number.

## 6. Real get-tok verification — BLOCKED

Preflight performed, in this order:

| Check | Result |
| --- | --- |
| Docker CLI | present, `Docker version 29.8.0, build 88096ef` |
| Docker engine | **unavailable**: `failed to connect to the docker API at npipe:////./pipe/dockerDesktopLinuxEngine … The system cannot find the file specified` |
| Contexts | `default` and `desktop-linux` (active); neither reachable without the engine |
| WSL | the `docker-desktop` distro exists, so the harness is recoverable once Docker Desktop is running |
| Pinned image `lernfaro-gettok:30a9779` | **cannot be inspected** — it lives in that engine, and `docker images` needs the daemon |
| Compose harness, fake upstream fixture, ports | not exercised; they cannot be verified without the engine |

Diagnosis: the failure is host/environment-specific (Docker Desktop is not running), not a
missing image or a broken harness. Recovery is one action — start Docker Desktop — which
C12 leaves to the operator rather than launching a desktop application on the user's
machine.

Consequences, stated plainly:

* **G1 (real Product → get-tok → fake upstream) is BLOCKED.** No live gateway request was
  made, so nothing here qualifies the gateway for a real deployment.
* The gateway-facing claims in this document are about *plumbing and labelling*, not about
  a running route.
* Deterministic offline transport coverage carries the certification burden instead:
  `test_r02_dispatch_intent_precedes_the_transport` proves the ordering against a fake
  transport, and the C5/C9/C10 suites cover settlement semantics.

## 7. Provider usage reconciliation

For every reservation, three figures now exist and stay apart:

| Figure | Source | Where it lives |
| --- | --- | --- |
| `ratio_estimate` | `chars / 3.5` | `detail_json.estimate` |
| `exact_local_tokens` / `reserved_input_tokens` | this process's tokenizer | `detail_json.estimate`, `reserved_input_tokens` |
| `reported_input_tokens` / `settled_tokens` | the provider, or nothing | reservation row after settlement |

`test_r03` settles a provider-reported 120 input / 40 output and asserts
`usage_source=provider_reported`, `estimated=0`; `test_r04` settles with no usage and
asserts `usage_source=estimated`, `estimated=1`, `settled_tokens == reserved_tokens`. A
provider figure **above** the local estimate is not rewritten: settlement stores what the
provider said, and the estimate stays in the audit detail, which is where a discrepancy
should be visible.

No fake upstream figure is described as a commercial billing validation anywhere in this
document or the code.

## 8. Product workflow coverage

No Product workflow changed behaviour, and none was modified to suit accounting. The
relevant registration points are unchanged: every token-consuming turn goes through
`CallMeasurement`, which is the seam that now measures. Course Factory, Practice Authoring,
Guided Practice and the Agent Loop are covered by their own suites in the regression below;
C12 changed neither their prompts nor their grading.

Embeddings keep their own path: `embedding/accounting.py` calls `reserve` directly with its
own request, and `token_measurement.measure_embedding_input` exists for that shape (no chat
framing). It is **not** wired into the embedding path in C12 — the embedding reserve builds
its own bound — so embedding accounting is unchanged. That is a deliberate scope
boundary, recorded here rather than implied.

## 9. Acceptance matrix

### Token estimation and model identity

| ID | Case | Verdict | Evidence |
| --- | --- | --- | --- |
| T1 | Exact local string tokenization | **PASS** | `test_t01` — reproducible, equals `model_bounds.bound_for`, `provider_confirmed=False` |
| T2 | Persian exposes the old undercount | **PASS** | `test_t02` — ratio < exact; reservation takes the max |
| T3 | German/English coverage | **PASS** | `test_t03` |
| T4 | Tool-schema overhead | **PASS** | `test_t04` — counted when the seam has them; a blind seam is `partial` with `tool_schemas` omitted |
| T5 | Structured-output schema | **PASS** | `test_t05` |
| T6 | Unknown tokenizer classification | **PASS** | `test_t06` — `UNVERIFIED`, ratio reserved, never zero |
| T7 | Alias change invalidates strictness | **PASS** | `test_t07` — provenance downgrades to partial, `encoding_valid_for` recorded |
| T8 | Gateway failover ambiguity visible | **PASS** | `test_t08` — `CONDITIONALLY_ELIGIBLE` |
| T9 | Embedding protocol | **PASS** | `test_t09` — `openai_embeddings`, no framing |
| T10 | No estimate mislabelled confirmed | **PASS** | `test_t10` |

### Reservation and runtime

| ID | Case | Verdict | Evidence |
| --- | --- | --- | --- |
| R1 | Measurement reaches the canonical reservation | **PASS** | `test_r01`, `test_r01b` — `detail_json.estimate` present; unqualified model reserves the ratio |
| R2 | Intent precedes transport | **PASS** | `test_r02` — a failed intent mark sends nothing; row stays `not_attempted` |
| R3 | Provider-reported settlement | **PASS** | `test_r03` |
| R4 | Missing usage conservative | **PASS** | `test_r04` |
| R5 | Timeout does not fabricate zero | **PASS** | `test_r05` |
| R6 | Cancellation classified | **PASS** | `test_r06` |
| R7 | Duplicate idempotent | **PASS** | `test_r07` |
| R8 | Concurrent reservations consistent | **PASS** | `test_r08` — 8 threads, 8 rows |
| R9 | Per-user ledger authoritative | **PASS** | `test_r09` — measurement writes no consumption |
| R10 | Installation harness isolated | **PASS** | `test_r10` — no importer; policy stays `audit_only` |

### Gateway and Product

| ID | Case | Verdict | Evidence |
| --- | --- | --- | --- |
| G1 | Real Product → get-tok path | **BLOCKED** | Docker engine unavailable (§6); no live gateway request was made |
| G2 | Correct gateway model mapping | **PASS** | `test_g02` — requested and resolved models both recorded |
| G3 | Native learner ownership | **PASS** | `test_g03` — owner from server state, not the request |
| G4 | No unsafe provider retry | **PASS** | `test_g04` — a retry is a new reservation with its own attempt index |
| G5 | Course Factory functional | **PASS** | regression: `tests/api` (course-factory routes) — unchanged in C12 |
| G6 | Agent Loop functional | **PASS** | regression: `tests/services/llm` + `tests/api` |
| G7 | Dashboard provenance accurate | **PASS** | `test_g07` + live Playwright B-series (19/19) |
| G8 | Shadow quota non-blocking | **PASS** | `test_g08` — `would_deny` recorded, dispatch allowed |
| G9 | Unknown model gains no eligibility | **PASS** | `test_g09` |
| G10 | No production hard-quota activation | **PASS** | `test_g10` — an `enforced` env var is ignored; policy stays `audit_only` |

## 10. Regression and browser

| Scope | Result | Against C11 |
| --- | --- | --- |
| C12 acceptance suite | **28 passed** | new |
| `tests/services/llm` + `narration` | **1025 passed, 3 failed** | C11 997/3 plus the 28 new tests; identical three failures (claude_code login copy, two `github_copilot`) |
| `tests/services/embedding` + `media` + `narration` | **242 passed, 1 failed** | the failure is `test_embedding_client_overlaps_calls_when_batch_delay_is_zero`, which **fails standalone at the C11 parent `690cb31d5` too** (2/2) and passes inside its own file — a pre-existing order-dependent timing test, not a C12 regression |
| `tests/api` | **1223 passed, 23 skipped, 3 failed** (629 s) | identical to C11, and the same three tests (`test_real_wheel_http_flow_uses_managed_worker_subprocess`, `test_chat_output_reveal_requires_local_browser`, `test_connect_list_and_disconnect_roundtrip`) reproduce at the C11 parent — environmental, pre-existing |
| TypeScript typecheck | **pass** (`typecheck=0`) | unchanged |
| ESLint | **0 errors**, 56 warnings | unchanged |
| OpenAPI contracts | **pass** (`contracts=0`) | no schema change |
| Production build | existing build reused; no frontend file changed | — |
| Live Playwright (`ai-usage.live.ts`) | **19/19 passed** (1.3 min) | matches the C10 baseline count, on the C12 backend |

Localisation parity was not re-run: no locale bundle changed in C12.

## 11. Remaining hard-enforcement blockers

1. **Gateway execution is unverified.** Every remaining routing claim needs a running
   engine; G1 is blocked, not passed.
2. **Provider adherence to output caps is unverified** (C11 Q6–Q8) — unchanged.
3. **Encodings are documented, not provider-confirmed.** One provider-reported prompt count
   per tuple would settle it; that needs a paid call.
4. **The embedding path does not use the measurement.** It has its own bound; wiring it is
   a separate change with its own reconciliation.
5. **Cross-database installation enforcement is still test-only** (C11), and C12 does not
   broaden it.
6. **Failover can double-count at the provider** without the installation claim seeing it.
7. **No speech usage receipt exists** (C11 P1).

None of these is a tokenizer problem. They are all statements about a deployment the host
cannot currently run.

## 12. Consolidation preflight (read-only)

| Check | Result |
| --- | --- |
| Shared ancestry | C11 `690cb31d5` is an ancestor of C12 HEAD; all phase commits reachable (`git merge-base --is-ancestor`) |
| Integration worktree | clean before each commit; final state clean |
| Product tracked changes | none: Product HEAD is still `0f4e2629e` |
| Product untracked inventory | 152 entries, unchanged, listed by `git status --porcelain` |
| Ignored/user data | untouched; C12 wrote only under `D:\AI\tmp` and `evidence/c12` |
| Worktree registrations | Product, the integration worktree, and seven `prunable` entries from other tools (left alone) |
| Path collisions | to be enumerated at transfer time with `git diff --name-only 0f4e2629e..HEAD` cross-checked against the untracked list; C12 adds no new top-level path |
| Migrations | none required: C12 added no table and no column (`detail_json` was already there) |
| Preserved features | setup, licensing, learning, users, localisations unchanged — see `LERNFARO_PRODUCT_CONSOLIDATION_READINESS.md` |
| Rollback | tag + working-tree copy, fast-forward-only advance, `git reset --hard` back to the tag as the *last resort* recovery path, never as the mechanism |

`git reset --hard` is explicitly **not** the migration mechanism. The advancement procedure
in the readiness document uses a backup-verified fast-forward and collision checks; the
transition is not executed in C12.

## 13. C13 GO/NO-GO

**GO** for one bounded phase that starts Docker Desktop (an operator action), runs the
pinned `lernfaro-gettok:30a9779` harness, and executes the live Product → gateway → fake
upstream route including a Persian request and a tool-schema request — the one acceptance
gate this phase could not reach.

**NO-GO** for production hard quotas. The installer's own evidence says so: no provider has
confirmed a token count, no gateway has been observed honouring a cap, and the installation
authority is still test-only.

## 14. Smallest justified next phase

C13: live gateway execution of the route C12 could not run, plus the same
reconciliation readout against provider-reported numbers. One environment action, one
route, no new product surface and no enforcement change.
