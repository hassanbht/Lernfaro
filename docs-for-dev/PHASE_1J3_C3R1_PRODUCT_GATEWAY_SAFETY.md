# Phase 1J.3-C3R1 — product gateway stream safety, cancellation and retry

The headline of this phase is a defect the previous one could not see: **the four
gateway deadlines were resolved, validated, stored and then dropped** before they
reached any provider. Every setting looked enforced and none was.

The second finding, from closing the first one out, is that the product has **two**
provider paths, not one. The services provider (which every matrix case drives)
was bounded by C3R1's first pass; the **agent loop's own SDK client** — the path a
learner turn actually takes — had no policy at all and retried an interrupted
stream. Both are now bounded and neither replays a gateway request.

## 1. Starting identities

| | |
| --- | --- |
| Product HEAD (before/after) | `0f4e2629ef6a5600548ffdd2001b68661b965ee2`, unchanged, 152 untracked entries preserved |
| Integration worktree | `D:\AI\integration\lernfaro` (common dir `D:\Project\DeepTutor-Product\.git`) |
| Branch | `product/lernfaro-consolidated-j3c` |
| C3 final HEAD | `b377a59b41f223e3ed3f65382b7286de03699c0a` (`b377a59b4`) |
| C3 commits | `11558f10b` (A), `8c83bef27` (B), `b377a59b4` (docs) |
| C3R1 first pass | `06ce4dc13` (slices + tests), `d7657517f` (docs) |
| C3R1 second pass | `f4c2b0f5a`-series below: connect budget, agent-loop policy, learning workflow |
| J3C source | `e416c974b4…`, implementation `6b0058c33e5e…` |

## 2. Changed files

