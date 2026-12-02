# C19-R3 — Sub2API model catalog

## Owner-reported candidates (exactly twelve)

`gpt-6`, `gpt-6-astra`, `gpt-6-sol`, `gpt-6-luna`, `gpt-6.1-sol`,
`gpt-6.1-terra`, `gpt-6.2-sol`, `gpt-6.2-astra`, `gpt-5.6`, `gpt-5.6-sol`,
`gpt-5.6-terra`, `gpt-5.6-luna`.

These are recorded in
`deeptutor/services/config/sub2api_model_candidates.py` as
installation-scoped candidates for the native `sub2api_standalone` provider.
The module is not imported by any runtime path: it does not add profiles, does
not alter the default catalog and cannot dispatch a call. Operators can use the
exact identifiers with the existing model editor for a Sub2API profile.

## Per-model metadata

| Field | Status |
| --- | --- |
| Requested model id | exactly the owner's identifier |
| Qualification | `owner_reported` |
| Discovery (`GET /v1/models`) | `not_verified` |
| Chat Completions / Responses | `unknown` |
| Streaming / tools / JSON output / strict schema | `unknown` |
| Reasoning controls / usage reporting | `unknown` |
| Pricing / context window / tokenizer bounds | `unknown` — not inferred from names |

`qualify_sub2api_candidate()` exists for a future verified observation:
it records only named fields and leaves everything else `unknown`. A test
(`deeptutor/learning/tests/test_sub2api_model_candidates.py`, 3 passed) pins
the exact twelve identifiers and asserts no capability is claimed.

## Discovery attempt (read-only)

* `GET http://127.0.0.1:8080/v1/models` with a key read from the live
  instance's `api_keys` table (never printed): **401**. The stored key is not
  accepted by the live instance.
* C19-R1 team discovery: **403 `INSUFFICIENT_BALANCE`**.
* Status: **BLOCKED / not verified**. No model is called unsupported merely
  because discovery is incomplete; the owner-reported list stays a manual
  candidate list.

No pricing, token limit or tokenizer guarantee was invented. No live paid
generation call was made (`REAL_UPSTREAM_DISPATCH_ALLOWED=false`).
