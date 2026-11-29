# Lernfaro feature reconciliation matrix

Source of truth for ownership decisions between the two lines. Both descends from
DeepTutor `v1.7.1` (`f7aed0744c36c5afef16a4261c31ebee1208cac2`).

* **Product** = `D:\Project\DeepTutor-Product` @ `0f4e2629ef6a5600548ffdd2001b68661b965ee2` (58 unique commits, phases 4.16–4.19).
* **Upstream** = `D:\Project\DeepTutor-Upstream-Phase1J3C` @ `e416c974b4bea2a0da451be46e33b79dbbcb6e73` (branch `product/phase-1j3c-usage-dashboard-reconciliation`, 685 unique commits).
* **Integration** = branch `product/lernfaro-consolidated-j3c`, worktree `D:\AI\integration\lernfaro`, based on the Product HEAD.

Decisions are made from source and tests, not from recency.

| # | Feature | Product | Upstream (1B–1J3) | Survives | Preferred base | Adaptation | Migration risk | Proof | Open |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Branding / installation identity | dedicated brand layer, fork containment, self-update off | upstream identity only | Product | **Product** | none | low | product branding tests | — |
| 2 | Auth and roles | own auth service + audience/adult gate, guardian surfaces dormant | multi-user identity store, first-user admin, org membership | Product auth **+** Upstream's admin/learner role split for usage surfaces | **Product** | map usage authorization onto Product roles | medium | `deeptutor/services/auth.py` product tests + new role tests | role names differ; must confirm one vocabulary |
| 3 | Localization fa-IR / de-AT / en | Persian + Austrian, RTL, catalogs complete | Persian UI strings for its own surfaces | Product catalogs | **Product** | add gateway/usage strings to Product catalogs | medium | i18n catalog tests (Product `fix(i18n)` commits) | usage dashboards need fa/de keys |
| 4 | Course Factory | 4.17 series: whole-book read, per-document lanes, retrieval-evidence generation | 1E/1E1/1E2: own course factory with policy closure | Product | **Product** | port only Upstream policy-closure behaviour if it is missing | high (duplicate subsystem) | `deeptutor/learning/tests/test_course_factory.py` (both) | decide which store schema wins |
| 5 | Practice Authoring | authored questions, progressive hints, AI drafting review | 1F/1F1/1F2/1F3 practice authoring + provider-error work | Product | **Product** | keep Upstream provider-error classification | high | `test_practice_authoring.py` | schema drift in question drafts |
| 6 | Adaptive Learning | 4.18 mastery states, recommendations, lesson_empty resilience | 1C/1D adaptive core + UI | Product | **Product** | port Upstream adaptive core only where Product lacks a case | high | adaptive tests (both trees) | two recommendation engines |
| 7 | Guided Practice / Visual Tutor | 4.19 provider-independent Visual Tutor, server-authoritative tutor context | 1G1/1G2/1G3 guided practice backend + visual tutor frontend | Product | **Product** | adopt Upstream 1G3 acceptance checks as tests | medium | visual tutor tests | tutor context trust boundary already in Product |
| 8 | KnowledgePoint / mastery persistence | Product mastery store | Upstream mastery states | Product | **Product** | verify Upstream writes are not required by reservations | medium | knowledge tests | unify table names |
| 9 | Provider catalog / credentials | Product provider resolver + registry | org-owned gateway credentials, redaction | both, Product catalog is the resolver | **Product resolver**, Upstream gateway as a provider source | adapt gateway to Product's resolver | medium | provider tests | credential precedence |
| 10 | Strict structured-output validation | Product contract validation | request_policy / request_compat hardening | both | **Product**, port Upstream policy module | keep Upstream `request_policy` as the policy engine | low | structured-output tests | — |
| 11 | Gateway config / get-tok | **absent** | organization AI admission + get-tok stack | Upstream only | **Upstream** | mount into Product settings and auth | medium | 1J1/1J2 evidence + R3 get-tok | settings schema ownership |
| 12 | Deadlines / Agent Loop retry safety | Product agent loop, no gateway | R9 deadlines, first-response, idle/total stream, no auto retry | Upstream behaviour | **Upstream** | apply to Product agent loop without changing educational flows | medium | R9 evidence | loop policy snapshot format |
| 13 | Token reservations / ledger | **absent** | 1J3A atomic reservations, audit-only default | Upstream | **Upstream** | reuse Product authenticated identity | low (additive files) | 24 reconciliation + reservation tests | identity adapter |
| 14 | Usage reporting APIs | **absent** | 1J3B reporting, filters, `/model-eligibility` | Upstream | **Upstream** | adapt auth dependency + router index | low | 18 API tests | router index regeneration |
| 15 | Admin reconciliation | **absent** | 1J3C append-only, idempotent, triggers | Upstream | **Upstream** | authorization via Product admin | low | 24 reconciliation tests | admin claim mapping |
| 16 | Learner/admin dashboards | Product UI conventions, nav, i18n | `web/features/usage/*`, admin page | Upstream features, Product shell | **Product shell** | rebuild on Product components and catalogs | medium | Playwright (open) | empty/error/cost-unavailable states |
| 17 | License / setup wizard | private licensing layer, inactive, setup wizard | none | Product | **Product** | none | none | license non-enforcement tests | keep inactive |