Second pass (this document's commits):

| File | Change |
| --- | --- |
| `deeptutor/services/llm/openai_http_client.py` | `openai_sdk_client_kwargs(connect_timeout_seconds=…)` → `httpx.Timeout(600, connect=…)` |
| `deeptutor/services/llm/provider_core/openai_compat_provider.py` | constructor takes the connect bound and builds the SDK client with it |
| `deeptutor/services/llm/provider_factory.py` | passes `llm_config.connect_timeout_seconds` through |
| `deeptutor/runtime/agentic/client.py` | `LLMClientConfig` carries the five policy fields (and keys the pool on them); a gateway-governed config builds the policy-aware provider instead of a raw SDK client |
| `deeptutor/agents/loop/pipeline.py` | the turn's client snapshot keeps the resolved policy |
| `deeptutor/agents/loop/agent_loop.py` | `_may_replay_provider_request`: a gateway-governed turn never replays |
| `tests/services/llm/test_gateway_connect_and_loop_policy.py` | new: 7 tests |
| `tests/services/llm/test_gateway_runtime_policy.py` | +1: gateway without a deadline override still never retries |

First pass: the four window helpers and the payload predicate in
`openai_compat_provider.py`, `_policy_seconds` / `_stream_idle_seconds` /
`_gateway_governed` / `_total_deadline_seconds` and the retry suppression in
`provider_core/base.py`, the policy fields on `LLMConfig` +
`_get_llm_config_from_resolver` (`services/llm/config.py`), the gateway policy in
`services/config/provider_runtime.py`, the pass-through in
`services/model_selection/runtime.py`, the policy store and admin API, and three
test modules (27 tests).

The acceptance fixture `D:\AI\gateway-runtime\gettok-stack\fake_upstream.mjs` was
updated to read the **current** course prompt fence
(`<source document="…" page="N">`, previously `id="…"`) and to answer with the
current outline/lesson schema (`document`/`page`/`quote`). Without that it
answered "ungrounded" and the workflow could not be exercised at all. It is test
harness code, outside the repository; the receipt format and every scenario
branch are unchanged.

## 3. Product vs upstream streaming: what actually differed

The 676-line difference in `openai_compat_provider.py` is mostly not stream
safety. The behavioural delta that mattered:

| Behaviour | Upstream J3C | Product before C3R1 | Product now |
| --- | --- | --- | --- |
| Per-event wait | three independent windows, shortest wins | one fixed 90 s idle window | three windows, shortest wins |
| First response | bounded from `request_started_at` | unbounded | bounded at stream creation |
| First content | `_chunk_has_payload`, role-only frames do not count | no distinction | same predicate |
| Establishment | `managed_openai_stream` context | no explicit close | explicit close before the typed response |
| Total bound | absolute monotonic deadline | none | absolute monotonic deadline |
| Connect | client construction | carried but unused | `httpx` connect budget |
| Error shape | `content="Error calling LLM: …"` | typed `error_category` / `error_hint`, `content=None` | **kept** |

Product's newer error shape was kept and extended, never replaced. No unrelated
refactor from the upstream file was taken.

## 4. The defect: policy lost at the config boundary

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
  the call succeeded inside a 1 s budget;
* the total-deadline hint reported the few milliseconds remaining rather than
  the configured budget.

The second pass closed the two remaining structural gaps the same way — by
looking for where a setting stops being used, not where it is stored:

* `connect_timeout_seconds` reached `LLMConfig` and then no client;
* `LLMClientConfig` — the agent loop's snapshot — carried **none** of the five
  fields, so the learner-turn client could not have honoured them even if the
  provider had.

## 5. Deadline semantics

| Window | Origin | Enforced at | Notes |
| --- | --- | --- | --- |
| Connect | client construction | `httpx.Timeout(connect=…)` | TCP connect + TLS handshake. A resolver that hangs inside the platform DNS call is the one part this cannot interrupt |
| First response | `request_started_at` | stream creation (`_open_stream`) | headers, not content |
| First content | same origin | first iteration | role-only / empty / usage frames do not satisfy it |
| Stream idle | per event after content | each `__anext__` | shortest-wins against the first windows and the remaining total |
| Total | absolute monotonic | every wait + creation | shortens the next window, never restarts it |
| Turn | loop start | checked by `loop_host` before each round | **exists** (`max_turn_seconds`, default 300 s) but does not interrupt an in-flight call; the per-invocation bounds do |

There is a bound per provider invocation, and a turn deadline that is checked
between rounds. The turn deadline is **not** a bound on a single provider call,
and this phase does not claim one.

On expiry: the owned stream is closed, one `provider_timeout` response is
returned with `content=None` (never a truncated "success"), and no replay occurs.

## 6. Retry behaviour

Three layers, all now keyed on the **flag**, never on a parseable deadline:

| Layer | Before | Now |
| --- | --- | --- |
| Provider (`_call_with_retry`) | empty schedule only when a total deadline existed | empty schedule when `gateway_governed` **or** a total deadline exists |
| SDK (`AsyncOpenAI(max_retries=…)`) | already 0 | unchanged |
| Agent loop (`_PROVIDER_RETRY_DELAYS = (0.5, 1.5)`) | re-dispatched a stream that failed before output, gateway or not | `_may_replay_provider_request` returns false for a gateway-governed turn |

A gateway request can be billable even when its deadline is absent, invalid or
inherited through another path, so `total_deadline is not None` was never a safe
test. Direct-provider retries are unchanged, proved by the unbounded-retry and
direct-replay unit tests. Exactly-once *upstream* billing is not claimed:
get-tok may do its own internal routing and failover.

## 7. Native agent loop integration

The product has two paths, and C3R1's first pass only bounded one:

```
services:  get_llm_config -> get_runtime_provider -> OpenAICompatProvider  (windows)
agent loop: LLMClientConfig -> _build_openai_client -> AsyncOpenAI          (no policy)
```

The learner turn uses the second. `LLMClientConfig` is now built with the five
resolved fields (and the client pool is keyed on them, so a policy change cannot
reuse a stale client). A gateway-governed config builds a
`_ProviderOpenAIAdapter` around the same `OpenAICompatProvider` the services path
uses, with the bounds pinned on the instance so the turn's policy does not depend
on the ambient config; every other config keeps the raw SDK client, byte for
byte. The adapter already translates a provider error response into a raised
exception, so a deadline reaches the loop as a typed, sanitized failure rather
than the loop's generic transport message.

Turn-level product behaviour (educational context, tools, memory, mastery
writes) is untouched: the adapter is the same facade the loop already used for
Anthropic, Codex and Copilot.

## 8. Error sanitization evidence

Unchanged and preserved: `error_status`, `error_category`, `error_hint` with
`content=None`. The deadline categories are `provider_timeout` with a fixed hint
per window (`no first response event within Ns`, `no content within Ns`,
`stream stalled for more than Ns`, `exceeded Ns`). The connect bound surfaces
through the existing classifier as `provider_timeout` (httpx `APITimeoutError`),
measured in P13. No provider text, credential or URL is placed in learner-visible
content; the regression suite includes the existing redaction and
credential-failure assertions and all of them pass.

Two pre-existing behaviours are recorded rather than changed: the loop's own
notice ("Unable to reach the model provider…") is used for
`LLMProviderTransportError` when the gateway is **direct**, and a gateway
deadline now arrives through the provider's typed hint instead.

## 9. Real get-tok matrix

Pinned `lernfaro-gettok:30a9779`, compose project `lernfaro-r5`, deterministic
fake upstream, receipts read from `127.0.0.1:19099/__receipts`. Scripts
`evidence/c3r1_matrix.py` (P1–P11) and `evidence/c3r1_loop_path.py` (P12–P13);
rows in `evidence/c3r1-matrix.json` and `evidence/c3r1-loop-path.json`.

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
| P12 agent-loop client | **PASS** | the loop's client resolves to `_ProviderOpenAIAdapter(OpenAICompatProvider)` with `gateway_governed=True` and the four bounds pinned; withheld headers produce the typed "no first response event within 1s" with **0 dispatches** |
| P13 connect budget | **PASS** | unroutable endpoint `10.255.255.1:81`: **1.0 s** bounded vs **5.02 s** unbounded, both `provider_timeout` |

Attribution notes, recorded rather than hidden: P2 and P10 show `dispatches=0`
because the fake upstream writes its record only after its 4 s silence, so an
aborted-before-headers request leaves no receipt. P3 reports two start records
inside its case window although the per-scenario ledger shows exactly one
completion id per run; the extra record belongs to the previous aborted case. P12
reports 0 receipts for the same reason and its wall clock varied between runs
(1.0 s in isolation, 2.28 s and 6.0 s inside the harness) while the window itself
fired every time — the extra time is transport/gateway overhead, not an unbounded
wait. P11's single receipt is a start record the fake writes for a request the
gateway issued, not a product dispatch.

## 10. Learning workflow through the gateway

**PASS**, one complete Course Factory run, driven at the service layer against
the real gateway (`evidence/c3r1_learning_workflow.py`, report
`evidence/c3r1-learning-workflow.json`):

| Check | Result |
| --- | --- |
| Generator gate | `configured-llm`, approved model = the gateway-mapped model, `en` |
| Source | synthetic 3-page PDF pinned as `kb1/photosynthesis.pdf` |
| Outline | 1 module / 1 objective, state `outline_needs_review`, job `succeeded` |
| Grounding | 2 citations, both `verified: true` against the pinned page |
| Learner visibility before approval | refused (`CourseFactoryNotFound`) |
| Structure + outline approval | both actions available and taken |
| Lessons | 1 lesson per approved module, state `needs_review`, block carries evidence |
| Publication | `published: false`; no learning path, no mastery file, no new file outside course drafts and gateway settings |
| Malformed structured output | `CourseGenerationFailed` / `invalid_response`, 0 stored modules, course `failed` |

The upstream model was switched between the outline and lesson steps by editing
the **model mapping only** (`fake-gpt-outline` → `fake-gpt-lesson`); the catalog
was not touched, which is also why P10's "no catalog change" property matters
here.

Not claimed: this is the service layer, not an HTTP session. Learner identity is
not bound, so the usage ledger logs "Unable to resolve usage ledger" and the
run proves structure, grounding, validation, persistence and absence of side
effects — not API authentication. Authentication on these routers is covered by
the existing `deeptutor/learning/tests/test_api_endpoints.py` suite, which
passes.

## 11. Regression and checks

| Check | Result |
| --- | --- |
| Gateway + window + loop-policy unit tests (`test_ai_gateway`, `test_gateway_runtime_policy`, `test_stream_deadline_windows`, `test_gateway_connect_and_loop_policy`) | **35 passed** |
| `tests/services/llm` + `tests/services/test_ai_gateway.py` + `tests/core` + `deeptutor/learning/tests` | **2597 passed, 6 failed** |
| The 6 failures | all pre-existing: `claude_code` missing-login, `github_copilot` unavailable-model ×2 (reproduced on the untouched checkout in C3R1), and `tests/core/test_builtin_tools.py` exec-tool ×3 (Windows shell: PowerShell/`g++` vs the POSIX expectation) — **re-verified on the untouched Product checkout this phase, 3 failed** |
| `ruff` on changed files | clean |
| Frontend `typecheck` | **pass** |
| Frontend `lint` | **pass** (0 errors, 56 pre-existing warnings) |
| Frontend `contracts:check` | **pass** (`generate-contracts.mjs --check`) |
| Frontend `build` | **pass** — Next.js 16.2.3 (webpack), compiled in 2.9 min, TypeScript pass, 56/56 static pages, `BUILD_ID` written, exit 0 (`evidence/web-build.log`) |
| Isolation | every run used `DEEPTUTOR_HOME=D:\AI\integration\lernfaro\evidence\home` and `PYTHONPATH` pinned to the worktree (`deeptutor` imported from `D:\AI\integration\lernfaro`) |

`web/` is byte-identical to the product baseline (`git diff --name-only
0f4e2629ef -- web` → 0 files), so the frontend results describe the baseline as
well as this branch.

## 12. Remaining limitations

1. The connect bound covers TCP connect and the TLS handshake; a DNS resolver
   that hangs inside the platform call is not separately interruptible.
2. The agent loop's turn deadline (`max_turn_seconds`) is checked between rounds,
   so it does not interrupt an in-flight call; per-invocation bounds do.
3. Stream windows are proven for the chat-completions branch against the real
   gateway. The Responses-API branch shares idle and total checks but has no
   dedicated first-content test, and no gateway policy selects it.
4. The learning workflow ran at the service layer without a bound learner
   identity (see §10), and against a deterministic fixture, which says nothing
   about model quality.
5. The two gateway paths now share one provider implementation, but only the
   gateway-governed branch was exercised end to end; a direct-mode agent turn
   keeps the raw SDK client and was not re-driven against a live provider.
6. The agent loop's non-streaming facade (`_single_shot_stream`, used only when
   the binding declares no streaming support) reaches `provider.chat` without the
   absolute total bound. A gateway policy selects `chat_completions` with
   streaming, so no gateway invocation takes that path today; it is a gap in the
   facade, not in the gateway path.
7. `Phase1E1` remains an interrupted worktree registration; not removed by hand.

## 13. C4 readiness

**GO.** Gateway execution is bounded and non-replaying on both product paths,
with the sanitisation boundary intact:

* one correlation identity per dispatch (`completion_id` from the gateway, plus
  the request-scoped config);
* one terminal outcome per invocation, typed, with no invented usage;
* no application-level replay for any gateway-bound request, at either the
  provider's or the loop's layer;
* a real learning workflow that drafts without publishing, grading or touching
  mastery.

The reservation ledger can be mounted on that. It must record the **dispatch**,
not the completion, and must treat a deadline as terminal rather than retryable —
both of which the current code now makes possible to observe.
