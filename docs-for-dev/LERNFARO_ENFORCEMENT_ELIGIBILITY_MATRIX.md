# Lernfaro enforcement eligibility matrix

One row per configured policy dimension, judged against the code that actually
runs. The four verdicts mean:

- **ELIGIBLE** — a per-owner transactional admission decision can be made from
  numbers that exist and are exact before dispatch.
- **CONDITIONALLY_ELIGIBLE** — the numbers exist but rest on an estimate whose
  accuracy is unproven for the routed model, or on a correlation the Product
  cannot yet check.
- **NOT_ELIGIBLE** — no defensible number exists before dispatch.
- **UNVERIFIED** — the code path exists but this phase could not exercise it.

Eligibility is about a **count**, never about money. A dimension marked ELIGIBLE
supports a cap on its own unit; none of them supports a spending ceiling.

---

## `llm_output_tokens` — ELIGIBLE (per owner)

| Field | Value |
| --- | --- |
| Capability | chat, agent loop, deep_solve, mastery, immersive reading, video lesson (all LLM turns) |
| Provider/model | any; `requested_model` and `actual_model` are recorded separately |
| Native unit | output tokens |
| Requested unit before dispatch | the request's `max_tokens` — a real, enforced provider parameter |
| Provider-confirmed usage | reported usage where the provider sends it; otherwise unknown |
| Provable pre-dispatch upper bound | **yes**: the provider cannot generate more than `max_tokens` |
| Reservation strategy | reserve the cap; settle at the reported or estimated figure |
| Cancellation | a cancelled turn settles at what was generated, which is ≤ the cap |
| Retry/failover | each attempt is its own reservation; a retry re-reserves |
| Per-user atomicity | **yes** — one file, one `BEGIN IMMEDIATE` |
| Installation-wide atomicity | **no** — see the atomicity design |
| Unknown usage | row keeps its conservative charge; the dimension becomes indeterminate, never zero |
| Hard-enforcement eligibility | **eligible after the C11 estimator work**; a cap reserves more than it spends, which is the safe direction |
| Remaining blocker | an unbounded call (`max_tokens` absent) must be refused by an enforcing gate, which the C5 contract already encodes as `unbounded_output_cap` |

## `images_requested` — ELIGIBLE (per owner, count only)

| Field | Value |
| --- | --- |
| Capability | `imagegen` |
| Provider/model | OpenAI, Gemini image models |
| Native unit | images |
| Requested unit before dispatch | exact — `n` in the accepted request |
| Provider-confirmed usage | number of images returned; a partial failure returns fewer |
| Provable upper bound | **yes**, the requested count |
| Reservation strategy | reserve `n`, settle at `n` observed or fewer |
| Cancellation / retry | a cancelled job released or held conservatively; a retry is a new invocation |
| Per-user atomicity | yes |
| Installation-wide atomicity | no |
| Unknown usage | `units_unknown` → indeterminate |
| Hard-enforcement eligibility | **eligible for a count cap** |
| Remaining blocker | size and quality change the price without changing the count, so this is not a cost ceiling |

## `video_jobs_submitted` — ELIGIBLE (per owner, count only)

Same shape as images: the job count is exact, the job's cost is not. Duration,
resolution and completion are known only after the fact. A job that fails after
submission may still be billed.

## `tts_input_characters` — ELIGIBLE (per owner, count only)

| Field | Value |
| --- | --- |
| Capability | `narration` |
| Provider/model | Azure Speech (per character), Gemini TTS (per token) |
| Native unit | characters of approved text |
| Requested unit before dispatch | exact — `request.characters` |
| Provider-confirmed usage | Azure reports characters billed; Gemini reports tokens |
| Provable upper bound | **yes** for the characters sent |
| Reservation strategy | reserve characters, settle at what was sent |
| Per-user atomicity | yes |
| Installation-wide atomicity | no |
| Hard-enforcement eligibility | **eligible for a count cap** |
| Remaining blocker | Gemini prices tokens, not characters, so a character cap bounds a count across two billing shapes, not a cost |

## `llm_input_tokens` — CONDITIONALLY_ELIGIBLE

| Field | Value |
| --- | --- |
| Native unit | input tokens |
| Requested unit before dispatch | the application's own estimator over the assembled prompt |
| Provable upper bound | **not proven.** `TokenBound` documents input as an estimate; the codebase has no model-specific tokenizer |
| Reservation strategy | reserve the estimate, settle at reported usage; an underestimate is possible |
| Per-user atomicity | yes |
| Remaining blocker | no test in this repository shows the estimator over-counts for the models actually routed; an under-count would over-admit |
| Required evidence | a per-model tokenizer (or a measured over-estimate factor) covering every routed model |

## `embedding_input_tokens` — CONDITIONALLY_ELIGIBLE

| Field | Value |
| --- | --- |
| Capability | `embedding` |
| Native unit | input tokens, no output side |
| Requested unit before dispatch | estimator over the batch |
| Provable upper bound | same estimator caveat, and the Product routes several embedding models with different tokenizers |
| Per-user atomicity | yes |
| Hard-enforcement eligibility | conditionally: a batch cap is enforceable, its accuracy is not proven |
| Required evidence | per-model token counts on a fixed corpus |

## `tts_audio_seconds` — NOT_ELIGIBLE

The duration is produced by the provider. It is measured afterwards from the
decoded bytes (real evidence, not a guess), but nothing exists to reserve before
the call. Shadow verdict: `indeterminate`, reason `no_requested_bound`.

## `tts_audio_tokens` — NOT_ELIGIBLE

Derived from the measured duration at a published rate (25 tokens per second).
A derived number cannot be a pre-dispatch bound, and the published rate is not a
billing document. Shadow verdict: `not_enforceable`, reason `derived_dimension`.

## `tts_input_tokens` — NOT_ELIGIBLE

Derived from characters, and only Gemini bills that way. Same reasoning as above.

---

## Cross-cutting facts

| Question | Answer |
| --- | --- |
| Can any dimension guarantee a maximum spend? | **No.** A count cap constrains a count; price depends on size, quality, duration, model, free tier and provider reporting. |
| Can any dimension be enforced installation-wide today? | **No.** Each owner has an independent SQLite file; summing them is a report. The C10 prototype shows what an atomic authority would look like, and is not wired in. |
| Can a per-owner cap be enforced atomically today? | **Yes**, for the ELIGIBLE dimensions: one file, one `BEGIN IMMEDIATE`, and a reservation that over-counts rather than under-counts. |
| What happens to a dispatch with no usable bound? | It is reported `indeterminate` and, under a future enforcing gate, refused — never counted as zero. |
| Are cached requests counted twice? | No: a cache hit returns before any reservation, and Narration's budget does not charge it. |
| Are retries double-counted? | No: each attempt is its own reservation, and each Narration retry inside one lesson shares one budget object. |