## Dependency finding (source-verified)

`deeptutor/services/llm/reconciliation.py` imports only `deeptutor.services.llm.usage_reporting`,
which imports `reservations`; the chain is otherwise self-contained apart from the
authenticated identity and the settings store. This is why slices C–E are additive
and low-risk, while slices A–B (gateway + runtime safety) must be adapted to
Product's provider resolver and agent loop first.

## C3 outcome (implementation status)

| # | Feature | Status after C3 |
| --- | --- | --- |
| 9 | Provider catalog / credentials | ported as an installation override on the product resolver (`_apply_gateway_policy`); one registry, product catalog still authoritative |
| 11 | Gateway config / get-tok | **ported and verified end to end** against image `lernfaro-gettok:30a9779` |
| 12 | Deadlines / retry safety | **ported** (C3R1): connect, first-response, first-content, stream-idle and total windows enforced on the services provider **and** on the agent loop's own client; typed terminal timeout, no application-level replay at either layer |
| 13–16 | Reservations, reporting, reconciliation, dashboards | untouched in C3 |

## C3R1 outcome (runtime safety closed)

| # | Feature | Status after C3R1 |
| --- | --- | --- |
| 12 | Deadlines / retry safety | connect budget at the transport, four stream windows, absolute total deadline, `gateway_governed` flag instead of a parseable deadline, loop-layer replay suppression. P1–P13 against `lernfaro-gettok:30a9779`; one complete Course Factory workflow through the gateway |
| 11 | Gateway config / get-tok | unchanged since C3; policy updates now also reach the learner-turn client without a catalog change |
| 13 | Reservations | **ported in C4** on the per-dispatch identity and single terminal outcome that C3R1 established |

## C4 outcome (backend accounting, reporting, reconciliation)

| # | Feature | Status after C4 |
| --- | --- | --- |
| 13 | Atomic reservations | **ported and verified.** `services/llm/reservations.py` mounted on `metrics.CallMeasurement`, the one seam both approved dispatch families already pass through (native provider via `measure_provider_call`, agent loop via `instrument_client`). Reserve → dispatch intent → settle; `BEGIN IMMEDIATE` + WAL; one table added to the **existing** per-owner `usage.sqlite3` |
| 14 | Usage reporting | **ported and verified.** Eight read-only endpoints: `/api/ai/usage/me`, `/me/requests`, and `/api/admin/ai/usage/{summary,users,capabilities,models,requests,diagnostics}`. Learner owner from `require_auth`; admin gated by `require_admin` plus a handler re-assertion. `mode=ro` only; categories never summed |
| 15 | Reconciliation | **ported and verified.** Two evidence-gated actions only, immutable audit table with abort triggers, transactional state change, idempotent replay, dispatched rows refused |
| 16 | Dashboards | **next (C5).** Backend contracts, authorization and evidence are in place; no UI was ported in C4 |
| 9 | Provider catalog / credentials | unchanged since C3 |
| 11 | Gateway config / get-tok | unchanged since C3; C4 accounts every dispatch made through it |
| 12 | Deadlines / retry safety | unchanged since C3R1; accounting does not weaken it (`AdmissionDenied` now propagates instead of being folded into a provider error response) |

