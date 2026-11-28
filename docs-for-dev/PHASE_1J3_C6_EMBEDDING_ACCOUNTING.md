# Phase 1J.3-C6 — Embedding Usage Accounting, Ownership and Billable Dispatch Coverage

C5/C5R1 accounted for chat and the Agent Loop. Embeddings were the remaining
confirmed hole: the embedding client built its own provider transport, so a
billable embedding request produced invoice tokens and no ledger row at all. C6
closes that hole **at the one place every embedding provider goes through**, and
reuses the existing per-owner SQLite ledger — there is no second billing database.

## 1. Worktree and SHAs

| | |
| --- | --- |
| Worktree | `D:\AI\integration\lernfaro` (existing; no new worktree created) |
| Branch | `product/lernfaro-consolidated-j3c` |
| Starting SHA | `19e7095e0f3c84162823333302391ad0dc1047c7` (clean tree) |
| Git common dir | `D:/Project/DeepTutor-Product/.git` (the Product repository) |
| Original checkout | `D:\Project\DeepTutor-Product` at `0f4e2629ef6a5600548ffdd2001b68661b965ee2`, 152 pre-existing untracked entries — untouched |

## 2. Embedding dispatch inventory (verified against source)

Every provider call in the product funnels through `EmbeddingClient` — the
adapters are never called directly by feature code:

| Adapter | Provider binding | Transport | Billable | Covered by C6 |
| --- | --- | --- | --- | --- |
| `openai_compatible.py` | openai, siliconflow, dashscope (compat), openrouter, azure… | raw HTTP | yes | yes |
| `openai_sdk.py` | legacy `AsyncOpenAI` configs | OpenAI SDK | yes | yes |
| `cohere.py` | cohere | raw HTTP, `meta.billed_units` | yes | yes |
| `jina.py` | jina | raw HTTP, `usage.total_tokens` | yes | yes |
| `gemini.py` | google | raw HTTP, `usageMetadata` | yes | yes |
| `dashscope_native.py` | aliyun (multimodal) | SDK, normalised usage | yes | yes |
| `ollama.py` | ollama, vllm and other `is_local` specs | local HTTP | **no** | classified, no row written |

Call sites that reach that choke point, and therefore became accountable without
any change of their own:

- knowledge-base ingestion and re-indexing (`services/rag/pipelines/llamaindex/{ingestion,storage,vector_store}.py`)
- retrievers and query embedding (`.../llamaindex/retrievers.py`, `document_loader.py`)
- course/retrieval preparation that reuses the same client
- knowledge and system routers (`api/routers/{knowledge,system}.py`) and settings previews
- `services/suggestions.py`, `services/config/test_runner.py`

**Accounting bypasses that remain:** none inside `EmbeddingClient`. A future
adapter added to `ADAPTER_BACKENDS` is covered automatically because the client,
not the adapter, owns the lifecycle.

## 3. Source → destination mapping

| Concern | Implemented in |
| --- | --- |
| reservation / dispatch intent / settlement | `deeptutor/services/llm/reservations.py` (unchanged, reused) |
| embedding-specific lifecycle | `deeptutor/services/embedding/accounting.py` (new) |
| dispatch hook | `deeptutor/services/embedding/client.py` (`embed`, `embed_contents`) |
| reporting + coverage | `deeptutor/services/llm/usage_reporting.py` |
| tests | `tests/services/embedding/test_embedding_accounting.py` (new) |

No column was added to `ai_reservations`: an embedding row is an ordinary row with
`capability = "embedding"`, `reserved_output_tokens = 0`, `reported_output_tokens
= NULL` and `bound_kind = "embedding_input_estimate"`. Existing chat rows, the
idempotency index, the reconciliation audit triggers and the C5 dispatch-state
migration are untouched, and an un-migrated ledger still opens (E18).

## 4. Ownership rules

The accounting owner is never a parameter. `reservations._owner()` reads
`multi_user.paths.current_owner_id()`, i.e. the authenticated request context:

- **learner-initiated** — the learner's own `usage.sqlite3`;
- **administrator operations** — the administrator's own ledger; installation
  aggregates read every owner ledger through `installation_ledgers()`;
- **workspace-authorized document processing** — the workspace's owner context;
- **background job** — the job must persist and re-enter its initiator with
  `user_context(owner)` (what the fixture does), so the row lands in that account's
  ledger and never in the administrator's;
- **no identity at all** — labelled `unowned` and recorded in the deployment
  ledger. It is not credited to anybody.

A process-global "current user" is not used. The ledger path is derived, never
supplied.

## 5. Batch and invocation identity

