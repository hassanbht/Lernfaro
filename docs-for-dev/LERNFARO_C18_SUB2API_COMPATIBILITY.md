# Lernfaro — C18 Sub2API Compatibility Audit

Status: **SUPERSEDED for provider integration by C19**. This audit describes the
C18 state, where Sub2API was only a configuration label on the generic
gateway. Since then `deeptutor/services/provider_registry.py` carries a dedicated
provider entry (`sub2api_standalone`) over the same OpenAI-compatible transport:
see `docs-for-dev/LERNFARO_C19_SUB2API_ARCHITECTURE.md`. The old
`gateway_type = "sub2api"` label below still exists and is still
configuration-only.

Reference: <https://github.com/Wei-Shaw/sub2api>

## 1. What the source actually contains

| Surface | Finding |
| --- | --- |
| `deeptutor/services/ai_gateway.py` | `GatewayType = Literal["direct", "sub2api", "tokenrouter"]` and `_TYPES = {"direct", "sub2api", "tokenrouter"}` — two lines, no branching on `"sub2api"` |
| Transport | `GatewaySettings(protocol="openai_chat_completions")`; every non-`direct` type goes through the same OpenAI-compatible chat-completions client with `base_url` + `credential` |
| Validation | A shared-gateway URL must be HTTPS unless loopback, must not embed credentials/query/fragment, must not be a literal RFC1918/link-local address; TLS verification cannot be disabled; four explicit timeouts, `enabled_models`, `model_mapping` |
| Secrets | `public_dict()` masks `credential` as `********`; saving the sentinel keeps the stored secret |
| Admin UI | Gateway settings page accepts the type; no Sub2API-specific field, status card or diagnostic |
| Compliance | `git grep -i "ADMIN_COMPLIANCE_ACK\|COMPLIANCE_ACK"` → **0 matches**. No acknowledgement gate exists, none was added |
| Dedicated adapter | None. No model discovery, no Sub2API error mapping, no `/v1/models` call, no account/group handling |
| Accounting | Whatever the generic transport records: usage from the response when present, conservative reservation settlement, no Sub2API-specific semantics |
| Tests | `tests/services/test_ai_gateway.py::test_tls_cannot_be_disabled_for_a_shared_gateway` uses `sub2api` purely as an example of a shared gateway type (9 tests in that file, all passing) |

So the three things the brief asks to keep distinct are:

- **A. Native OpenAI-compatible provider** — implemented and tested (direct type,
  per-installation provider configuration, structured output, streaming).
- **B. get-tok (`tokenrouter`)** — implemented and tested against the pinned local
  gateway, including tool-schema forwarding, structured output, deadlines and
  conservative reservations.
- **C. Dedicated Sub2API** — *not implemented*. `sub2api` is a label that reuses
  A's transport.

## 2. What a real Sub2API integration would need

Sub2API is an OpenAI-compatible *account multiplexer*: a client authenticates with
an `sk-…` key issued by a Sub2API deployment, addresses `/v1/chat/completions`
(and `/v1/models`), and the service routes to upstream accounts. That is close
enough to A that the generic transport can reach it, which is exactly why the
label exists — and exactly why the label must not be read as an integration.

Missing components, in the order a minimal implementation needs them:

1. **Provider profile** in `deeptutor/services/ai_gateway.py`: when
   `gateway_type == "sub2api"`, require `base_url` + `credential`, expose the
   deployment's `GET /v1/models` as the model source, and keep the existing
   `enabled_models` + `model_mapping` as the approval layer above it.
2. **Error mapping**: Sub2API surfaces upstream failures through the OpenAI error
   envelope. The Product needs its own mapping for `401` (key rejected, never
   retried), `402/429` (quota/rate — hold the reservation, do not confirm),
   `5xx` (ambiguous dispatch → conservative hold, no duplicate dispatch), and
   model-not-found (refuse before dispatch).
3. **Usage accounting**: reuse the existing ledger rules; Sub2API may omit
   `usage` entirely, which is the `unknown usage` path that already exists. No
   new accounting semantics.
4. **Admin surface**: a Sub2API card that shows the deployment origin, key state
   (masked), model count and last probe — no key echo.
5. **Compliance acknowledgement**: a gate is *required by C18 policy* before any
   Sub2API deployment is treated as supported. Nothing exists today; the gate
   must be added with the integration, must default to "not acknowledged", and
   must never be set automatically by code or by an agent.
6. **Tests**: S1–S18 against a deterministic local mock (config, URL validation,
   auth header, model list, plain chat, structured output, streaming, timeout,
   invalid key, unsupported model, missing usage, hold settlement, restart
   persistence, secret masking, non-admin refusal, diagnostics, no duplicate
   dispatch, isolation from the tokenrouter profile).

## 3. Acceptance checks S1–S18

Only the checks that exist for the generic transport were run; the rest are not
claimed.

| Check | Status | Basis |
| --- | --- | --- |
| S1 Provider configuration | **PARTIAL** | `gateway_type: "sub2api"` is accepted and stored; no Sub2API-specific validation |
| S2 Endpoint validation | **PASS (shared rules)** | HTTPS/loopback/private-IP rules apply to every shared gateway |
| S3 Authentication header handling | **PARTIAL** | Bearer credential is sent by the generic transport; not verified against a Sub2API deployment |
| S4 Model discovery / static mapping | **PARTIAL** | Static `enabled_models` + `model_mapping` exist; no discovery |
| S5 Plain chat request | **NOT_TESTED** | No Sub2API instance was contacted |
| S6 Structured output | **NOT_TESTED** | Generic path supports it; Sub2API not exercised |
| S7 Streaming | **NOT_TESTED** | Generic path supports it; Sub2API not exercised |
| S8 Provider timeout | **NOT_TESTED** | Timeouts are configured, not exercised against Sub2API |
| S9 Invalid credentials | **NOT_TESTED** | No Sub2API key existed |
| S10 Unsupported model | **NOT_TESTED** | — |
| S11 Missing usage | **NOT_TESTED** | Generic unknown-usage path exists |
| S12 Conservative reservation settlement | **NOT_TESTED** | Ledger rules exist; Sub2API path unexercised |
| S13 Config survives restart | **PASS (generic)** | `save_gateway_settings`/`load_gateway_settings` tests |
| S14 Secrets never appear in responses | **PASS (generic)** | `test_the_public_view_never_returns_the_credential`, C18 licence checks |
| S15 Unauthorized user cannot configure credentials | **PASS (generic)** | settings routes require an admin token (`tests/multi_user`) |
| S16 Admin status and diagnostics | **PARTIAL** | Generic gateway status only |
| S17 No duplicate dispatch after ambiguous failure | **PASS (ledger level)** | C17 `T11`/`T12` — reservation id does not double-settle |
| S18 Gateway and direct provider isolation | **PASS (generic)** | type-gated settings; direct providers do not read gateway credentials |

## 4. Compliance boundary

- No Sub2API terms were acknowledged, and no consent flag was written.
- No third-party Sub2API credentials were used; no Sub2API instance was contacted.
- No paid provider was called, no billing guarantee or hard quota was enabled.

## 5. Recommendation

Keep `sub2api` as a **configuration label only** until the owner authorises a
real integration. It is technically small (one provider profile, error mapping,
one admin card, one mock-backed suite), but it is a *new provider contract*, not
a relabelling, and it carries a compliance prerequisite that only the owner can
accept.

Classified **PLANNED**; the inventory lists it as such and the release matrix
does not advertise Sub2API support.