Identity: Product already owned the per-owner ledger (`usage_ledger.ledger_path()`) and
request-scoped identity (`current_owner_id()`), so J3A's per-owner SQLite design mapped
onto the existing storage rather than adding a second one. Two seams were adapted:
an unowned operation is classified `unowned` (never the last logged-in user) and the
admission policy resolves the **installation** settings directory, not the caller's.

Evidence: `evidence/c4/c4-e2e.json` (E1–E10 against `lernfaro-gettok:30a9779`), plus
`tests/services/llm/test_reservations.py` and `tests/api/test_ai_usage_api.py`.

Not fully covered — **gate I is PARTIAL**, deliberately: every chat-completion and
agent-loop path is accounted for, but `services/embedding/adapters/openai_sdk.py`
constructs its own client and its tokens never reach `CallMeasurement`. Embeddings
are therefore invisible to reservations and to all eight reporting endpoints. This
is why hard-quota enforcement remains NO-GO regardless of the reporting surface.

## Integration order

A (gateway) → B (runtime safety) → C (reservations) → D (reporting) → E (reconciliation)
→ F (dashboards) → G (learning compatibility). Slice G is a regression gate over the
Product-owned features, not a port.

## C5 outcome (dispatch safety + dashboards)

| # | Feature | Status after C5 |
| --- | --- | --- |
| 13 | Atomic reservations | **hardened.** `begin_dispatch` no longer swallows a failed intent write: the possible-dispatch marker is verified before the transport and a failure refuses to dispatch. `dispatch_state` makes "never attempted" a fact on the row instead of the absence of a flag |
| 15 | Reconciliation | **narrowed.** Release now requires the positive `not_attempted` record; pre-C5 rows migrate to `unknown_legacy` and are held |
| 16 | Dashboards | **verified in a browser (C5R1).** Learner `/settings/ai-usage`, admin `/admin/ai-usage` and the reconciliation view are reachable through the product's own navigation and pass 12/12 live Playwright tests against the real ledger |
| 14 | Usage reporting | unchanged contracts; summaries now carry a `coverage` block naming embeddings as unmetered |

The embedding gap is unchanged and still the reason hard quotas are NO-GO.

## C5R1 outcome (browser acceptance)

| # | Feature | Status after C5R1 |
| --- | --- | --- |
| 16 | Dashboards | **verified.** Production build, isolated backend, real browser: 12/12 live tests cover learner usage, categories, periods, pagination, admin totals, reconciliation, learner/admin isolation, empty and error states and German localization. Screenshots in `evidence/c5r1/screenshots` |
| 15 | Reconciliation | **verified in the UI.** Review-with-reason, release only for a proven `not_attempted` row, refusal for dispatched/held rows, idempotent replay, audited history, learner denial (401/403 from the server) |
| 13 | Atomic reservations | unchanged; safety tests still pass |
| — | Product login | the C5 "inlined API base" explanation was wrong: the login failure was `proxy.ts` resolving `resolveBackendApiBase()` to the default `127.0.0.1:8001` because `DEEPTUTOR_API_BASE_URL` was not set when `next start` ran. Fixed by configuration, not by a rebuild, and the C5 note is superseded by `PHASE_1J3_C5R1_BROWSER_ACCEPTANCE.md` |

UI defects found only by the browser and fixed: the invented `period=all` (backend
accepts today/yesterday/last7/last30/range), the reconciliation panel binding the
release button to a stale detail response instead of the queue row's own verdict,
and `dispatch_state` missing from the reconciliation queue payload.

The `ai-usage` settings leaf is now in the Personal navigation group, so the page is
reachable from the sidebar rather than by URL alone.

`i18n:check` remains red on pre-existing `vi`/`zh` parity (both already missing
English keys at C5 HEAD); C5R1's scope is English, German and Persian, which the
browser test exercises.

## C6 outcome (embedding accounting)

| # | Feature | Status after C6 |
| --- | --- | --- |
| 14 | Usage reporting | **coverage extended.** Embedding dispatches now reserve before transport and settle once, in the same per-owner ledger, under `capability="embedding"`. Coverage names chat and embeddings as instrumented and image/video generation as unmetered |
| 13 | Atomic reservations | unchanged; the embedding client reuses `reserve` / `mark_dispatch_intent` / `settle`, so an unrecordable intent still refuses the dispatch |
| 16 | Dashboards | embedding usage is visible to the learner and separable from chat for the administrator (browser C1, C2), with 14/14 live tests |
| — | Embedding providers | all seven adapters are covered because the lifecycle sits in `EmbeddingClient`, not in an adapter; local providers (`is_local`) write no row because they incur no provider charge |