`embed()` splits a job into provider batches (`batch_size`, clamped by the
provider's `max_batch_items`). **One reservation is written per batch** — per
provider dispatch — not per job:

- a 5-item job at `batch_size=2` produces three reservations (E3);
- a single request with 5 inputs is one reservation whose settlement is the batch
  total, not 5× (E2);
- an identical redelivered job can pass `accounting_key` (job id + batch index) and
  the second delivery deduplicates onto the existing row instead of charging again
  (E11).

## 6. Reservation and dispatch-state behaviour

1. `reserve()` writes the capacity claim (`TokenBound(input=estimate, output=0)`),
   which is *provable* precisely because an embedding has no generation side.
2. `mark_dispatch_intent()` is written and verified before the transport. If it
   cannot be written, `AccountingUnavailable` propagates and **nothing is sent**
   (E16b) — the C5 invariant, unchanged.
3. Enforced admission refuses before the transport: zero provider calls (E16a).
4. Success settles at the provider's own reported input tokens.
5. A provider error, timeout or cancellation after dispatch settles at the full
   reservation with `usage_source = reserved_conservative`, `usage_confidence =
   unknown` (E7, E8, E12). Unknown is not free.
6. Settlement is guarded by `reservation_state = 'reserved'`, so a late duplicate
   terminal event cannot charge twice (E10).

Audit-only remains the default: with no organization policy file, embeddings are
recorded and nothing is refused — identical to pre-C6 behaviour except that the
row now exists.

## 7. Usage normalisation

`normalize_usage()` reads the protocols this codebase actually speaks:
`prompt_tokens`/`total_tokens` (OpenAI-compatible and SDK), `meta.billed_units`
(Cohere), `usage.total_tokens` (Jina), `usageMetadata.promptTokenCount` (Gemini),
and a normalised dict (DashScope). `output_tokens` is always `None` — a missing
completion field is recorded as missing, never as a measured zero. A provider that
reports nothing settles at the reservation rather than as free.

Local providers write **no row**: a vector computed on this machine is not a
provider charge, and counting it would inflate any future quota that protects
money.

## 8. Gateway compatibility — honestly unverified

The pinned gateway was probed for `POST /v1/embeddings`: no response (HTTP 000),
and the r5 stack was not restartable in this session, so **get-tok embedding
support is classified unsupported/unverified**. No compatibility was invented, no
gateway source was modified, and no paid provider was contacted. All E1–E18 run
against deterministic offline transports (`FakeAdapter`), which is exactly what the
phase allows when gateway embeddings cannot be verified.

## 9. Reports and dashboards

`capability = "embedding"` rows flow through the existing summary, breakdown and
history endpoints, so:

- a learner sees embedding consumption in their own totals;
- an administrator sees it inside installation totals and can filter history by
  capability, which separates `embedding` from `chat` (browser C2);
- `coverage()` now lists chat and embedding as **instrumented**, and names
  `image_generation` and `video_generation` as still unmetered;
- `hard_quota_ready` stays `False`, and "cost unavailable" is unchanged because
  no rate table was invented.

Embedding is *not* claimed as complete AI cost coverage: image and video
generation remain outside the ledger.

## 10. Acceptance matrix E1–E18

`tests/services/embedding/test_embedding_accounting.py` — 22 tests, all passing.

| Case | Test | Result |
| --- | --- | --- |
| E1 single invocation, confirmed usage | `test_e1_single_invocation_records_confirmed_provider_usage` | PASS |
| E2 batched invocation aggregates once | `test_e2_batched_invocation_counts_the_batch_once` | PASS |
| E3 several batches, distinct reservations | `test_e3_multi_batch_job_gets_distinct_reservations` | PASS |
| E4 same-user concurrency | `test_e4_same_user_concurrent_requests_settle_independently` | PASS |
| E5 cross-user isolation | `test_e5_usage_lands_in_the_initiating_users_ledger` | PASS |
| E6 cache/local hit, no provider charge | `test_e6_local_provider_writes_no_provider_row` | PASS |
| E7 provider timeout, conservative | `test_e7_timeout_holds_the_reservation_conservatively` | PASS |
| E8 cancellation after dispatch | `test_e8_cancellation_after_dispatch_is_not_free` | PASS |
| E9 crash after durable intent | `test_e9_crash_after_intent_recovers_as_ambiguous`, `test_e9_undispatched_reservation_is_released` | PASS |
| E10 idempotent settlement | `test_e10_settlement_is_idempotent` | PASS |
| E11 duplicate/retried job | `test_e11_redelivered_job_with_same_key_does_not_charge_twice` | PASS |
| E12 partial batch failure | `test_e12_partial_batch_failure_keeps_what_was_spent` | PASS |
| E13 admin report reconciles | `test_e13_installation_report_includes_embedding_capability` | PASS |
| E14 learner dashboard nonzero | `test_e14_learner_report_shows_only_their_embedding_usage` + browser C1 | PASS |
| E15 unverified provider classified | `test_e15_unknown_binding_is_treated_as_billable`, `test_coverage_names_embeddings_as_instrumented_and_media_as_not` | PASS |
| E16 admission denial, zero dispatches | `test_e16_denied_admission_makes_zero_provider_calls`, `test_e16_unrecordable_intent_refuses_the_dispatch` | PASS |
| E17 chat accounting unaffected | `test_e17_embedding_rows_do_not_merge_into_chat` | PASS |
| E18 legacy ledger migration | `test_e18_pre_c6_ledger_migrates_and_keeps_its_chat_rows` | PASS |

Note: "cache hit" (E6) in this product is not an embedding-level cache. An
unchanged document is skipped by the indexing job before any client call, and a
local provider performs no external dispatch. Neither writes a row, which is what
E6 asserts.

## 11. Browser acceptance — 14/14

`web/tests/e2e-live/ai-usage.live.ts` against the production build, the isolated
backend and the real ledger:

- the 12 C5R1 tests (B1–B14, R5/R6/R8) still pass unchanged in substance;
- **C1** learner usage includes the fixture's embedding consumption, and the
  coverage notice still says the figure is not spend;
- **C2** the administrator's capability filter separates embedding rows from chat
  rows server-side, and the coverage notice names `image_generation` /
  `video_generation` as not measured while embeddings are covered.

Screenshots and logs: `evidence/c6/screenshots/` (`C1-learner-embedding-usage.png`,
`C2-admin-embedding-filter.png`, `C3-coverage-notice.png`, plus the C5R1 set) and
`evidence/c6/{playwright.log,web.log,backend.log,seed.raw}`.

Harness corrections made while recovering this (test-side, not product-side): the
adults-only declaration is now completed through the product's own button for
browser sessions and through `POST /api/audience/acknowledge` for HTTP sessions;
`loginThroughForm` starts from an empty cookie jar so a second account can be
signed in on the same page; the capability filter is reached by opening the
Requests tab.

## 12. Regression counts

| Check | Result |
| --- | --- |
| `pytest tests/services/embedding` | **176 passed**, three consecutive runs |
| `pytest tests/services/embedding tests/services/llm tests/api/test_ai_usage_api.py` | **1029 passed, 3 failed** — the same three C5R1 pre-existing failures (claude_code missing-login, github_copilot unavailable-model ×2) |
| `pytest tests/services/rag` | **1099 passed, 46 skipped** (exit 0). The first attempt aborted with `No space left on device` / `disk I/O error` from the **system temp volume**, not from assertions; the re-run with `TMPDIR`/`TMP`/`TEMP` on `D:\AI\tmp` completed cleanly (`evidence/c6/pytest-rag.log`) |
| `tsc --noEmit` | 0 errors |
| `eslint` | 0 errors, 56 warnings (C5R1: same 56) |
| `contracts:check` | passes after `contracts:generate` |
| `i18n:check` | still fails on the pre-existing `vi`/`zh` parity gaps |
| production build | exit 0 |

Two timing tests in `test_client_runtime.py` were adjusted: they measure adapter
spacing, so the reservation write is stubbed there (it has its own suite), and
their 0.02 s spacing was below Windows' ~15.6 ms timer tick, which made the
assertion read one tick short of its own deadline. Neither change relaxes what the
tests verify.

## 13. Remaining unmetered AI capabilities

- image generation (`deeptutor/services/imagegen`)
- video generation (`deeptutor/services/videogen.py`)
- any provider reached outside `EmbeddingClient` and outside the chat/agent loop

Hard quotas remain **NO-GO**.

## 14. Hard-quota blockers

1. image and video generation are unmeasured;
2. embedding admission is verified only for the client path — a future direct
   provider call would bypass it;
3. input token counts are estimates (no model-specific tokenizer);
4. a provider that ignores a request cap can exceed a reservation;
5. get-tok embedding routing is unverified, so gateway-mapped models cannot be
   reconciled against receipts.

## 15. Acceptance gates

| Gate | Result |
| --- | --- |
| A. Product repo and local data preserved | PASS — Product at `0f4e2629…`, 152 untracked entries intact |
| B. Verified embedding dispatch inventory | PASS — single choke point, all seven adapters classified |
| C. Reserve before dispatch | PASS — E16a/E16b, intent verified before transport |
| D. Correct user and background ownership | PASS — E5, E9, fixture `user_context` |
| E. Batch/retry/cancellation idempotent and conservative | PASS — E2, E3, E7, E8, E10, E11, E12 |
| F. Existing SQLite ledger stays authoritative | PASS — E18, no schema change |
| G. Learner/admin reports reflect embedding usage | PASS — E13, E14, browser C1/C2 |
| H. Browser checks pass without regressing C5R1 | PASS — 14/14 |
| I. Gateway compatibility honestly classified | PASS — unverified, offline transports, no compatibility invented |
| J. No regressions, paid calls, quota, licence, Sub2API or public activity | PASS — RAG re-run clean (1099 passed), no paid provider, `audit_only` default retained |

## 16. Phase C7 prerequisites

1. Instrument image and video generation the same way (one reservation per billable
   dispatch) before any hard quota is discussed.
2. Re-verify gateway embedding routing when the r5 stack can be started, and only
   then allow gateway-mapped embedding models into quota enforcement.
3. Add a model-specific tokenizer or a documented conservative estimator per
   embedding model.
4. Keep `audit_only` until 1–3 are done.
