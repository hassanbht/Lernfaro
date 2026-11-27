# Phase 1J.3-C3 — product gateway integration and native runtime safety

C3 delivers working code in the product repository, not another audit. Two slices
landed on `product/lernfaro-consolidated-j3c`, and the product's own AI path was
driven through a real get-tok gateway to a deterministic fake upstream.

## 1. Starting identities

| | |
| --- | --- |
| Product HEAD (before/after) | `0f4e2629ef6a5600548ffdd2001b68661b965ee2` — unchanged |
| Product working tree | 152 untracked entries, preserved |
| Integration worktree | `D:\AI\integration\lernfaro`, common dir `D:\Project\DeepTutor-Product\.git` |
| Integration branch | `product/lernfaro-consolidated-j3c` |
| C2 HEAD | `53d50a5dfdeadbffd0cae004ce4d03deef0d6247` |
| Phase repository HEAD | `e416c974b4bea2a0da451be46e33b79dbbcb6e73` (J3C impl `6b0058c33e5e…`) |
| Backups | both bundles re-verified; product bundle 168 refs, "records a complete history" |

## 2. Source-to-destination mapping

The J3C surface was measured before anything was copied, and the measurement
decided what *not* to port.

| Feature | Source (J3C) | Destination (product) | Decision |
| --- | --- | --- | --- |
| Gateway policy store / URL rules / usage normalisation | `deeptutor/services/ai_gateway.py` (252 L) | same path (new) | ported, one bug fixed (§5) |
| Admin configuration API | `deeptutor/api/routers/ai_gateway.py` | same path (new), mounted `/api/ai-gateway` | ported, re-gated on `require_admin` |
| Resolver override | `provider_runtime.py` (+149/−2 lines, 12 hunks) | `deeptutor/services/config/provider_runtime.py` | **only** the 4 profile fields and the one gateway block; 10 unrelated hunks (search/fetch/embedding/video providers) deliberately dropped |
| Deadline/no-replay | `provider_core/base.py` (+75/−?) | `deeptutor/services/llm/provider_core/base.py` | ported, adapted (§6) |
| Typed terminal timeout | `exceptions.py` | `deeptutor/services/llm/exceptions.py` | ported as `LLMServerDeadlineExceeded` |
| Stream first-response / first-content / idle windows | `provider_core/openai_compat_provider.py` (676 changed lines, 27 hunks, heavily interleaved with unrelated refactors) | — | **not ported**: the diff cannot be separated from product-independent refactors without a blind overwrite |
| Error text handling in the retry loop | base.py | — | **refused**: the product's version is *newer* (`error_status`/`error_category`/`error_hint`, sanitized logs). Porting J3C's `content=f"Error calling LLM: {exc}"` would have regressed secret-leak hardening |

`provider_core/base.py` and `client.py` diffs were inspected line by line before
deciding: the phase line is behind the product on provider-error sanitisation,
so only the gateway-specific hunks were taken.

## 3. Slice A — organization AI gateway

Commit `11558f10b`.

* `deeptutor/services/ai_gateway.py` — installation policy store: HTTPS-only
  URLs outside loopback, RFC1918/link-local refused, credentials/query/fragment
  refused, deadline ranges ordered (`total >= first_response`), TLS cannot be
  disabled for a shared gateway, credential redacted as `********` in every
  public view, masked-sentinel save keeps the stored secret.
* `deeptutor/api/routers/ai_gateway.py` — `GET`/`PUT`/`POST /test`, every route
  behind the product's own `require_admin`; a changed policy clears the LLM
  config cache and resets the client so the new endpoint and deadlines apply.
* `provider_runtime._apply_gateway_policy` — direct mode returns the native
  profile untouched; gateway mode rewrites model (via `model_mapping`), endpoint
  and credential, and carries four deadlines. The catalog, provider registry,
  structured-output path and completion contract are unchanged; there is **no
  second provider registry**. A model outside `enabled_models` is refused. An
  unreadable policy file logs and degrades to direct mode.

## 4. Slice B — native runtime safety

Commit `8c83bef27`.

* `ResolvedLLMConfig` and `LLMConfig` carry `connect_/first_response_/
  stream_idle_/total_request_timeout_seconds`; `llm_config_from_resolved`
  passes them through, so the policy reaches the provider, not just the API.
* `LLMProvider._total_deadline_seconds()` reads the bound from the resolved
  config; `None` (direct mode) keeps historical behaviour.
* `_call_with_retry` wraps the measured call in `asyncio.wait_for(total)` and
  raises `LLMServerDeadlineExceeded` (typed, `retryable = False`) — one terminal
  failure, never a completed response.
* When a bound exists the retry schedule is emptied: **one logical invocation,
  one dispatch**, because an ambiguous gateway request must not be replayed.