The embedding gap that blocked quotas is closed for the client path; **image and
video generation remain unmetered**, and gateway embedding routing is unverified,
so hard quotas are still NO-GO.

## C7 outcome (image and video generation accounting)

| # | Feature | Status after C7 |
| --- | --- | --- |
| 14 | Usage reporting | **coverage extended to media.** Image generation, video submission and the video connection probe each reserve before transport and settle once, under `capability="imagegen"` / `"videogen"` with **zero tokens**. The native unit (images, video jobs) lives in `ai_media_invocations`, and a report lists media separately from token totals. Coverage names chat, agent loop, embeddings and media as instrumented; the one remaining unmetered surface is `narration_tts` |
| 13 | Atomic reservations | unchanged and reused. An unrecordable dispatch intent still refuses the provider call; media adds no second ordering |
| 16 | Dashboards | learner and administrator both show a media card with provider units and a **charge unknown** badge, because no adapter returns a provider usage document (browser C1, C3) |
| 15 | Reconciliation | unchanged. A local media cancellation is held conservatively and is never releasable; polling and restart cannot produce a second charge |
| — | Image/video providers | all adapters are covered because the lifecycle sits in the two facades, not in the adapters. Direct providers only: no gateway media route is claimed or tested |

Media is now attributable, but **a token-denominated admission policy cannot bound
media spend** (media reservations hold zero tokens), narration TTS is still
unmetered, and gateway media routing is unverified — so hard quotas remain
**NO-GO**.

## C8 outcome (narration TTS accounting + usage policy foundation)

| # | Feature | Status after C8 |
| --- | --- | --- |
| 14 | Usage reporting | **coverage completed.** Narration dispatches reserve before transport and settle once, under `capability="narration"`, with several native units at once (`tts_characters`, measured `tts_audio_seconds`, derived `tts_audio_tokens`) in `units_json`. Reports list speech beside image/video and never inside token totals; the unmetered list is now empty while the statement still disclaims total provider spend |
| 13 | Atomic reservations | unchanged and reused by the speech path. A failed dispatch intent still refuses the provider call, and a cache hit / stub narrator / refused budget reserves nothing at all |
| 16 | Dashboards | a speech row with a charge-unknown badge plus a **Usage policy** card that states *"Audit only — not an enforced spending limit"*; 16/16 live tests, English/German/Persian strings added |
| 15 | Reconciliation | unchanged: a held narration row is never released by recovery |
| — | Usage policy | new versioned contract (`organization_usage_policy.json`, `mode: audit_only` only) over nine verified dimensions, evaluated read-only on fixed UTC hourly/daily windows, with `enforcement_eligible` false for derived units and `enforced: false` everywhere |
| — | Narration providers | Azure Speech and Gemini TTS are covered because the lifecycle sits on `NarrationService.synthesize`, and the two evaluation harnesses that used to call providers directly (`pilot.py`, `mixed_benchmark.py`) now go through the same accounted helper |

Every shipped AI capability is now instrumented, but **hard enforcement is still
NO-GO**: media and speech reservations hold zero tokens so a token policy cannot
bound them, two speech dimensions are derived rather than reported, and no
provider confirms a charge. C9 is GO for a native-unit admission path in shadow
mode, not for enforcing thresholds.

## C9 outcome (shadow quota evaluation)

