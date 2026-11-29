# Lernfaro model-bound qualification

What a pre-dispatch input-token bound can be built from, per provider/model/protocol,
and what the Product's current estimate actually is.

The short version: `tiktoken` is available offline here, so a real bound exists for
documented OpenAI model families — but `len(str(messages)) / 3.5` is **not** a bound.
It ignores tool schemas entirely and under-counts non-Latin scripts.

Everything below is measured, not assumed: `deeptutor/services/llm/model_bounds.py`
and `tests/services/llm/test_model_bounds.py` (Q1–Q10).

---

## 1. The tuple

A bound is only meaningful for the exact combination:

```
provider + model + endpoint/protocol + serialization path + tokenizer/version + gateway config
```

`model_bounds.qualify(provider=…, model=…, protocol=…)` therefore records all three and
refuses to generalise. Two rules follow directly from the C11 brief:

* A provider **family** is never qualified from one member. Each model resolves its own
  encoding (Q1b).
* A **gateway** protocol is `CONDITIONALLY_ELIGIBLE` even when the encoding is known,
  because the payload the provider receives is chosen by the gateway (Q8).

## 2. Verdicts

| Verdict | Meaning here |
| --- | --- |
| `QUALIFIED` | a documented encoding exists for this model **and** the counted request is the Product's own serialization over a direct protocol |
| `CONDITIONALLY_ELIGIBLE` | the encoding is known but the serialized shape is not the Product's (gateway), so the count is a lower bound on the real payload |
| `UNVERIFIED` | no documented tokenizer for this model family; a character ratio is not a substitute |
| `NOT_ELIGIBLE` | no count-based ceiling exists to enforce on this protocol |

`Qualification.universal` is always `False` and `Bound.scope` is always
`fixture_set_verified`. Passing this fixture set is not a proof of a universal bound
(Q10), and the type says so rather than leaving it to prose.

## 3. Encodings

`tiktoken` in this environment loads both `o200k_base` and `cl100k_base` **without
network access** (verified: no `TIKTOKEN_CACHE_DIR`, both encoders construct offline).
That is the precondition for any of this to be evidence rather than intent; where the
cache is absent, `EncodingUnavailable` is raised and the model stays unqualified
instead of silently falling back.

| Model prefix | Encoding | Basis |
| --- | --- | --- |
| `gpt-4o*`, `gpt-4.1*`, `gpt-4.5*`, `gpt-5*` | `o200k_base` | documented model-family encoding |
| `o1*`, `o3*`, `o4*` | `o200k_base` | documented model-family encoding |
| `text-embedding-3*`, `text-embedding-ada*` | `cl100k_base` | documented model-family encoding |
| `gpt-3.5*`, `gpt-4` | `cl100k_base` | documented model-family encoding |
| anything else (`qwen3:8b`, `lernfaro-r8-mini`, …) | **none** | `UNVERIFIED` |

The basis column is deliberately weak: the *encoding* is proven by measurement, but
"this provider uses this encoding" is a documented property that this repository cannot
verify offline. A gateway alias that hides the upstream model cannot be resolved at
all, and must not borrow an encoding from a neighbouring family (Q4, Q5).

## 4. What is counted

`serialize_request()` builds a deterministic JSON envelope (`sort_keys=True`,
`ensure_ascii=False`, no whitespace) over the messages, the tool schemas and the
structured-output schema, then the bound adds:

```
bound = counted_tokens
      + 8                                  (request priming)
      + 4 × (messages + tools)             (per-item framing)
      + 1024 × images                      (the existing multimodal allowance)
```

Framing is added after counting, so it can only widen the bound. It is an allowance,
not a measurement, and `test_the_framing_allowance_is_additive` pins it.

Why not `str(messages)`: Python's repr of a dict is not what goes on the wire, so
counting it would produce a number that describes nothing. Why not the provider's exact
wire format: it is not observable offline, and the gateway may change it.

## 5. Measured results

`gpt-4o-mini`, two messages (system + user), `o200k_base`:

| Fixture | chars | counted | bound (+framing) | Product estimate | estimate ≥ counted? |
| --- | --- | --- | --- | --- | --- |
| English | 68 | 36 | 52 | 43 | yes |
| German | 74 | 36 | 52 | 45 | yes |
| Persian | 61 | **43** | 59 | **41** | **NO** |
| English ×40 | 2759 | 582 | 598 | 812 | yes |
| English + one tool schema | 74 | **74** | 90 | **28** | **NO** |

`gpt-4.1-nano`, `gpt-5.1` and `o3-mini` produce identical counts for the same fixtures
(same encoding); `text-embedding-3-small` (`cl100k_base`) counts the Persian fixture at
64 tokens, where the estimate says 41 — a 36 % under-count.

Three findings, each of which is a reason not to enforce on the current estimate:

