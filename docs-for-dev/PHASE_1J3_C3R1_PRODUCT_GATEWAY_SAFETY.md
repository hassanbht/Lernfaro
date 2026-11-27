# Phase 1J.3-C3R1 — product gateway stream safety, cancellation and retry

The headline of this phase is a defect the previous one could not see: **the four
gateway deadlines were resolved, validated, stored and then dropped** before they
reached any provider. Every setting looked enforced and none was.

## 1. Starting identities

| | |
| --- | --- |
| Product HEAD (before/after) | `0f4e2629ef6a5600548ffdd2001b68661b965ee2`, unchanged, 152 untracked entries preserved |
| Integration worktree | `D:\AI\integration\lernfaro` (common dir `D:\Project\DeepTutor-Product\.git`) |
| Branch | `product/lernfaro-consolidated-j3c` |
| C3 final HEAD | `b377a59b41f223e3ed3f65382b7286de03699c0a` (`b377a59b4`) resolving to the reported commit |
| C3 commits | `11558f10b` (A), `8c83bef27` (B), `b377a59b4` (docs) |
| New commit | `06ce4dc13` — Slice B corrections and tests |
| J3C source | `e416c974b4…`, implementation `6b0058c33e5e…` |

## 2. Product vs upstream streaming: what actually differed

The 676-line difference in `openai_compat_provider.py` is mostly not stream
safety. The behavioural delta that mattered:

| Behaviour | Upstream J3C | Product before C3R1 |
| --- | --- | --- |
| Per-event wait | three independent windows, shortest wins | one fixed 90 s idle window |
| First response | bounded from `request_started_at` | unbounded |
| First content | `_chunk_has_payload`, role-only frames do not count | no distinction at all |
| Establishment | `managed_openai_stream` context | no explicit close on abandonment |
| Total bound | absolute monotonic deadline | none |
| Error shape | `content="Error calling LLM: …"` | typed `error_category` / `error_hint`, `content=None` |

Product's newer error shape was kept. Only the window machinery, the payload
predicate and an explicit close were adapted; no unrelated refactor was taken.

## 3. The defect: policy lost at the config boundary

`deeptutor/services/llm/config.py::_get_llm_config_from_resolver` builds the
`LLMConfig` used by *every* native call. C3 added the policy fields to
`ResolvedLLMConfig` and to `llm_config_from_resolved`, **but not to this
constructor**, so it produced `None` for all four bounds and
`gateway_governed=False`. A real run proved it: the gateway endpoint resolved
correctly while `first_response_timeout_seconds` was `None` at the provider.

This is the "configuration field is not an enforced deadline" trap, caught only
because the matrix measured wall-clock time against the fake upstream. Fixed in
`06ce4dc13`; the C3 non-stream deadline test had used a stub and could not see it.

Two further real defects found by the live matrix:

* the **first-response** budget bounded the first `__anext__` instead of stream
  creation, where HTTP headers actually arrive — with a provider silent for 4 s
  the call succeeded in 1 s of budget;
* the total-deadline hint reported the few milliseconds remaining rather than
  the configured budget.

## 4. Deadline semantics as implemented

| Window | Origin | Enforced at | Notes |
| --- | --- | --- | --- |
| Connect | client construction | **not enforced** | `connect_timeout_seconds` is carried but the SDK client is built without it; DNS/TLS are inside the transport |
| First response | `request_started_at` | stream creation (`_open_stream`) | headers, not content |
| First content | same origin | first iteration | role-only / empty / usage frames do not satisfy it |
| Stream idle | per event after content | each `__anext__` | shortest-wins against first windows and the remaining total |
| Total | absolute monotonic | every wait + creation | shortens the next window, never restarts it |

There is a bound per provider invocation. **No turn-wide deadline exists** in
this product, and none is claimed: a turn with N invocations can run N bounds.

On expiry: the owned stream is closed, one `provider_timeout` response is
returned with `content=None` (never a truncated "success"), and no replay occurs.

## 5. Retry policy

Retry suppression no longer depends on a parseable deadline. `gateway_governed`
is an explicit state flag set by the gateway policy, carried through
`ResolvedLLMConfig` → `LLMConfig` → provider, and `_call_with_retry` empties the
retry schedule when either it is set or a total bound exists. Direct-mode
retries are unchanged (proved by the unbounded-retry unit test).

## 6. Agent Loop integration