| # | Feature | Status after C9 |
| --- | --- | --- |
| 14 | Usage reporting | a `shadow` block reports evaluation counts per verdict (`would_admit`, `would_deny`, `indeterminate`, `not_enforceable`), per dimension, with a bounded recent sample and `enforced: false`. A learner reads only their own ledger; an administrator reads every owner ledger |
| 13 | Atomic reservations | re-used, not extended. Shadow evaluation runs after the reservation is committed and excludes that reservation, so one dispatch is never counted twice and a shadow verdict never reaches `admit_dispatch` |
| 16 | Dashboards | the **Usage policy** card gained a shadow section stating *"Shadow only — no request was refused"* with would-deny / indeterminate counts and native-unit verdict rows; strings in English, German and Persian |
| 15 | Reconciliation | unchanged: `held_conservative` rows stay held and are read by the evaluator as held capacity, not as spend |
| — | Usage policy | the C8 contract is unchanged (`mode: audit_only` only). C9 adds a second *use* of it: `shadow_policy.decide()` reads the same `UsagePolicy` a future gate would read, and refuses nothing |
| — | Native units | `ReservationRequest.units` carries the request's own native claim (images, video jobs, characters) to the evaluator; it is never written to `ai_reservations` and never converted into tokens |
| — | Narration tests | the 15 C8 failures are resolved: 13 were async tests missing the repository's `@pytest.mark.asyncio` (they were never running), 1 was a stale expectation over two eligibility sentences that no bundle held. `test_narration_routing.py` + `test_narration_eligibility.py` now run 76 passed, 0 failed, with no assertion weakened |

Shadow evaluation answers *"would this request be admitted?"* at every billable
dispatch — chat, agent loop, embeddings, image, video and narration — and records
the answer in `ai_shadow_decisions`. It does **not** make thresholds enforceable:

* media and speech reservations still hold zero tokens, so a token policy cannot
  bound them;
* two speech dimensions remain derived (`enforcement_eligible: false`);
* installation-wide thresholds read independent per-owner SQLite files, so every
  installation-scoped verdict carries `atomic_across_owners: false` — a read
  snapshot, not an atomic admission guarantee;
* no provider returns a usage document for media or speech, so no figure is a
  confirmed charge and no threshold is a spending ceiling.

Hard quotas therefore remain **NO-GO**. C10 is GO only for an enforcement
*readiness* assessment over recorded shadow data, reconciling the narration USD
budget with the policy evaluator, and specifying the transactional mechanism
installation-wide enforcement would need.

## C10 outcome (enforcement readiness + atomicity prototype)

| # | Feature | Status after C10 |
| --- | --- | --- |
| 1 | Shadow evaluation | unchanged and still non-blocking: a failing diagnostic write returns `admitted=True` (R3), and a refusal at the reservation boundary leaves no verdict to describe (R2) |
| 2 | Eligibility matrix | new: [`LERNFARO_ENFORCEMENT_ELIGIBILITY_MATRIX.md`](LERNFARO_ENFORCEMENT_ELIGIBILITY_MATRIX.md) judges all nine dimensions against the code. Four are ELIGIBLE for a **count** cap per owner, two are CONDITIONALLY_ELIGIBLE (input estimates), three are NOT_ELIGIBLE (no pre-dispatch bound) |
| 3 | Per-owner atomicity | demonstrated: eight concurrent reservations land as eight rows and 160 tokens with no lost update (R5) |
| 4 | Installation-wide atomicity | prototype only: `admission_authority.py` gives one atomic winner across **six real processes** (R7), idempotent retries (R8), and a crash that holds rather than releases capacity (R9). No dispatch path imports it |
| 5 | Cross-ledger claims | still none. Admission is atomic *inside one file*; consumption recording across the owner ledgers is not atomic, and `reconcile()` measures the difference instead of hiding it (R10) |
| 6 | Narration USD budget | preserved and reconciled: it runs before the native-unit policy, prices before dispatch, charges once after success, and stays per lesson (R20, R21) |
| 7 | Narration eligibility copy | the six missing `REASON_COPY` strings now resolve in all eight bundles, with German and Persian as real translations (R23 guard) |
| 8 | Administrator diagnostics | each verdict now carries `atomic_across_owners` and a bounded `contributing` sample, shown per row with its scope; user-scoped limits stay labelled per-user even when another limit is installation-wide (R25, R25b) |
| 9 | Policy contract | still `mode: audit_only` only; `enforced` remains rejected (R27), and no control on the dashboard can enable anything |
| 10 | Tests | R1–R30 = **31 passed** (R25b added), plus the 32 C9 shadow tests, on synthetic providers and fixed clocks |

What changed in code, as opposed to being documented:

* the persisted `atomic_across_owners` flag and `contributing` provenance on each
  decision, and the diagnostic fields in the typed client and audit card;
* a scope-labelling defect: a reservation's decisions inherited
  "installation" whenever *any* configured limit was installation-scoped, so a
  per-user threshold was reported as installation-wide;
