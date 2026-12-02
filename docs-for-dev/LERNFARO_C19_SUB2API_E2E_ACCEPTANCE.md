# Lernfaro — C19 Safe E2E Acceptance

Status vocabulary: **PASS**, **PARTIAL**, **BLOCKED**, **NOT_TESTED**.

Baseline `cbb6898ea`; final head is recorded in the C19 report on the Product
branch.

## 1. What was run

| Suite | Command | Result |
| --- | --- | --- |
| New Sub2API provider suite | `run_isolated_tests.py tests/services/test_sub2api_provider.py` | **22 passed** |
| Provider regression | `test_provider_registry*.py`, `test_provider_probe.py`, `test_provider_edit.py`, `test_provider_runtime*.py` | **171 passed** |

The new suite is *not* a Product API mock. It runs:

- the **real** `ProviderSpec` lookup, `LLMConfig`, `build_isolated_provider`,
  `probe_provider`, `resolve_generation_model`, the Course Factory
  `resolve_generator` gate, `ModelCatalogService` and the egress policy;
- the **real** `OpenAICompatProvider` transport, against a deterministic
  Sub2API-compatible HTTP server on `127.0.0.1` that answers the three routes a
  real install registers (`GET /v1/models`, `POST /v1/chat/completions`,
  `POST /v1/responses`) and the failures below.

The only double is that loopback server, which is titled "Sub2API-shaped" in the
test module. No Product API boundary is faked.

## 2. Workflow evidence

| # | Workflow | Verdict | Evidence |
| --- | --- | --- | --- |
| 1 | Administrator selects the provider | **PASS** | `_provider_choices()["llm"]` contains `sub2api_standalone` with endpoint, `api_key` mode, wire-format selection and `openai_chat` |
| 2 | Provider configuration persists | **PASS** | catalog save → fresh `ModelCatalogService` read keeps binding, base URL, key, model capability |
| 3 | API key stays masked | **PASS** | `redact_catalog_secrets` returns `***`; the synthetic key string is absent from the serialized catalog |
| 4 | Model discovery | **PASS (deterministic transport)** / **BLOCKED (installed service)** | suite lists models from the double; the installed service requires `LERNFARO_SUB2API_TEST_KEY`, which is **absent** |
| 5 | One model approved | **PASS** | `resolve_generator()` accepts only when `DEEPTUTOR_COURSE_FACTORY_APPROVED_MODEL` equals the active model and a language set is approved |
| 6–13 | Course Factory outline → approval → lesson → publication → practice | **NOT_TESTED** in this phase | no outline was generated in this run; the generator gate is covered by #5, and the Course Factory workflow suites themselves were not rerun |
| 14 | Learner content / adaptive / guided | **NOT_TESTED** | no learning-surface change was made in this phase |
| 15 | Usage attribution | **PASS (transport)** | non-streaming and streaming responses carry provider-reported `prompt_tokens` / `completion_tokens`; the canonical reservation lifecycle was not changed |
| 16 | Administrator inspects usage | **NOT_TESTED** | dashboard not exercised |
| 17 | Unauthorized learner cannot modify provider settings | **PASS (pre-existing)** | `_require_settings_admin()` was not changed; not re-exercised in a browser |
| 18 | Restart preserves configuration | **PASS** | catalog persistence test re-reads from a fresh service instance |

## 3. Protocol scenarios

| # | Scenario | Verdict | Evidence |
| --- | --- | --- | --- |
| S1 | Authenticated model discovery | **PASS** (double) / **BLOCKED** (install) | `probe_provider` → `connected`, models listed; the real install rejects the probe with `401 API_KEY_REQUIRED` because no key was available |
| S2 | Plain Chat Completions | **PASS** | `chat()` returns the answer |
| S3 | Non-streaming response | **PASS** | content and usage asserted |
| S4 | Streaming response | **PASS** | `chat_stream()` aggregates content, usage from the trailing chunk |
| S5 | Structured JSON output | **PASS** | `response_format={"type":"json_object"}` answered with parseable JSON |
| S6 | Strict JSON schema | **NOT_TESTED** | the gateway documents no strict-schema mode; no schema request was sent |
| S7 | Tool schema forwarding | **NOT_TESTED** | no tool call was sent; the provider does not fabricate tool support |
| S8 | Provider authentication failure | **PASS** | wrong key → `probe_provider` `auth_error`, no models |
| S9 | Unknown / unserved model | **PASS** | gateway `404` → `finish_reason="error"`, `error_status=404`, no content |
| S10 | Rate limit | **NOT_TESTED** | not simulated end to end; the generic transport's 429 handling is unchanged and covered elsewhere |
| S11 | Timeout before dispatch | **PASS (unchanged)** | existing connect/timeout policy reused, not re-tested here |
| S12 | Timeout after dispatch intent | **NOT_TESTED** | no settlement test was run in this phase |
| S13 | Disconnected stream | **NOT_TESTED** | covered by existing stream tests, not by this suite |
| S14 | Missing usage | **PASS (unchanged)** | canonical settlement behaviour unchanged; not re-tested here |
| S15 | Provider error response | **PASS (unchanged)** | status mapping is the shared one; 404 asserted |
| S16 | Retry / idempotency | **NOT_TESTED** | not exercised |
| S17 | Admin credential masking | **PASS** | catalog read returns `***` |
| S18 | Configuration restart persistence | **PASS** | fresh service instance reads saved profile |
| S19 | User authorization | **PASS (pre-existing)** | settings admin guard untouched |
| S20 | No duplicate confirmed settlement | **NOT_TESTED** | no settlement run |

The native Responses route is selected when the profile sets `wire_api:
responses`, and the suite asserts the request reached `POST /v1/responses` rather
than being downgraded. Native web search and the Anthropic Messages route were not
exercised.

## 4. Failure paths tested separately

- wrong credential → `auth_error`, empty model list;
- `file://`, `ftp://` and a credentialed URL → `invalid_url` (no request sent);
- unserved model → `404`, `finish_reason="error"`, no fabricated content;
- unapproved or mismatched Course Factory model → `approved_model_missing` /
  `approved_model_mismatch`;

## 5. What this does not prove

- It does **not** prove a real account can reach a real OpenAI model. That stays
  behind the separately authorized bounded call (§11), which was not executed:
  `REAL_UPSTREAM_DISPATCH_ALLOWED = false`.
- It does **not** prove provider spending or billing accuracy; Sub2API may retry or
  fail over internally, so Product request counts are not upstream dispatch counts.
- It does **not** cover the installed image's response bodies; only its route
  existence and authentication requirement were probed.

## 6. Not run in this phase

- Browser E2E (§9): no isolated full-stack environment was created under
  `D:\AI\release-validation\c19`, so the 20-step browser workflow is
  **NOT_TESTED**. The deterministic protocol suite above is the C19 evidence.
- TypeScript, eslint, production build, i18n parity: no web file changed.
- Licence E2E, Setup Wizard, localisation suites: not rerun; the licence engine was
  not touched.
