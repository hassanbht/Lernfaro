# Phase 1J.3-C4 — Product AI accounting, reporting and reconciliation

Ports the proven J3A/J3B/J3C accounting backend into the Product-owned
consolidation branch. No dashboards (that is C5), no licensing, no payments, no
hard quotas enabled by default.

## 1. Verified starting state

| Item | Value |
| --- | --- |
| Original Product checkout | `D:\Project\DeepTutor-Product` @ `0f4e2629ef6a5600548ffdd2001b68661b965ee2` (unchanged, 152 pre-existing untracked entries) |
| Integration worktree | `D:\AI\integration\lernfaro` (Product-owned common dir) |
| Branch | `product/lernfaro-consolidated-j3c` |
| C3R1 final HEAD | `77dc76875aa4d31c12053cb229cc9629c610d27e` |
| Lead-in reference | `on-deck head` |
| Source references | J3A `182d4241`, J3B `97a90ce8`, J3C `9564254c`, J3C final state `6b0058c3` (all in the same Git store) |

The worktree was reused; no new worktree or phase folder was created.

## 2. Source → destination mapping

| Reference (J3A/J3B/J3C) | Product destination | Change |
| --- | --- | --- |
| `services/llm/reservations.py` | `deeptutor/services/llm/reservations.py` | Ported; owner/ledger/installation seams adapted |
| `services/llm/usage_reporting.py` | `deeptutor/services/llm/usage_reporting.py` | Ported; ledger discovery via Product's own layout |
| `services/llm/reconciliation.py` | `deeptutor/services/llm/reconciliation.py` | Ported unchanged in behaviour |
| `api/routers/ai_usage.py` | `deeptutor/api/routers/ai_usage.py` | Ported; Product `require_auth`/`require_admin` |
| `services/llm/model_capabilities.py` | *(not ported)* | Deliberately out of scope; see §15 |
| `web/features/usage/*` | *(not ported)* | Reserved for C5 |
| — | `deeptutor/services/llm/metrics.py` | **The integration seam**: reserve → dispatch intent → settle |
| — | `deeptutor/services/llm/usage_ledger.py` | `LEDGER_FILENAME`, `reservation_id` correlation column |
| — | `deeptutor/services/llm/provider_core/base.py` | Attempt index, gateway type, `AdmissionDenied` propagation |
| — | `deeptutor/runtime/agentic/client.py` | Gateway type on the agent-loop client |
| — | `deeptutor/api/main.py` | Mounts both routers |
| — | `deeptutor/api/router_index.json` | Regenerated (844 routes) |

## 3. Product identity mapping

Product already had the two things the reference assumed:

* **Per-owner ledger.** `usage_ledger.ledger_path()` is
  `get_owner_path_service().get_user_root() / "usage.sqlite3"`, i.e.
  `data/user/usage.sqlite3` for the admin scope and
  `data/users/<uid>/user/usage.sqlite3` per learner. J3A's "per-owner SQLite"
  layout is therefore **the existing Product layout**, not a new one.
* **Request-scoped identity.** `multi_user.paths.current_owner_id()` derives the
  owner from the authenticated request context (`require_auth` →
  `set_current_user`). There is no process-global "current user".

Adaptations made, all at the seam:

1. `reservations._owner()` calls `current_owner_id()`. A `MissingIdentityError`
   is classified explicitly as `UNOWNED_OWNER = "unowned"` — never as the last
   logged-in user — and logged at debug level.
2. `reservations._ledger_path()` falls back to the *deployment* ledger for an
   unowned operation, so consumption is still recorded exactly once instead of
   being dropped or misattributed.
3. `reservations._installation_scope()` reads Product's own
   `deeptutor/license/installation.py` **read-only** (no id is generated), and
   labels an unregistered installation `unregistered`.
4. `reservations._settings_path()` resolves the **installation's** settings
   directory (`get_admin_path_service()`), not the caller's. Policy is one
   decision for the deployment; a per-user file would let one account's
   configuration decide another account's capacity, and would make
   `save_policy`/`load_policy` disagree whenever they ran in different scopes.

### 3.1 Invocation boundary trace

Traced before porting, in this order, to find where an authenticated owner is
available:

| # | Boundary | Where it lives | Owner available? |
| --- | --- | --- | --- |
| 1 | Login / current-user resolution | `require_auth` → `set_current_user` (contextvar) | yes, request-scoped |
| 2 | Admin vs learner identity | `LOCAL_ADMIN_ID`, `require_admin` | yes |
| 3 | Workspace ownership / authorization | `multi_user` workspace service | yes, workspace id on the request |
| 4 | Course Factory API | `api/routers/course_factory.py` → `learning/course_factory` | yes (request) |
| 5 | Practice Authoring API | `api/routers/...` → `learning/question_drafting` | yes (request) |
| 6 | Native learner Agent Loop | `agents/loop/pipeline.py` | yes, inherited from the turn |
| 7 | Provider factory / direct completion | `services/llm/factory.py` | inherited only — the factory is context-free |
| 8 | Externally billable dispatch | `provider.chat_with_retry` / `client.chat.completions.create` | inherited only |
| 9 | Existing measurement lifecycle | `metrics.CallMeasurement` | inherited only |
| 10 | Gateway terminal usage | completion response / receipts | correlates to the attempt |

The important finding is rows 7–9: by the time a call reaches the factory there
is **no** identity argument on the call path, and adding one would have changed
signatures across every caller. The contextvar set at row 1 is therefore read at
row 9 instead of threaded through rows 7–8, which is why the seam is
`CallMeasurement` rather than the factory.

### 3.2 Canonical invocation context

The context is assembled at `CallMeasurement.begin_dispatch()` and is what a
reservation row records:

| Field | Source | Absent when |
| --- | --- | --- |
| installation scope | `license/installation.py` (read-only) | unregistered ⇒ `unregistered` |
| authenticated owner id | `current_owner_id()` | no request context ⇒ `unowned` |
| workspace id | request scope, when bound | background / no workspace |
| parent operation / turn id | caller-supplied `parent_id` | direct call ⇒ synthetic |
| logical invocation id | generated per `CallMeasurement` | never absent |
| dispatch attempt id | `attempt_index` from the wrapper | single-attempt direct calls |
| provider / model | frozen before dispatch | never absent |
| gateway config snapshot | `gateway_type` + policy at admission | direct providers ⇒ `direct` |
| learning capability | caller-supplied `capability` | unknown ⇒ `unspecified` |
| accounting mode | `audit_only` (default) or `enforced` | never absent |

Nothing here is derived from a client-supplied user id, and no module-level
mutable current-user variable exists — the owner comes from the request
contextvar and is frozen into the row at admission time.

## 4. Canonical per-dispatch accounting boundary

Product has two approved dispatch families:

1. **Native provider** — `LLMProvider._call_with_retry` →
   `measure_provider_call`.
2. **Agent loop** — `agentic.client.build_openai_client` →
   `instrument_client` → the raw OpenAI-compatible client.

Both already funnel through **one** object: `metrics.CallMeasurement`. It is
constructed immediately before the transport call and finished immediately
after, so it is the smallest shared boundary that covers both families.
Hooking `factory.complete()` would have missed the agent loop entirely.

Lifecycle, in `CallMeasurement`:

```
__init__  → admit_dispatch(...)          # reserve, before the transport
require_admission()                      # raise AdmissionDenied if refused
begin_dispatch()  → mark_dispatched(...) # durable dispatch-intent transition
... transport call ...
finish()  → record_call(reservation_id)  # measurement + correlation
          → settle_dispatch(status)      # exactly-once settlement
```

A nested meter is disabled by `measurement_active`, which is what prevents one
dispatch from producing two reservations. `require_admission`/`begin_dispatch`
run before `measurement_active` is set, so they execute exactly once.

`admit_dispatch` is the shared admission service both families call; there is no
duplicate reservation path.

### Dispatch states

| State | How it is reached |
| --- | --- |
| reserved but not dispatched | `admit_dispatch` succeeded, `dispatch_proven = 0` |
| dispatch attempted, delivery uncertain | `dispatch_proven = 1`, no settlement (crash) |
| completed | `settle(status="completed")` with reported usage |
| completed, unmeasured | `settle(status="completed")`, no usage → `estimated` |
| failed before dispatch | transport raised before sending → `released` |
| failed after dispatch / cancelled / timed out / ambiguous | conservative hold at the full reservation |

## 5. SQLite schema and migration

Two tables (plus an append-only audit table) are added to the **existing**
per-owner `usage.sqlite3`. There is no second billing database.