* the six missing eligibility strings, plus their German translations;
* a flaky read in the existing B4 browser test (sampled the DOM before the fetch
  resolved; now polled, assertions unchanged).

Hard quotas remain **NO-GO**, and the prototype does not change that: it proves
the atomicity is achievable in one SQLite file, not that it is integrated,
reconciled under failure, or safe to switch on. C11 is GO for proving input-token
estimates per routed model and integrating the authority behind a flag that still
cannot reach production.

---

# C11 — admission integration, model bounds and provider usage evidence

The C11 question was not "is the authority atomic" (C10 answered that) but "does a real
dispatch stay honest against it, and can any routed model be bounded before it is sent".

| # | Feature | Status after C11 |
| --- | --- | --- |
| 1 | Admission authority integration | test-only and wired: `admission_integration.py` drives the real `reservations.reserve` → `mark_dispatch_intent` → `settle` sequence behind a `HarnessTicket`. Nothing under `deeptutor/` imports it (A1), and it reads no environment variable, setting or flag (A1c) |
| 2 | Cross-database semantics | five commits in two SQLite files, not one transaction. Each stage is written into the claim's own `detail_json`, which is what makes recovery a lookup rather than a guess (A7–A15) |
| 3 | Crash recovery | five crash points, each with a defined resolution: `linked`/`not_attempted` → release, `intent` → hold, settled → reconcile. Capacity never drops below the admitted amount across any crash (A7–A11) |
| 4 | Multi-process | six processes, one slot: exactly one admitted, `committed=60`, one owner row (A4). Concurrent recovery is a no-op the second time (A12) |
| 5 | Input-token bounds | `model_bounds.py` counts a real serialization with `tiktoken` (offline), per model family, plus framing and tool schemas. The Product's `chars / 3.5` estimate is **not** a bound: Persian 41 vs 43, one tool schema 28 vs 74 |
| 6 | Output-token bounds | `assess_output_cap()` verifies the right parameter per family and records `adherence_verified=False`. Never `QUALIFIED` without a paid call (Q6–Q8) |
| 7 | Provider usage provenance | no speech receipt exists: Azure returns audio + `x-requestid`, Gemini returns audio blocks, and `NarrationResult` has no field to carry usage (P1 `NOT_APPLICABLE`, P2, P3) |
| 8 | Narration USD budget | preserved and re-verified (P4): checked before dispatch, charged only on success, separate from every native-unit dimension (P4c) |
| 9 | Shadow policy | still audit-only: the integrated path records `would_deny` and dispatches anyway (P8) |
| 10 | Diagnostics | unchanged. No dashboard control was added, and no field implies the isolated authority is active |
| 11 | Tests | 47 new C11 tests (A: 23, Q/P: 24) on real files and real processes; C10's 31 + C9's 32 remain green |
| 12 | Consolidation readiness | audited in [`LERNFARO_PRODUCT_CONSOLIDATION_READINESS.md`](LERNFARO_PRODUCT_CONSOLIDATION_READINESS.md): Product checkout `0f4e2629e` with its 152 untracked entries, fast-forward-only advancement plan, exact rollback |

What changed in code, as opposed to being documented:

* `admission_integration.py` — the test-only adapter (claim → reservation → link →
  intent → settle, plus `recover()` and `sync_status()`);
* `admission_authority.py` — `hold()`, `annotate()` and `claim()`: the durable stage
  evidence and the conservative hold transition;
* `model_bounds.py` — encoding table, deterministic serialization, framing allowance and
  the output-cap assessment;
* three test files and one subprocess worker.

Hard quotas remain **NO-GO**, and C11 makes that judgement more specific rather than
weaker: the transaction is recoverable now, but the bound the Product would enforce on
input tokens is still a character ratio, and no provider has confirmed a cap was
honoured. C12 is GO for wiring the qualified bounds into the estimate and verifying the
live gateway; enforcement stays off.

---

# C12 — model-aware reservation and gateway preflight

C12 changed one seam and one record, and left every guarantee around them alone.

