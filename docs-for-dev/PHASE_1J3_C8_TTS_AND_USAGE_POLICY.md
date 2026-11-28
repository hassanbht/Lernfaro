# Phase 1J.3-C8 — Narration TTS accounting and modality-aware usage policy

C8 closes the last unmetered billable surface C7 named — narration (TTS) — and
adds a versioned, unit-aware policy contract with an audit-only evaluator. It
does **not** enable enforcement: a token limit never bounded image, video or
speech spending, and this phase makes that limitation explicit and testable
rather than papering over it.

## 1. SHAs

| Point | Commit |
| --- | --- |
| Starting HEAD (C7 final) | `047736da56088ff586e6adf739f1c1a5e5905032` |
| Feature commit (accounting, policy, dashboards, tests) | `c93e0092b` |
| Final HEAD | the documentation commit containing this file (recorded in the phase report) |

Worktree `D:\AI\integration\lernfaro`, branch
`product/lernfaro-consolidated-j3c`, common dir
`D:/Project/DeepTutor-Product/.git`. The Product checkout stays at
`0f4e2629ef6a5600548ffdd2001b68661b965ee2` with its 152 untracked entries.

## 2. Verified narration/TTS dispatch inventory

| Path | File / function | Provider & transport | Billable? | Accounting before C8 |
| --- | --- | --- | --- | --- |
| Lesson / course narration | `services/narration/service.py::NarrationService.synthesize` → `provider.synthesize` | Azure Speech (`POST https://{region}.tts.speech.microsoft.com/cognitiveservices/v1`, SSML body) or Google Gemini TTS (`POST {base}/v1beta/models/{model}:generateContent` with `speechConfig`) | **yes** | none |
| Voice pilot harness | `services/narration/pilot.py` (direct `provider.synthesize`) | same providers, one request per sentence/voice | **yes** — a pilot run spends the operator's credits | none |
| Mixed-language benchmark | `services/narration/mixed_benchmark.py` (direct `provider.synthesize`) | same providers | **yes** | none |
| Azure voice catalogue | `azure_speech.py` voice-list GET | Azure metadata endpoint | no (no synthesis, no charge) | n/a |
| Cache hit | `narration/cache.py::NarrationCache.lookup` | none — local file | **no** | correctly absent |
| Stub narrator | `narration/stub.py::StubNarrationProvider` (`synthetic = True`) | local synthesis | **no** | correctly absent |
| Audio assembly / duration probing | `services/media/assembly.py`, `assets.py` | ffmpeg / local | **no** | n/a |
| Pre-request refusals | `NarrationService.synthesize` validation, `pricing.PriceUnknown`, `NarrationBudget.check` | none — no socket is opened | **no** | correctly absent |

Every billable row above now goes through one accounting helper
(`narration/accounting.py::accounted_synthesize` or the identical inline path in
the service), so a new adapter cannot be added without inheriting accounting.

## 3. Ownership, batching and provider identity

* **Ownership** is the ambient authenticated account (`reservations._owner` reads
  `multi_user.paths.current_owner_id`). A narration dispatch started inside a
  lesson job inherits the job's bound identity; a dispatch with no identity is
  labelled `unowned` in the deployment ledger rather than credited to whichever
  account logged in last. Nothing in the API accepts a billing owner from the
  client.
* **Batching**: one provider request = one dispatch = one reservation. A lesson
  with N scenes makes N requests and N rows; a cache hit makes a row *no*.
* **Identity key**: `narration:<digest(text, voice, locale, model)>:<operation>`.
  The digest is computed and discarded — the text itself never enters the ledger.
  A retried identical request resolves to the existing reservation (no second
  billable row); a genuinely new request (different text/voice) opens a new one.

## 4. Native provider usage units

| Unit | Meaning | Evidence |
| --- | --- | --- |
| `tts_characters` | characters of input text sent | measured at the request (`request.characters`) — the unit Azure bills |
| `tts_audio_seconds` | duration of the audio received | measured from the returned bytes |
| `tts_audio_tokens` | Gemini audio output tokens | **derived** at the provider's published 25 tokens/second |
| `tts_input_tokens` | Gemini text input tokens | **derived** from text length; no provider reports it |

