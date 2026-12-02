# C19-R4 — Sub2API model configuration

## Status: PARTIAL

The Product uses its existing `model_catalog.json` and Settings model editor;
no global OpenAI catalog entry or second configuration architecture was added.

## Runtime candidate list

When the Settings provider is `sub2api_standalone`, the model discovery control
appends these provider-scoped **owner-reported candidates** if live discovery
does not already return them:

`gpt-6`, `gpt-6-astra`, `gpt-6-sol`, `gpt-6-luna`, `gpt-6.1-sol`,
`gpt-6.1-terra`, `gpt-6.2-sol`, `gpt-6.2-astra`, `gpt-5.6`, `gpt-5.6-sol`,
`gpt-5.6-terra`, `gpt-5.6-luna`.

The picker labels them **Owner-reported candidate**. Administrators can still
enter a corrected model identifier manually and use the existing active-model
and approval configuration. The candidate list is de-duplicated against any
live `/v1/models` result and never affects other providers.

## Qualification matrix

| Field | All twelve candidates |
| --- | --- |
| Qualification | `owner_reported` |
| Discovery | `not_verified` |
| Chat Completions / Responses | `unknown` |
| Streaming / tools / JSON output | `unknown` |
| Reasoning controls / usage reporting | `unknown` |
| Context, pricing, tokenizer | `unknown` |

No capability is inferred from a model name. `discovered`, `protocol_verified`,
`synthetic_e2e_verified`, and `live_inference_verified` remain distinct states.

## Evidence

* `tests/services/test_provider_probe.py` verifies that an authenticated-discovery
  `401` still returns only explicit owner-reported candidates for Sub2API, and
  that OpenAI does not gain those candidates.
* `tests/services/test_sub2api_provider.py` verifies that a rejected Sub2API
  discovery result is not represented as discovery.
* Focused isolated test run: **122 passed**.

## Live discovery

The live endpoint remains `http://127.0.0.1:8080/v1`; its prior authenticated
read-only discovery outcome is HTTP `401`. This phase made no credential,
account, quota, balance, OAuth, database-volume, or dispatch change. Live model
discovery is therefore **BLOCKED**, while manual configuration remains usable.