## 5. Defect found and fixed by the port

`save_gateway_settings` merges `asdict(prior)` into the payload, so
`enabled_models` arrives as a **tuple**, while `GatewaySettings.from_dict`
demanded a list and raised `GatewayConfigurationError`. Every partial save —
including "switch back to direct mode" — therefore failed round-trip. Found by
running the real E2E, fixed in `from_dict` (accept both shapes), covered by
`test_saving_the_masked_sentinel_keeps_the_stored_credential`.

## 6. Real get-tok evidence

Stack: pinned image `lernfaro-gettok:30a9779` + `postgres:18-alpine` +
`redis:8-alpine` + `fake_upstream.mjs`, compose project `lernfaro-r5`, gateway
healthy at `127.0.0.1:18080`, receipts at `127.0.0.1:19099/__receipts`.
Script: `evidence/e2e_gateway_products_path.py`; log
`evidence/gateway-e2e-product-path.log`.

Path driven: product resolver (`resolve_llm_runtime_config`) → gateway policy →
product `LLMClient.complete` → get-tok → fake upstream. The catalog's direct
endpoint is `http://127.0.0.1:9/v1` (closed), so a bypass could not have
succeeded.

```text
[native-direct] openai http://127.0.0.1:9/v1 deadline= None
[resolved-through-gateway] http://127.0.0.1:18080/v1 model= fake-gpt-mini total_deadline= 300.0
[response] Fake upstream reply: gateway path verified.
receipt: {"path":"/v1/chat/completions","model":"fake-gpt-mini","scenario":"mini","auth":"present","branch":"json_mini"}
[verdict] PASS
```

The receipt proves the fake upstream's `mini` scenario was actually selected —
not an unrelated request count.

## 7. Runtime matrix

| Case | Result |
| --- | --- |
| G1 normal completion | **PASS** — real path above |
| G2 delayed first response | **NOT PORTED** — needs the stream-window machinery |
| G3 delayed first content | **NOT PORTED** — same |
| G4 streaming idle | **NOT PORTED** — same |
| G5 total execution deadline | **PASS at provider level** (`test_a_bounded_invocation_never_retries…`); not re-run as a real slow-stream case |
| G6 user cancellation | **NOT TESTED** in this phase |
| G7 concurrent learners | **NOT TESTED** |
| G8 ambiguous post-dispatch failure | **PARTIAL** — bounded calls are non-retryable by construction; no real ambiguous-scenario run |
| G9 exactly one dispatch | **PASS** — one dispatch asserted under a bound; retries still fire when unbounded |
| G10 policy update applies next invocation | **IMPLEMENTED** (cache clear + client reset); **NOT TESTED** end-to-end |

Deadline semantics in this phase: **connection** (config field, not yet enforced
by an HTTP client hook), **first response / first content / idle** (config
fields, enforcement absent), **total** (enforced), **cancellation** (propagates
via `asyncio.CancelledError`, unverified). Per-invocation bound only; **no
turn-wide bound exists** in this product.

## 8. Tests

| Check | Result |
| --- | --- |
| `tests/services/test_ai_gateway.py` (9) + `tests/services/llm/test_gateway_runtime_policy.py` (8) | **17 passed** |
| `tests/services/llm` + `tests/services/model_selection` + catalog/registry | **837 passed, 3 failed** |
| Those 3 failures | **pre-existing**: reproduced identically on the untouched product checkout (`test_claude_code_provider::test_missing_login…`, `test_github_copilot_provider::test_unavailable_model…[False/True]`) |
| `ruff` on every changed file | clean |
| Frontend typecheck/lint/build | **not run** — no frontend file changed in C3 |
| OpenAPI/contract check | **not run** — the gateway router is new, so any drift is additive and must be verified in the phase that owns contract regeneration |

## 9. Product behaviour preserved

Branding, auth and roles, Persian/German/English, course factory, practice
authoring, adaptive learning, guided practice/Visual Tutor, mastery stores, the
provider resolver and catalog, setup wizard and the inactive license layer are
untouched by these two commits (no file in those areas was modified). Direct
mode is bit-identical in behaviour: the resolver returns the native profile and
the provider keeps its retry schedule.

## 10. Worktree cleanup

No removal loop was started. Registrations: **35** (main, active J3C, two
contrib branches, `Phase1B`, 29 pending historical, `Phase1E1` interrupted).
Storage reclaimed this phase: **none**; nothing was deleted.

## 11. C4 prerequisites

1. Port the stream-window machinery as a *reviewed* subset (first response,
   first content, idle, trickle) rather than a 676-line patch.
2. Enforce `connect_timeout_seconds` at the HTTP client boundary.
3. Decide and document a turn-wide bound (multiple invocations per turn).
4. Run G2–G4, G6, G7, G10 against the real stack; then the reservations ledger.