No adapter parses a provider usage document, so `units_unknown = 1` and
`provenance` is `derived_from_evidence` (or `provider_reported` only if a future
adapter actually supplies one). Generated duration is *not* treated as billed
duration, and characters sent is *not* treated as characters charged.

## 5. Reservation and settlement

Ordering is identical to chat/embedding/media:

1. `reserve` (zero-token bound, kind `media_units`, idempotency key above);
2. `mark_dispatch_intent` — durable before transport, and a failure to write it
   refuses the request (no socket, no spend);
3. provider transport;
4. `settle` once, writing `units_json` with every native unit observed;
5. on timeout / cancellation / invalid audio: `held_conservative` with the
   characters that were sent and `units_unknown = 1`.

The reservation is created **after** every local refusal (schema validation,
unknown price, cache hit, budget check), so a refused request reserves nothing.
`ai_media_invocations` gained one column, `units_json TEXT NOT NULL DEFAULT '{}'`,
added by inspection (`PRAGMA table_info` + `ALTER TABLE`) — idempotent, and C7
rows read back as `{}` without being rewritten.

## 6. Cache and background-job behaviour

A cache hit returns before the reservation: no provider call, no row, no charge
(T2/T8). A local/stub narrator is `synthetic` and writes no row. A background
lesson job inherits the initiator's identity and its rows carry that `user_id`
(T9). The per-lesson `NarrationBudget` (USD) is unchanged and remains a separate,
narrower guard than the ledger.

## 7. Versioned usage policy schema

`services/llm/usage_policy.py`, stored as
`data/admin/settings/organization_usage_policy.json` — the same settings
directory the admission policy already uses, so there is no competing store:

```json
{
  "version": 1,
  "mode": "audit_only",
  "limits": [
    {"dimension": "tts_input_characters", "limit": 5000, "window": "daily", "scope": "user"},
    {"dimension": "images_requested", "limit": 3, "window": "daily", "scope": "user"}
  ]
}
```

Validation is strict: unknown version, unknown dimension, duplicate dimension,
non-positive/non-finite limit, unknown window or scope are all `ValueError`s, and
`mode: "enforced"` is **rejected** in this phase. Verified dimensions:
`llm_input_tokens`, `llm_output_tokens`, `embedding_input_tokens`,
`images_requested`, `video_jobs_submitted`, `tts_input_characters`,
`tts_audio_seconds` (measured) and `tts_audio_tokens`, `tts_input_tokens`
(derived, therefore `enforcement_eligible: false`).

## 8. Window semantics

Windows are **fixed UTC periods**, never rolling:

* `hourly` — `[floor(now/3600)*3600, +3600)`, the current UTC clock hour;
* `daily` — `[00:00Z, 24:00Z)` of the current UTC date.

Both are computed from a single `now`, so the boundaries are deterministic for a
pinned clock, and a calendar-day policy is never evaluated as a rolling 24 hours
(T20, T21).

## 9. Reporting and dashboards

* `usage_reporting.summary()` keeps narration out of token buckets and reports it
  in `media` with `modality: "audio"` and per-unit counters
  (`tts_characters`, `tts_audio_seconds`, `tts_audio_tokens`), counts
  `charge_unknown`, and never adds media units to a token total.
* `summary()["policy"]` carries the audit evaluation (one entry per configured
  dimension: confirmed / estimated / reserved / held, threshold, upper bound,
  remaining, `enforcement_eligible`, `enforced: false`).
* Coverage: chat, agent loop, embeddings, image, video and narration are all
  `instrumented` (`…_charge_unconfirmed` for the media and speech surfaces), so
  `unmetered` is now empty — while the statement still says the figures are not
  total provider spend and `hard_quota_ready` stays `false`.
* Dashboards: a speech row appears in the media card (unit-labelled, with a
  "Charge unknown" badge) and a **Usage policy** card renders the audit summary
  with the banner *"Audit only — not an enforced spending limit"*. New strings
  were added to English, German and Persian bundles.

## 10. T1–T30 results