`ai_reservations` — one row per dispatch, `reservation_id` primary key, unique
`idempotency_key` index, state/created indexes.

`ai_reconciliation_audit` — one row per operator decision; `BEFORE UPDATE` and
`BEFORE DELETE` triggers abort at the SQLite level, and there is a unique
idempotency index.

`llm_calls` gains a **nullable `reservation_id`** (migration is an in-place
`ALTER TABLE` guarded by `PRAGMA table_info`), so a measured call is traceable to
the reservation that admitted it. Inserts now name their columns rather than
relying on positional order.

Pragmas: `journal_mode=WAL`, `busy_timeout=15000`, `isolation_level=None` with
explicit `BEGIN IMMEDIATE` for every admission, settlement and reconciliation.

## 6. Reservation state machine

```
reserved ──settle(completed)──────────────→ settled
         ──settle(failed_before_dispatch)─→ released
         ──settle(cancelled|timed_out|
                   failed_after_dispatch|
                   ambiguous)─────────────→ held_conservative
         ──recover_stale(dispatched)──────→ held_conservative (status=ambiguous)
         ──recover_stale(not dispatched)──→ released
held_conservative ──mark_reviewed_hold_retained─→ held_conservative (unchanged charge)
reserved          ──release_proven_non_dispatched─→ released
```

`reserved` is the only non-terminal state. Every transition is guarded by
`WHERE reservation_state = 'reserved'`, so two workers race to exactly one
transition.

## 7. Settlement behaviour

| Terminal status | Charge | `usage_source` | `usage_confidence` |
| --- | --- | --- | --- |
| `completed` + reported usage | reported total | `provider_reported` | `reported` |
| `completed`, no usage | full reservation | `estimated` | `estimated` |
| `failed_before_dispatch` | 0 | `not_dispatched` | `absent` |
| `cancelled` / `timed_out` / `failed_after_dispatch` / `ambiguous` | full reservation | `reserved_conservative` | `unknown` |
| `reconciled` | reported, else reservation | `reconciled` | `reconciled` |

Unknown is never free, and no output usage is invented for a cancelled or
timed-out request: `reported_*` stay `NULL` and `estimated = 1` marks the charge
as the application's own bound. (The reference left `estimated = 0` here while
`recover_stale` set `1`; C4 makes both say `estimated`, so a held row can never
be mistaken for a measurement.)

## 8. Usage-reporting API contracts

Learner (`/api/ai/usage`, mounted with `Depends(require_auth)`):

* `GET /me`
* `GET /me/requests`

Administrator (`/api/admin/ai/usage`, mounted with `Depends(require_admin)`, and
each handler re-asserts it):

* `GET /summary`, `/users`, `/capabilities`, `/models`
* `GET /requests`, `/diagnostics`
* `GET /reconciliation`, `GET /reconciliation/{id}`, `POST /reconciliation/{id}`

Reporting opens SQLite `mode=ro` only: it cannot create a file, take a write
lock, release a reservation or re-settle a row. Windows are half-open UTC
intervals bucketed by `created_at` (dispatch time); `settled_at` is a separate
diagnostic block and never contributes to consumption.

Categories are returned separately — `confirmed`, `estimated`,
`held_conservative`, `outstanding_reserved`, `released` — each with its own
request count. No response sums them into a spending total. A learner response
never contains `by_user` or any account id.

## 9. Reconciliation and audit

Only two actions exist: `mark_reviewed_hold_retained` (records a decision, moves
no capacity) and `release_proven_non_dispatched` (requires
`reservation_state='reserved'`, `dispatch_proven=0`, `settled_at IS NULL`,
`reported_total_tokens IS NULL`). Age is never evidence. Each decision writes an
immutable audit row in the same transaction and is replay-safe by
`idempotency_key`. There is no token editing and no bulk release.

## 10. Dispatch path coverage

Each entry point below was located by grep in this tree, not assumed. `seam A`
is the native provider family (`factory.complete_with_config` →
`_complete_with_resolved_config` → `provider.chat_with_retry` →
`measure_provider_call`); `seam B` is the agent-loop family
(`build_openai_client` → `instrument_client`).