1. **Tool schemas are invisible to the estimate.** The estimate counts the message
   string only, so a request carrying one tool definition is counted at 28 tokens
   against 74 actual. Nothing about a tool call is unusual; this is the ordinary case
   for the agent loop.
2. **Persian is under-counted.** 41 estimated against 43 counted with a system message,
   and 26 against 32 in the single-message fixture (a 23 % shortfall). `3.5` is a Latin
   characters-per-token average; a script that packs more tokens per character makes the
   estimate an under-count, and Persian is a first-class learner language for this
   product.
3. **Long Latin text is over-counted** (812 vs 582), which is safe but wasteful — a
   reservation built on it would refuse requests that fit.

So the C10 verdict for `llm_input_tokens` — `CONDITIONALLY_ELIGIBLE` — is correct, and
the condition is now specific: *qualified per encoding, unqualified for the estimator.*

## 6. Output tokens

`assess_output_cap()` separates two questions that are easy to conflate:

| Question | Answerable offline? | Result |
| --- | --- | --- |
| Does the Product set the right parameter name for this family? | yes | `max_completion_tokens` for `o*`/`gpt-4o`/`gpt-5+`, `max_tokens` otherwise (via the existing `config.get_token_limit_kwargs`) |
| Does the provider honour it? | **no** | `adherence_verified=False`; verdict is `CONDITIONALLY_ELIGIBLE` at best |

Nothing here is ever `QUALIFIED`: a request parameter is a request. A provider that
ignores the cap, a reasoning-token overrun, or a gateway internal retry all produce
output beyond the requested ceiling, and none of them can be ruled out without a paid
call — which this phase does not make. On a protocol where no cap can be set at all,
the verdict is `NOT_ELIGIBLE` (Q7).

The concrete negative cases the brief lists are therefore **not modelled as passing
cases**: `test_q07` covers the unsettable cap, and the remaining ones (ignored cap,
rewritten model, internal failover, missing usage, termination before final usage) are
recorded as unverified rather than asserted.

## 7. Gateway and failover

| Behaviour | Effect on a bound |
| --- | --- |
| Rewrites the request (system prompt injection, tool normalisation) | count is a **lower** bound on the real payload |
| Retries or fails over internally | one installation claim, two provider calls |
| Remaps an alias to a different upstream model | encoding may differ from the alias's family |
| Streams and terminates early | output usage may never be reported |

None of these are observable from inside the Product today. That is why the tuple
carries `protocol`, and why a gateway protocol cannot be `QUALIFIED`.

## 8. What would make a tuple enforce-ready

1. The gateway's serialized payload is observable, or the gateway is bypassed for the
   qualified path.
2. The encoding is confirmed against a provider-reported prompt-token count for **one**
   real request per tuple (a paid call, deliberately out of scope).
3. The deployment's model mapping is pinned, so an alias cannot silently change the
   upstream model.

Until then, the smallest honest statement is the one the code makes: a bound exists for
these encodings, it is a fixture-set measurement, and the production estimate is not it.

## 9. Tests

Q1–Q10 in `tests/services/llm/test_model_bounds.py`, plus
`test_the_framing_allowance_is_additive`. All pass. The suite asserts the *under-count*
explicitly, so a future change that makes the estimator safe would fail the test and
force the documentation to be corrected rather than quietly stale.

---

## 10. C12: wired into the reservation path

The bound is no longer a standalone capability. `reservations.bound_for_request()` calls
`token_measurement.measure_input()`, which counts the serialization with the model's
encoding and hands back the figure the reservation uses:

```
reserved_input_tokens = max(chars/3.5 ratio, tokenizer bound)
```

Taking the maximum is what makes the change safe in one direction: a request that fitted
before still fits, while the two measured pathologies (the Persian under-count and the
invisible tool schemas) can no longer reach the reservation.

| Property | C11 | C12 |
| --- | --- | --- |
| Tokenizer used | in tests only | on every dispatch that passes through `CallMeasurement` |
| Tool schemas | counted in a fixture, never in a real request | counted when the seam has the provider kwargs (both instrumentation seams do) |
| Provenance | a dataclass in a test module | persisted in `ai_reservations.detail_json.estimate` |
| Provider-confirmed | not claimed | still not claimed — `provider_confirmed` is a constant `False` |
| Gateway mapping | documented | recorded: `resolved_model`, `gateway_mapping_changed_model`, and exact → partial provenance |
| Embedding path | measured by a helper | **unchanged**: `embedding/accounting.py` still builds its own bound (deliberate scope boundary) |

What did **not** change: the qualification verdicts. A gateway protocol is still
`CONDITIONALLY_ELIGIBLE`, an unknown family is still `UNVERIFIED`, and output caps are
still conditional because adherence is unverifiable offline. C12 made the numbers reach
the reservation; it did not make them into guarantees.