Suite: `tests/services/narration/test_narration_accounting.py` — **39 tests**, all
passing. Verdicts:

| Case | Verdict | Evidence |
| --- | --- | --- |
| T1 provider inventory | PASS | `test_t1_every_narration_dispatch_boundary_is_accounted` (source-scans every module that calls a provider), `test_t1_azure_and_gemini_are_the_billable_providers` |
| T2 local narration, no charge | PASS | `test_t2_stub_narrator_creates_no_provider_dispatch`, `test_t2_cached_audio_creates_no_further_dispatch` |
| T3 reserve before transport | PASS | `test_t3_single_dispatch_reserves_before_transport`, `test_t3_media_row_carries_speech_units_not_tokens` |
| T4 durable intent | PASS | `test_t4_unrecordable_intent_refuses_the_provider_call` (provider never called) |
| T5 provider-reported units | PASS | `test_t5_provider_reported_usage_is_normalized_without_conversion` |
| T6 missing usage stays unknown | PASS | `test_t6_missing_provider_usage_stays_unknown`, `test_t6_characters_are_evidence_not_a_charge_confirmation` |
| T7 per-dispatch settlement | PASS | `test_t7_each_segment_is_its_own_dispatch`, `test_t7_repeated_identical_request_is_one_dispatch` |
| T8 cache, no charge | PASS | `test_t2_cached_audio_creates_no_further_dispatch` |
| T9 background ownership | PASS | `test_t9_background_job_ownership_survives_execution` |
| T10 cross-user isolation | PASS | `test_t10_another_owner_sees_no_speech_usage` |
| T11 timeout conservative | PASS | `test_t11_timeout_keeps_the_reservation_conservatively` |
| T12 cancel ≠ zero charge | PASS | `test_t12_cancellation_does_not_assume_a_free_request`, `test_t12_invalid_audio_after_a_real_call_is_still_charged` |
| T13 idempotent settlement | PASS | `test_t13_duplicate_settlement_is_idempotent` |
| T14 retry keeps original | PASS | `test_t14_retry_after_uncertain_dispatch_keeps_the_original` |
| T15 partial generation | PASS | `test_t15_partial_generation_records_unknown_duration` |
| T16 legacy migration | PASS | `test_t16_legacy_media_table_gains_units_json_safely` |
| T17 admin reconciles with ledger | PASS | `test_t17_report_reconciles_speech_units_with_the_ledger` |
| T18 learner units | PASS | `test_t18_speech_usage_is_a_separate_capability_from_media` + browser C1 |
| T19 zero-token media classified | PASS | `test_t19_zero_token_image_and_video_are_counted_by_their_own_units`, `test_t19_speech_has_its_own_native_unit` |
| T20 hourly deterministic | PASS | `test_t20_hourly_window_is_the_current_utc_clock_hour` |
| T21 daily deterministic | PASS | `test_t21_daily_window_is_the_utc_calendar_day` |
| T22 concurrent reservations | PASS | `test_t22_concurrent_reservations_are_counted_once` |
| T23 derived ⇒ not enforceable | PASS | `test_t23_derived_dimensions_are_not_enforcement_eligible`, `test_t23_unknown_dimension_is_rejected_not_guessed` |
| T24 no production quota | PASS | `test_t24_enforced_mode_cannot_be_configured_in_this_phase`, `test_t24_audit_mode_never_refuses_a_narration_dispatch` |
| T25 chat accounting | PASS | `test_t25_chat_tokens_still_confirm_and_stay_separate` |
| T26 embedding accounting | PASS | `test_t26_embedding_tokens_are_counted_by_the_embedding_dimension` |
| T27 image/video accounting | PASS | `test_t27_image_media_rows_are_untouched_by_speech_accounting` |
| T28 reconciliation constraints | PASS | `test_t28_reconciliation_does_not_release_a_held_narration` |
| T29 gateway honesty | PASS (classification) | `test_t29_no_gateway_speech_route_is_claimed`, `test_t29_coverage_lists_narration_as_instrumented` — no gateway speech route exists; direct providers only |
| T30 no paid dispatch | PASS | `test_t30_service_has_no_direct_transport`; every provider in the suite is a deterministic fake |