| Path | Dispatch entry point | Seam | Owner | Verified by |
| --- | --- | --- | --- | --- |
| Course Factory | `learning/course_factory/generator.py:268` `complete_with_config` | A | request identity | E1 end-to-end |
| Question drafting / practice draft | `learning/question_drafting.py:368` `complete_with_config` | A | request identity | code trace + A-family tests |
| Audio overview | `capabilities/audio_overview/pipeline.py:371` `complete_with_config` | A | request identity | code trace |
| Native learner Agent Loop | `agents/loop/pipeline.py:1921` `build_openai_client` | B | request identity | E2 end-to-end |
| Tool-assisted loop continuations | same client, one `create` per round ⇒ one reservation per dispatch | B | request identity | E2 (2 reservations for 2 dispatches) |
| Question generation | `agents/question/pipeline.py:491` `build_openai_client` | B | request identity | code trace |
| Deep research | `agents/research/pipeline.py:2257` `build_openai_client` | B | request identity | code trace |
| Explore-context | `capabilities/explore_context/explorer.py:259` `build_openai_client` | B | request identity | code trace |
| RAG page-index reasoning | `services/rag/pipelines/pageindex/reasoning.py:187` `build_openai_client` | B | request identity | code trace |
| Search providers (doubao / perplexity) | `CallMeasurement` used directly | — | request identity | code trace |

Two paths in an earlier draft of this table were **wrong** and are corrected here:

* **Adaptive Learning** is not an LLM dispatch site. `learning/adaptive.py`
  contains no provider client; advice is derived from the learner's own mastery
  evidence. Nothing to account for.
* **Guided Practice** has no dispatch of its own — it runs through the chat loop
  under the `mastery_paths` capability, i.e. seam B above.

The provider classes `provider_core/openai_compat_provider.py:348` and
`azure_openai_provider.py:105` construct `AsyncOpenAI` directly, but they *are*
the measured provider: their calls go through `_call_with_retry` →
`measure_provider_call`. Constructing a client there is the reviewed pattern,
not a bypass.

### Uncovered billable surface — embeddings

`services/embedding/adapters/openai_sdk.py:47` constructs `AsyncOpenAI` directly
and calls the embeddings endpoint. It does **not** pass through
`CallMeasurement`, so **embedding tokens are not reserved or recorded by this
subsystem**. This is a genuine gap, not a documentation oversight: the
reservation envelope is defined over chat-completion input/output tokens and has
no notion of embedding batches. It is left uncovered deliberately rather than
fitted with a fabricated envelope, and it is one of the reasons hard enforcement
stays NO-GO. Recorded in §15.8.

No image or video generation SDK call site exists in this tree (`imagegen` /
`videogen` tools carry no direct provider client).

`evidence/c4_e2e.py::E10` is a static guard: every approved wrapper
(`measure_provider_call` in `provider_core/base.py` and
`typescript_provider.py`, `instrument_client` in `agentic/client.py`) must still
reference the seam, and `metrics.py` must still admit, mark and settle. It is a
guard against silent removal, **not** runtime proof — the runtime proof is
E1–E9.

## 11. Real get-tok results (E1–E10)

Pinned stack `lernfaro-gettok:30a9779` (`30a97798…`), gateway
`http://127.0.0.1:18080/v1`, deterministic fake upstream. Isolated home
`evidence/c4/home`; all token values synthetic.

| Case | Result |
| --- | --- |
| E1 completed operation | **PASS** — authenticated Course Factory outline succeeded; 1 gateway receipt; 1 reservation, `settled`/`completed`/`reported`, 18 reported tokens, `dispatch_proven=1`, owner `local-admin`; `GET /api/ai/usage/me` and the admin summary both show 1 confirmed |
| E2 multi-invocation agent loop | **PASS** — 2 provider dispatches → 2 distinct reservation ids, both `settled`, `gateway_type=gateway`, both attributed to the learner |
| E3/E4 cancellation & timeout | **PASS** — dispatch exceeded its bounded deadline; 1 reservation `held_conservative`, `failed_after_dispatch`, `settled_tokens=76` (= reservation), `reported_total_tokens=NULL`, `reserved_conservative` |
| E5 admission denial | **PASS** — enforced limit; `AdmissionDenied(capacity_exceeded, ai_capacity_denied)`; 0 reservations created, 0 active, **0 upstream receipts** |
| E6 concurrent requests | **PASS** — 8 simultaneous admissions, limit 100, 70-token claims → exactly 1 admitted, 7 denied, 70 tokens reserved |
| E7 cross-user privacy | **PASS** — admin `/me` 200 (1 confirmed), learner `/me` 200 (0 confirmed), learner on admin endpoint **403**, no `by_user` in the learner body, separate ledger files, zero overlap of reservation ids |
| E8 administrator reconciliation | **PASS** — release 200/`applied`, replay 200/`duplicate` with `applied=false`, dispatched row refused **409** with only `mark_reviewed_hold_retained` allowed |
| E9 restart and recovery | **PASS** — stale dispatched row → `held_conservative`/`ambiguous` at its full 50-token reservation; second recovery pass examined 0; a late settle was refused (`False`) |
| E10 no direct bypass | **PASS** — all approved wrappers still pass through the accounting seam |