| # | Feature | Status after C12 |
| --- | --- | --- |
| 1 | Reservation estimation | the input figure is now `max(chars/3.5, tokenizer bound)` from `token_measurement.measure_input`, computed inside the existing `bound_for_request`; there is no second reservation path |
| 2 | Token semantics | four provenances — `exact_local_tokenization`, `…_partial`, `estimated_char_ratio`, `unverified_unknown` — and `provider_confirmed` is a constant `False` |
| 3 | Tool and schema overhead | `CallMeasurement` now carries `tools` and `response_format` from both instrumentation seams, so agent-loop tool schemas are counted instead of invisible (T4, T5) |
| 4 | Audit record | the measurement is persisted in the existing `ai_reservations.detail_json` under `estimate`; no column, migration or contract changed |
| 5 | Gateway identity | requested model, resolved model and a `gateway_mapping_changed_model` flag are recorded; a mapping change downgrades exact to partial (T7, G2) |
| 6 | Dispatch safety | unchanged: intent before transport (R2), a retry is a new reservation (G4), timeouts and cancellations stay conservative (R5, R6) |
| 7 | Settlement | unchanged: provider-reported usage settles the row, missing usage stays estimated (R3, R4) |
| 8 | Admission isolation | unchanged: nothing in `deeptutor/` imports the C11 harness, and an `enforced` env var is still ignored (R10, G10) |
| 9 | Embedding accounting | **unchanged** — the embedding path still builds its own bound; `measure_embedding_input` is tested but unwired, and the matrix says so |
| 10 | Tests | 28 new C12 tests (T1–T10, R1–R10, G2–G10); `tests/services/llm` + `narration` 1025 passed with the same three known provider failures |
| 11 | Browser | live `ai-usage.live.ts` 19/19 on the C12 backend, 19 sanitized screenshots under `evidence/c12/screenshots` |
| 12 | Real gateway | **BLOCKED**: the Docker engine is not running, so `lernfaro-gettok:30a9779` could not be inspected or started; no live route is claimed |

Hard quotas remain **NO-GO**, and the reason has not moved: the numbers are now
tokenizer-backed but still not provider-confirmed, and the gateway has not been observed
running. C13 is GO for the live route only.

---

# C13 — the live row is no longer blocked, the quota row has not moved

C13 changed no Product source file. It replaced the one BLOCKED row with observed
evidence and added one new known gap, honestly labelled.

| # | Feature | Status after C13 |
| --- | --- | --- |
| 1 | Reservation estimation | unchanged in code; now **observed live** — German `max(125, 117) = 125`, Persian `max(122, 124) = 124`, i.e. the tokenizer bound wins where the ratio underestimated |
| 2 | Token semantics | four provenances hold on a real route: opaque aliases `lernfaro-r8-*` stay `UNVERIFIED`, `gpt-4o-mini` is `QUALIFIED` on `o200k_base`, `provider_reported` appears only after a response |
| 3 | Tool and schema overhead | unit-only (T4, T5). This deployment mounts no tools and chat turns send `response_format: none`, so the live cases are **NOT_TESTED**, not passed |
| 4 | Audit record | `detail_json.estimate` observed on live rows alongside `reserved_input_tokens`; no schema change |
| 5 | Gateway identity | live: `lernfaro-r8-mini` → `fake-gpt-mini`, recorded on the reservation |
| 6 | Dispatch safety | live: one upstream request on a 503 (no application retry), `dispatch_state=intent` durable before transport, terminal error on every deadline |
| 7 | Settlement | live: provider-reported 11+7 settles 18; missing usage stays `reserved_conservative`; ambiguous failures stay `held_conservative` |
| 8 | Admission isolation | live: no policy file, audit-only, and the turn completes — nothing enforces |
| 9 | Embedding accounting | still unwired for `measure_embedding_input`; unchanged |
| 10 | Retry ambiguity | **new, observed**: get-tok failover logged `upstream_failover_switching` (502, `switch_count:1`) and then `provider_select_failed`. A gateway can consume upstream units the Product cannot see, so no strict upper bound is claimable |
| 11 | Correlation | **new gap**: receipts carry `request_id: null`; dispatch counting relies on fixture `seq`/`completion_id` plus gateway logs |
| 12 | Tests | 68 dedicated passes re-run on this code; `tests/services/llm` + `narration`, `tests/api` and media suites not re-run because no source file changed |
| 13 | Browser | live `ai-usage.live.ts` 19/19 on the C13 backend |
| 14 | Real gateway | **PASS** — 20 of 22 cases live, 2 `NOT_TESTED` for missing surfaces |