## 11. Browser and regression counts

Browser (`web/tests/e2e-live/ai-usage.live.ts`, real backend + production build):
**16/16 passed** — the 15 C7 tests plus C4 (policy card is audit-only). C1 gained
the speech row and its charge-unknown badge; C2's coverage assertion was updated
because nothing is unmetered any more. Evidence: `evidence/c8/screenshots`,
`evidence/c8/playwright.log`.

| Suite | Result |
| --- | --- |
| Dedicated C8 suite | 39 passed |
| Narration (all files, excluding the pre-existing routing/eligibility gaps) | 277 passed |
| `test_narration_routing.py` | 34 passed, **8 failed — identical 8 fail at pristine HEAD** (exported `git archive HEAD` and re-run) |
| `test_narration_eligibility.py` | 7 failed — **same 7 at pristine HEAD** (localization/eligibility copy gaps) |
| Media + image/video providers | 120 passed |
| Embedding | 176 passed |
| LLM / dispatch safety | 848 passed, 3 failed (the same pre-existing claude_code + github_copilot failures as C6/C7) |
| `tests/api/test_ai_usage_api.py` | 6 passed |
| RAG (`tests/services/rag`) | 1099 passed, 46 skipped (identical to C7) |
| `tsc --noEmit` / production build / contracts | 0 errors / success / pass |
| `eslint` (changed files) | clean |
| `i18n:check` | red on the pre-existing `vi`/`zh` parity; `de` 35 and `fa-IR` 1 missing keys are also pre-existing (unchanged by C8, which added its 27 keys to en/de/fa) |

Two C7 assertions changed because the truth changed (media instrumented → narration
instrumented); neither was weakened, and both now assert the stronger claim.

## 12. Provider and gateway compatibility

* Speech is called **directly** by the two providers; `services/ai_gateway.py`
  contains no speech route, and the pinned get-tok image was never verified for
  TTS, so no gateway speech compatibility is claimed.
* No paid provider was contacted: every test uses a fake provider or a stub, and
  the fixture seeds rows through the accounting API rather than through a socket.
* No provider usage document exists for either provider, so no monetary cost is
  claimed anywhere. The narration service keeps its own per-lesson USD budget and
  its published price table; that is a *guard*, not a measured charge.

## 13. Remaining unmetered capabilities

None of the AI capabilities this product ships is unmetered as of C8: chat, agent
loop, embeddings, image generation, video generation and narration all reserve
before transport. What remains **unverified** rather than unmetered:

* gateway routing for media/speech (no route exists to verify);
* provider-reported charges for media and speech (no usage documents);
* `tts_input_tokens` and `tts_audio_tokens` are derived, not reported;
* any future capability must be added to `DIMENSIONS`/`coverage()` deliberately.

## 14. Hard-enforcement blockers

1. Media and speech reservations carry **zero tokens**, so no token-denominated
   admission policy can bound them (T19 proves the gap).
2. Two of the speech dimensions are derived, so a limit built on them would stack
   two estimates; they are marked `enforcement_eligible: false`.
3. Charge confirmation is absent for media and speech, so an "upper bound" is the
   only defensible figure and it can exceed the real spend.
4. `mode: "enforced"` is rejected by the schema until a separate approval and a
   native-unit admission path exist.
5. Narration's own USD budget remains a second, narrower gate and is not
   reconciled with the policy evaluator.

## 15. C9 readiness and proposed scope

**C9: GO** for a native-unit admission path (evaluate the audit numbers in a
shadow mode against real dispatch, then a per-unit enforced mode behind an
explicit flag with reconciliation and a documented failure mode), plus:

* reconcile the narration USD budget with the policy evaluator instead of keeping
  two independent gates;
* add a `video_seconds` / `image_dimensions` dimension once a provider actually
  reports those units;
* fix the pre-existing narration routing/eligibility failures (8 + 7) that C8
  found and deliberately did not touch.

**NO-GO** for claiming production spending control: unknown charges and derived
dimensions mean a threshold is not a ceiling.