The product's agent loop reaches the provider through `get_llm_config()` →
`get_runtime_provider(config)`; both now carry the policy, so a learner turn
cannot silently lose it. `reset_llm_client()` plus `clear_llm_config_cache()` on
a settings change invalidate the config, and P10 proves the next invocation uses
the new limits without touching the catalog. Turn-level behaviour (tools,
educational context, mastery writes) was not modified.

## 7. Real get-tok matrix (P1–P11)

Pinned `lernfaro-gettok:30a9779`, compose `lernfaro-r5`, fake upstream receipts.
Script `evidence/c3r1_matrix.py`; rows in `evidence/c3r1-matrix.json`.

| Case | Result | Evidence |
| --- | --- | --- |
| P1 normal | **PASS** | `stop`, 43 chars, scenario `mini`, 1 dispatch |
| P2 delayed first event | **PASS** | `provider_timeout`, "no first response event within 1s", 1.02 s |
| P3 delayed content | **PASS** | `provider_timeout`, "no content within 2s", 2.0 s, 0 chars delivered |
| P4 stream idle | **PASS** | `provider_timeout`, "stream stalled for more than 2s", 2.03 s |
| P5 total deadline | **PASS** | "exceeded 5s" at 5.0 s during a trickle stream that would otherwise continue |
| P6 cancellation | **PASS** | `CancelledError`, **0 characters emitted after cancellation** |
| P7 concurrency | **PASS** | cancelled run isolated: sibling completed with 43 chars |
| P8 ambiguous | **PASS** | typed `provider_server_error`, 1 dispatch, no replay |
| P9 without deadline override | **PASS** | still 1 dispatch, normal completion |
| P10 policy update | **PASS** | same model, 2 s budget times out after a 30 s budget succeeded — new limit applies with no catalog change |
| P11 direct mode | **PASS** | native endpoint `http://127.0.0.1:9/v1`, `provider_connection`, gateway disabled |

Attribution notes, recorded rather than hidden: P2 and P10 show `dispatches=0`
because the fake upstream writes its record only after its 4 s silence, so an
aborted-before-headers request leaves no receipt. P3 reports two start records
inside its case window although the per-scenario ledger shows exactly one
completion id per run; the extra record belongs to the previous aborted case.
P11's single receipt is a start record the fake writes for a request the gateway
issued, not a product dispatch — ambient traffic measured at 0 receipts/2 s at
rest, and the product dispatch itself went to the closed endpoint.

## 8. Learning workflow

**NOT DONE.** No course-factory or practice-authoring workflow was driven
through get-tok in this phase. The gateway path is proven at the provider layer
that those workflows call, but that is not the same claim and is not reported as
one.

## 9. Regression and checks

| Check | Result |
| --- | --- |
| Gateway + window unit tests (`test_ai_gateway`, `test_gateway_runtime_policy`, `test_stream_deadline_windows`) | **27 passed** |
| `tests/services/llm` + `model_selection` + catalog | **842 passed, 3 failed** |
| The 3 failures | pre-existing, reproduced on the untouched product checkout (`claude_code` missing-login, `github_copilot` unavailable-model ×2) |
| `ruff` on changed files | clean |
| Frontend typecheck / lint / build | **not run** — no frontend file changed |
| OpenAPI/contracts | **not run** — no contract-affecting route changed since C3; drift remains a separate, pre-existing item |
| Isolation | every run used `DEEPTUTOR_HOME=D:\AI\integration\lernfaro\evidence\home` and `PYTHONPATH` pinned to the worktree (`deeptutor` imported from `D:\AI\integration\lernfaro`) |

## 10. Remaining limitations

1. **Connect timeout not enforced** at the transport; only carried.
2. **No turn-wide bound**; per invocation only.
3. Stream windows are covered for the chat-completions branch; the Responses-API
   branch shares idle and total checks but has no dedicated first-content test.
4. Learning workflow through the gateway unproven (§8).
5. Frontend and contract gates not exercised in this phase.
6. `Phase1E1` remains an interrupted worktree registration; not removed by hand.

## 11. C4 readiness

Gateway execution is now genuinely bounded and non-replaying on the product
path, with the sanitisation boundary intact. The reservation ledger can be
mounted on this: it needs a stable correlation identity per dispatch (present:
`completion_id` from the gateway, plus request-scoped config), and a single
terminal outcome per invocation (present). Conditions before C4: enforce the
connect budget, decide the turn-wide bound, and prove one learning workflow
through get-tok.