Evidence: `evidence/c4-e2e.json`, harness `evidence/c4_e2e.py`.

## 12. Cross-user authorization evidence

* Learner endpoints derive the owner from `current_owner_id()`; there is no
  account parameter to supply. `history()` additionally filters rows by that same
  id, so even a widened query cannot cross accounts.
* `tests/api/test_ai_usage_api.py` covers: learner sees only own consumption,
  no account ids in a learner response, learner 403 on all seven admin routes
  (including the reconciliation POST), admin sees both owners, reporting creates
  no ledger file, reconciliation replay is idempotent.
* E7 proves the same at the HTTP level with real signed tokens and real accounts.

## 13. Crash recovery and concurrency evidence

* `recover_stale` transitions only `WHERE reservation_state='reserved'`; a
  dispatched row becomes `ambiguous` at its full charge, an undispatched row is
  released. Two racing workers produce one transition (E9, and
  `test_two_recovery_workers_produce_one_transition`).
* Admission serialises on `BEGIN IMMEDIATE` at the SQLite level, not on an
  asyncio lock: E6 runs 8 **threads** against a 100-token limit and admits
  exactly one 70-token claim.
* Settlement is guarded by `WHERE reservation_state='reserved'`, so a late
  duplicate terminal event returns `False` and cannot re-charge (E9,
  `test_settlement_is_idempotent`).

## 14. Regression counts

All runs use `PYTHONPATH` pinned to the worktree, and the interpreter of the
Product venv, so `deeptutor` imports from `D:\AI\integration\lernfaro`.

| Command | Result |
| --- | --- |
| `pytest tests/services/llm tests/api/test_auth_contextvar.py tests/api/test_canonical_route_surface.py` | **818 passed, 3 failed** |
| `pytest tests/services/llm/test_reservations.py` | **28 passed** |
| `pytest tests/api/test_ai_usage_api.py` | **6 passed** |
| `pytest tests/app tests/runtime` (worktree) | 323 passed, 31 skipped, **13 failed** |
| `pytest tests/app tests/runtime` (untouched Product checkout, same command) | 289 passed, 31 skipped, **47 failed** |
| failures present in the worktree but **not** in the Product checkout | **0** |
| `ruff check` (every touched file) | clean |
| `npm run contracts:check` (`web/`) | pass — no generated client changed |

The 3 failures in the first row are the C3R1 pre-existing ones
(`test_claude_code_provider::test_missing_login_is_reported_as_error_response`,
`test_github_copilot_provider::test_unavailable_model_does_not_send_inference`
×2) and were reproduced on the untouched checkout.

The 13 in `tests/app` + `tests/runtime` are turn-recovery and process-signal
tests; the untouched Product checkout fails **47** of the same two directories,
so the branch is strictly better there and adds no new failure — the set
difference is empty. They are unrelated to accounting.

**Not established:** a single whole-`tests/` run. It was started
(`evidence/c4-regression.log`) and reached 99% but never terminated, hanging on a
test that needs external resources; it was stopped rather than left running. No
whole-suite count is claimed, and the C3R1 counts are not reused.

One **pre-existing** lint finding lives in
`deeptutor/services/llm/factory.py` (unused `map_error` import). It is present
in the untouched Product checkout and the file is untouched by C4, so it is
reported rather than fixed to keep this phase's diff scoped.

No frontend source changed (`git status --porcelain -- web` is empty), so
frontend typecheck/lint/build are not required by §14; `contracts:check` still
ran, because the route surface changed.

## 15. Known limitations