Hard quotas remain **NO-GO**, and the reason is now sharper rather than softer: the
reservation is tokenizer-backed and the route is real, but the provider numbers are
fixture values, tool/schema overhead is proven only by unit tests, and the gateway may
retry upstream invisibly. C14 can execute the consolidated checkout; enforcement still
needs provider-confirmed billing data.

---

# C14 — the consolidation is real, and the last two live gaps are closed

| # | Feature | Status after C14 |
| --- | --- | --- |
| 1 | Authoritative checkout | `D:\Project\DeepTutor-Product` at `61db905c1`, advanced by fast-forward from `0f4e2629e`; integration worktree retained as recovery reference |
| 2 | Tool/schema accounting | **live PASS** — two function tools reached `fake-gpt-mini`, `components_measured=[messages, tools]`, 134 tokens of overhead over the same messages without tools |
| 3 | Structured output | **live PASS** — `json_schema:lesson_body:strict` reached `fake-gpt-lesson`, the reply validated against the declared shape, `components_measured=[messages, response_format]` |
| 4 | Learning workflow | **PASS on the deterministic generator** — course → grounded outline → approval → lesson → publication gate → practice draft 201; practice is correctly refused with `not_published` before publication |
| 5 | Gateway-backed generation | **BLOCKED by design** — the generator gate requires one approved model to equal the chat model, while the fixture routes by upstream model name; a multi-stage gateway journey is impossible without weakening the gate |
| 6 | Learner/admin dashboards | 19/19 live browser tests from the Product build; English and German dashboards inspected |
| 7 | Localization | de/en/fa complete; **`zh` backlog** — 169 AI-usage keys untranslated, `i18n:check` exits 1 since C11/C12 |
| 8 | Data preservation | 875/875 untracked files identical by sha1, 3 SQLite integrity checks ok, backups verified and one restore rehearsed |
| 9 | Tests | 68 dedicated passes on the Product checkout; full `tests/api` and `llm`+`narration` not re-run (no source change since C13) |
| 10 | Enforcement | still audit-only; `provider_confirmed` is a constant `False`, so hard quotas remain **NO-GO** |

The consolidation question is answered: one authoritative checkout, verified end to end.
What remains is release polish (`zh` parity, full suite pass, a decision on the
generation approval model) and the permanent quota blocker: no real provider billing
data exists yet.

---

# C15 — release acceptance

| # | Feature | Status after C15 |
| --- | --- | --- |
| 1 | Checkout | authoritative at `D:\Project\DeepTutor-Product`; C15 changed only two generated/data files and tests — the router index, the four locale bundles and two browser tests |
| 2 | Chinese localization | **closed** — 128 missing keys translated, `"s"` stub fixed, parity passes, 4 focused tests, dashboard inspected |
| 3 | German / Austrian German | **closed** — 41 `de` and 127 `de-AT` keys added (126 inherited from German), 100 % of used keys |
| 4 | Persian | one missing key added; 100 % of used keys, RTL verified live |
| 5 | Other locales | `ja/pl/pt/vi` remain 103–107 entries short and are **not release languages**; `i18n:audit` exits 1 because of them |
| 6 | Router index | **defect found and fixed** — `deeptutor/api/router_index.json` was stale; rebuilt (67 routers, 844 routes) |
| 7 | Backend regression | `tests/api` 1223 passed / 3 failed / 23 skipped; `llm`+`narration`+`rag` 2124 passed / 3 failed / 46 skipped — exactly the C12 baseline |
| 8 | Gateway multi-stage course | **BLOCKED** — approval is bound to one model and fails closed; one model cannot serve three stages against a model-routed fixture |
| 9 | Tools and structured output | live PASS (C14), unchanged |
| 10 | Fresh install, upgrade, backup/restore | **PASS** — see `LERNFARO_INSTALL_UPGRADE_RESTORE_VALIDATION.md` |
| 11 | Browser | **21/21**, including new Chinese and Persian cases |
| 12 | Frontend gates | typecheck, lint, contracts, build all 0; `i18n:parity` 0; `i18n:audit` 1 (non-shipped locales) |
| 13 | Enforcement | untouched: no policy file, audit-only, no admission prototype |

The reconciliation question C11 opened is answered for every shipped surface: nothing in
the learner or administrator experience claims a spending limit, and the product's own
words say so in all five shipped languages.
