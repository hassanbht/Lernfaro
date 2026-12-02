# C20 — model capability matrix

All entries are owner-reported, not gateway-confirmed. Observed Product runtime
has no connection, active profile, approvals or purposes. Discovery was blocked
because no Product credential was configured; unauthenticated 401 is not a
model failure. `Unknown` is not `No`. Synthetic protocol tests apply to the
transport and fixtures, **not** to any listed live model.

| Exact candidate ID | CONFIGURED | DISCOVERED | SYNTHETIC_PROTOCOL_VERIFIED | LIVE_INFERENCE_VERIFIED | PURPOSE_QUALIFIED |
|---|---|---|---|---|---|
| gpt-6 | No | Unknown | Transport only | No | No |
| gpt-6-astra | No | Unknown | Transport only | No | No |
| gpt-6-sol | No | Unknown | Transport only | No | No |
| gpt-6-luna | No | Unknown | Transport only | No | No |
| gpt-6.1-sol | No | Unknown | Transport only | No | No |
| gpt-6.1-terra | No | Unknown | Transport only | No | No |
| gpt-6.2-sol | No | Unknown | Transport only | No | No |
| gpt-6.2-astra | No | Unknown | Transport only | No | No |
| gpt-5.6 | No | Unknown | Transport only | No | No |
| gpt-5.6-sol | No | Unknown | Transport only | No | No |
| gpt-5.6-terra | No | Unknown | Transport only | No | No |
| gpt-5.6-luna | No | Unknown | Transport only | No | No |

Provider identity: no configured Product connection; observed gateway is the
Wei-Shaw image identified in the readiness report. Administrator approval and
configured purposes: none in the observed runtime. For every candidate, live
Chat, Responses, streaming, JSON, strict schema, tools, context, pricing and
usage receipt behavior are unknown.

Fresh isolated tests: `test_sub2api_provider.py`,
`test_sub2api_protocol_matrix.py`, `test_gateway_retry_safety.py`, and
`test_provider_probe.py`: **105 passed** with real upstream dispatch disabled.
They cover synthetic Chat, explicitly selected Responses, streaming, JSON and
schema forwarding, tools, 401/429 and error mapping, timeout, cut stream, missing
usage, conservative settlement, approval and concurrent reservations. Synthetic
403 behavior also has C19-R7 browser fixture evidence; it does not prove a real
gateway's 403 semantics. C19-R7 authenticated two-user accounting evidence is
separate and synthetic. No live model feature is inferred.