1. **Input tokens are an estimate.** There is no trustworthy model-specific
   tokenizer, so a reservation's input side is approximated. Capacity is never
   described as an exact spending ceiling: a provider that ignores `max_tokens`,
   or a gateway that maps to a larger model, can exceed the reservation.
2. **Hard quotas stay unsupported for unbounded models.** Enforced mode refuses
   a request whose output cap cannot be proven (`unbounded_output_cap`); that is
   deliberate, not a gap to paper over.
3. **Gateway failover is opaque.** A get-tok completion id proves the gateway
   handled the request, not that one downstream provider attempt served it. Late
   receipt correlation beyond the reservation row is therefore not implemented,
   and ambiguous rows remain conservatively held.
4. **Crash between dispatch and `mark_dispatched`.** The DB write happens just
   before the transport; if the process dies inside that window the row is
   `dispatch_proven=0` and recovery will release it. The local flag is set first
   so settlement in-process still treats it as conservative, but the crash window
   itself is a documented, narrow under-charge.
5. **SQLite over network shares is untested.** WAL + `BEGIN IMMEDIATE` is
   verified on local disk only; no claim is made for SMB/NFS locking.
6. **Model eligibility report not ported.** `model_capabilities.py` is not in
   this phase; nothing exposes a hard-quota toggle to the UI.
7. **`usage_ledger` rows and reservations are correlated, not merged.** A
   reservation is the accounting truth; `llm_calls.reservation_id` links a
   measurement to it but the two are not summed anywhere.
8. **Embeddings are unaccounted.** `services/embedding/adapters/openai_sdk.py`
   calls the embeddings endpoint outside `CallMeasurement`. Those tokens are
   billable and invisible to reservations and to every reporting endpoint. Any
   hard-quota design must cover this surface first.
9. **Backup and restore of the ledger are untested.** The reservation tables
   live in the per-owner `usage.sqlite3` alongside `llm_calls`; a restore from a
   stale copy would resurrect released capacity. No backup procedure was
tested, and none is recommended here beyond "copy the file while no worker is
   writing".

## 16. C5 readiness — GO

Backend accounting, authorization and evidence are in place: reserve-before-
dispatch is enforced on both dispatch families, settlement is exactly-once,
unknown usage is conservative, reporting is read-only and owner-scoped, and
reconciliation is evidence-gated, audited and idempotent. The learner and admin
Next.js dashboards can now be built against these contracts without reopening
the accounting model.

Not ready for production hard quotas: see §15.1–15.9.

## 17. Acceptance gates

| Gate | Verdict | Basis |
| --- | --- | --- |
| A. Product Git / user-data safety | **PASS** | Product HEAD `0f4e2629ef…` and its 152 untracked entries unchanged; worktree clean; no destructive command |
| B. Reservations in the authoritative measurement architecture | **PASS** | one ledger (existing `usage.sqlite3`), seam at `CallMeasurement`, no second database |
| C. Authenticated owner identity through every supported invocation | **PASS** | E1/E2/E7 end-to-end; `unowned` classified explicitly, never the last login |
| D. Atomic + idempotent reservation/settlement | **PASS** | E6 (8 threads, exactly 1 admitted), E8 (replay duplicate), 28 unit tests |
| E. Conservative unknown usage + crash recovery | **PASS** | E3/E4 (no fabricated usage, held full), E9 (stale recovery, late settle refused) |
| F. Learner/admin reporting authorization | **PASS** | E7: learner `/me` isolated, admin route 403 for learner, no `by_user` |
| G. Evidence-based, audited, idempotent reconciliation | **PASS** | E8; append-only trigger; release gated on `dispatch_proven=0` |
| H. Real Product → get-tok → ledger → report | **PASS** | E1 through the authenticated Course Factory path, receipts read back |
| I. Dispatch paths covered or explicitly classified | **PARTIAL** | all chat and loop paths covered and traced (§10); **embeddings uncovered** (§15.8) |
| J. No unexplained regression / paid call / quota / licence / Sub2API / public activity | **PASS** | 0 failures new vs. the untouched checkout; fake upstream only; `audit_only` default; no licence, payment or network action |

Gate I is deliberately **not** PASS. Every chat-completion and agent-loop path
is covered, and the one path that is not — embeddings — is named rather than
waved through. That is also why hard-quota enforcement is NO-GO.
