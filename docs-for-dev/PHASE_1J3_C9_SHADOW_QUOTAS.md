# Phase 1J.3-C9 — Shadow quota evaluation at real dispatch boundaries

C8 could say *"here is where the window stands"*. It could not say *"this request
would have been admitted"*. Those are different questions, and only the second one
is what an admission gate asks — so C9 evaluates the configured thresholds at the
moment a dispatch is reserved, records the answer, and refuses nothing.

The phase also closes the fifteen narration failures C8 found and deliberately
left alone, and it does so without weakening a single assertion.

## 1. SHAs

| Point | Commit |
| --- | --- |
| Starting HEAD (C8 final) | `b964a6d986a7d35c412c596a72d25ef847704bad` |
| Feature commit (shadow evaluator, reporting, dashboards, S1–S30, narration fixes) | `7f29c3548` |
| Final HEAD | the documentation commit containing this file |

Worktree `D:\AI\integration\lernfaro`, branch
`product/lernfaro-consolidated-j3c`, common dir
`D:/Project/DeepTutor-Product/.git`. The Product checkout stays at
`0f4e2629ef6a5600548ffdd2001b68661b965ee2` with its 152 untracked entries.

## 2. Policy contract (unchanged) and what C9 added

Nothing in the stored contract changed. `organization_usage_policy.json` keeps
version `1`, `mode: audit_only` only, nine verified dimensions, strict validation
and `enforced` rejection. What C9 added is a **second use** of that same contract:
`services/llm/shadow_policy.py` reads the identical `UsagePolicy` object a future
gate would read, so a shadow verdict and a future admission decision cannot
disagree about which thresholds exist.

`organization_ai_admission.json` is untouched and still governs the separate,
token-denominated C4/C5 capacity check. The two configurations keep separate jobs:

| File | Question | Units | Enforced today |
| --- | --- | --- | --- |
| `organization_ai_admission.json` | may this dispatch reserve capacity? | tokens only | yes, when `mode: enforced` |
| `organization_usage_policy.json` | how do native-unit thresholds look? | native per dimension | **no** — audit and shadow only |

## 3. Where shadow evaluation runs

Every billable family converges on `reservations.reserve`, so the evaluation runs
there — once per dispatch, after the reservation is committed, excluded from its
own aggregation.

| Family | Entry point | Native unit carried |
| --- | --- | --- |
| Chat completions | `CallMeasurement._admit` → `admit_dispatch` → `reserve` | input/output token bound |
| Agent loop | `instrument_client` → `CallMeasurement` → `reserve` | input/output token bound |
| Embeddings | `begin_embedding_dispatch` → `reserve` | input token estimate |
| Image generation | `imagegen.generate_image` → `begin_media_dispatch` → `reserve` | `images` |
| Video submission | `videogen` (both paths) → `begin_media_dispatch` → `reserve` | `video_jobs` |
| Narration / TTS | `NarrationService.synthesize` and `accounted_synthesize` → `begin_narration_dispatch` → `reserve` | `tts_characters` |

`ReservationRequest` gained one field, `units: Mapping[str, float]`, which carries
the request's own claim in its native unit and is never written to
`ai_reservations`. `begin_media_dispatch` fills it from `units` or, when a caller
only supplied `unit_name`/`units_requested`, from that pair — so image, video and
speech all reach the evaluator without any adapter change.

Evaluation happens **after** validation, provider eligibility, price checks, cache
lookups and the C5 admission decision. A request that is refused before dispatch
therefore produces no shadow decision, and a shadow verdict can never be the
reason a request fails: `decide()` returns data, `record()` swallows its own
errors, and `enforced` is `false` on every row.

## 4. Scope semantics

* `scope: user` reads **one** ledger — the authenticated owner's `usage.sqlite3`,
  resolved from request context. No parameter names a ledger path.
* `scope: installation` reads every owner ledger via
  `usage_reporting.installation_ledgers()`, which enumerates the users root and
  deliberately omits partner trees (their usage is already accounted to the human
  owner, so reading them would double count).
* An operation with no bound identity is `unowned` and accounted in the
  deployment ledger; its decision is labelled installation scope because that is
  the breadth of the numbers behind it.
* A decision therefore records the scope of **the threshold it was compared
  against**, not of the caller.

**Installation-wide evaluation is a read snapshot, not an atomic admission
guarantee.** Each owner has an independent SQLite file; `BEGIN IMMEDIATE`
serializes writers inside one file and says nothing across two. Every
installation-scoped decision carries `atomic_across_owners: false`, and a future
enforced mode would need one of: a single-owner admission broker, a transactional
counter table in one shared database, or a two-phase reservation protocol with
compensation. None of those exists today, so multi-user hard quota safety is
**not** claimed anywhere.

## 5. Window semantics

Fixed UTC periods, half-open, computed from one injected `now`:

* `hourly` — `[floor(now/3600)*3600, +3600)`, the current UTC clock hour;
* `daily` — `[00:00Z, 24:00Z)` of the current UTC date.

Capacity is assigned to the window in which the **reservation** was created
(`ai_reservations.created_at`, `ai_media_invocations.created_at`) — the moment the
dispatch was handed to a provider. Of the three candidate windows (reservation,
dispatch, settlement) it is the only one that exists on every row, including one
that never settles, and it is the same convention `usage_reporting` already uses.
Consequences, both tested:

* a request reserving at 23:59:50Z and settling at 00:00:20Z belongs to the
  **earlier** day permanently (S11);
* a late settlement cannot move consumption between reports.

## 6. Projection formula

For one dimension in one window:

```
projected = confirmed + estimated + reserved + held + this request's proposed claim
```

`reserved` and `held` are read from the *canonical reservation state machine*, not
recomputed: `reserved` counts `reservation_state = 'reserved'` at its reserved
amount, `held` counts `'held_conservative'` at the amount it was charged, and
`'released'` rows are dropped entirely (S10). The dispatch being decided is
excluded by reservation id, so its own fresh row is never added twice (S8).

`unsplit` is the fifth category and exists because a settled-but-unreported
language-model row stores one total with no input/output split. Attributing it to
either token dimension would be a guess; attributing it to both would double
count. It is carried separately and forces `indeterminate`.

## 7. Confirmed, estimated, reserved, held

| Category | Ledger condition | Meaning |
| --- | --- | --- |
| `confirmed` | `usage_confidence = 'reported'` | the only provider-stated quantity |
| `estimated` | settled without a usage document | the application's own bound |
| `reserved` | `reservation_state = 'reserved'` | an in-flight claim, never spend |
| `held` | `reservation_state = 'held_conservative'` | unknown outcome, charged in full |
| `unsplit` | reported total, no split | recorded but unattributable |

A completed media row is **estimated**, never confirmed, because no adapter
returns a usage document. A media row whose units were never recorded
(`units_unknown = 1` and no count) counts as an unresolved invocation, not as
zero (S13).

## 8. Verdicts, provenance, idempotency

| Verdict | When |
| --- | --- |
| `would_admit` | projected ≤ threshold |
| `would_deny` | confirmed > threshold, or projected > threshold |
| `indeterminate` | no defensible bound (no output cap, audio seconds before generation), unattributable usage, or unknown units in the window |
| `not_enforceable` | the dimension is derived (`tts_audio_tokens`, `tts_input_tokens`) |

There is deliberately **no** "unsupported" verdict. An earlier draft emitted one
for a dispatch whose capability label was empty — and the first browser run showed
exactly why that was wrong: ordinary chat dispatches with no `source` label were
being reported as ineligible while they were spending real tokens. Every
non-media capability is token-metered, so an unlabelled dispatch is evaluated on
`llm_input_tokens` / `llm_output_tokens` like any other.

Decisions are stored in `ai_shadow_decisions` in the owner's own ledger — the
canonical database, a properly linked auxiliary table, no second billing store.
The unique index on `(reservation_id, dimension)` makes recording idempotent, so a
redelivered job produces one decision per dimension and the would-deny count an
administrator reads cannot inflate (S19). Rows expire after 30 days: they are
diagnostics, while the ledger rows they explain are permanent. No prompt, audio,
credential or endpoint is stored — only identifiers, units, numbers and the
verdict.

## 9. Narration regressions: root causes and fixes

The fifteen C8 failures were two distinct defects, not one.

**Thirteen were un-run tests, not failing behaviour.** `test_narration_routing.py`
(7) and `test_narration_eligibility.py` (6) were the only files in the entire
`tests/` tree with bare `async def test_…` and no `@pytest.mark.asyncio`; 372 other
files carry the marker, and the project deliberately leaves `asyncio_mode` at the
strict default (the marker is declared in `pyproject.toml`). pytest reported
*"async def functions are not natively supported"* — a collection/configuration
defect. Fixed by adding the repository's own marker; S27 now pins the ratio.

**One was a stale expectation over a real localization defect.** The settings
section renders eligibility reasons as `t(REASON_COPY[issueKey])`, so the sentence
*is* the translation key. Two sentences the section renders had never been added
to any bundle: English worked only because `t()` falls back to the key, and every
other language silently fell back to English too. Worse, the section's copy had
since gained the clause *"which includes users under 18"*, while `de-AT`/`fa-IR`
still translated the older sentence — a key nothing renders any more.

Fixed by:

1. adding both **current** sentences to `en` (canonical bundle) and translating
   them for `de`, `fa-IR` and `de-AT`;
2. translating the three narration settings labels that `de` and `zh` still had in
   English (`Narration providers`, `Ready to narrate`, `Save routes`);
3. pointing the test at the copy the component actually renders, and adding an
   assertion that every required sentence appears in the component source, so the
   bundle cannot drift from the UI again.

The remaining gap — six other `REASON_COPY` sentences (`credentialMissing`,
`providerDisabled`, …) are still absent from `en` while `de-AT`/`fa-IR` translate
them — is the same class of defect, is **not** covered by the tests that were
failing, and is recorded in section 12 rather than silently fixed.

`test_narration_routing.py` + `test_narration_eligibility.py`: **76 passed, 0
failed** (was 61 passed, 15 failed).

## 10. S1–S30 results

Suite `tests/services/llm/test_shadow_policy.py` — **32 tests, all passing**
(S12 and S8 each carry two, S13 covers both unknown-usage paths).

| Case | Verdict | Evidence |
| --- | --- | --- |
| S1 snapshot captured | PASS | `test_s1_policy_snapshot_is_captured_for_a_billable_dispatch` |
| S2 never rejects | PASS | `test_s2_shadow_evaluation_never_rejects_an_otherwise_permitted_request` — `would_deny` recorded, request admitted, reservation written |
| S3 hourly window | PASS | `test_s3_per_user_hourly_window_counts_only_the_current_hour` |
| S4 daily window | PASS | `test_s4_per_user_daily_window_is_the_utc_calendar_day` |
| S5 installation aggregation | PASS | `test_s5_installation_scope_aggregates_every_owner_ledger` (+ `atomic_across_owners: false`) |
| S6 two users | PASS | `test_s6_two_concurrent_users_are_represented_separately` |
| S7 concurrent writers | PASS | `test_s7_concurrent_recording_does_not_corrupt_the_ledger` (8 threads, 8 distinct rows) |
| S8 no double count | PASS | `test_s8_confirmed_and_outstanding_usage_is_not_double_counted`, `test_s8_own_reservation_is_excluded_from_its_own_projection` |
| S9 holds visible | PASS | `test_s9_conservative_holds_stay_visible_and_force_indeterminate` |
| S10 released not spent | PASS | `test_s10_released_capacity_is_not_treated_as_spent` |
| S11 cross-midnight | PASS | `test_s11_cross_midnight_settlement_uses_the_reservation_window` |
| S12 no misleading verdict | PASS | `test_s12_an_unlabelled_capability_is_still_token_metered` (a chat dispatch with no label is metered, not dismissed), `test_s12_an_image_dispatch_is_never_judged_against_a_token_threshold` |
| S13 unknown ≠ zero | PASS | `test_s13_unknown_usage_is_indeterminate_not_zero` |
| S14 image units | PASS | `test_s14_zero_token_image_request_uses_image_units` (+ reservation is 0 tokens) |
| S15 video job units | PASS | `test_s15_zero_token_video_request_uses_job_units` |
| S16 narration units | PASS | `test_s16_narration_uses_native_speech_dimensions` |
| S17 derived non-enforceable | PASS | `test_s17_derived_speech_units_remain_non_enforceable` |
| S18 unowned classified | PASS | `test_s18_unowned_operation_is_classified_installation_scope` |
| S19 duplicate → one decision | PASS | `test_s19_duplicate_invocation_does_not_create_duplicate_decisions` |
| S20 policy change | PASS | `test_s20_a_policy_change_applies_to_the_next_invocation` |
| S21 malformed policy | PASS | `test_s21_malformed_policy_fails_validation_without_unsafe_fallback` |
| S22 retry/cancel intact | PASS | `test_s22_retry_and_cancellation_paths_are_unchanged` |
| S23 reservation/reconciliation intact | PASS | `test_s23_settlement_and_recovery_still_work_with_shadow_recording` |
| S24 learner isolation | PASS | `test_s24_learner_scope_reads_only_their_own_decisions` |
| S25 admin installation view | PASS | `test_s25_administrator_sees_installation_wide_counts` |
| S26 enforcement off | PASS | `test_s26_production_hard_quota_mode_remains_disabled` |
| S27 narration marker | PASS | `test_s27_every_async_narration_test_carries_the_repository_marker` |
| S28 eligibility copy | PASS | `test_s28_narration_eligibility_copy_exists_in_the_supported_locales` |
| S29 speech provenance | PASS | `test_s29_speech_provenance_never_claims_a_provider_statement` |
| S30 no accounting regression | PASS | `test_s30_each_capability_still_records_its_own_native_unit` |

These are synthetic fixtures with an injected clock. They prove the evaluator's
arithmetic and its non-blocking behaviour; they do **not** claim real provider
billing accuracy.

## 11. Reporting, dashboards, browser

* `summary()` gained a `shadow` block: evaluation count, per-verdict counts
  (`would_admit`, `would_deny`, `indeterminate`, `not_enforceable`),
  per-dimension totals, a bounded recent sample, and `enforced: false`.
* The **Usage policy** card gained a shadow section stating *"Shadow only — no
  request was refused"*, with evaluations / would-deny / indeterminate counts and
  the last few decisions in their native unit. New strings in English, German and
  Persian.
* Learner and administrator pages both render it from the real API; the learner's
  request reads only their own ledger, the administrator's reads the installation.

Browser (`web/tests/e2e-live/ai-usage.live.ts`, real backend + production build):
**18/18 passed** — the C8 sixteen plus two new cases:

* *C9 shadow verdicts are shown and enforce nothing* — the shadow section is
  visible, states *"no request was refused"*, shows a non-zero would-deny count
  (the fixture's two-image dispatch against a limit of one) and a non-zero
  indeterminate count (narration has no bounded audio duration before it runs);
* *C9 a learner sees only their own evaluation, in Persian* — the learner's own
  shadow section renders, no other account's data is present, and the section is
  localized (`ارزیابی سایه`, `هیچ درخواستی رد نشد`).

The fixture configures the policy **before** its dispatches, so every verdict on
the page came from the real accounting path: the seeded ledger holds
`would_deny: 1`, `would_admit: 2`, `indeterminate: 2`, `not_enforceable: 2`, and
no page writes a verdict by hand. Evidence: `evidence/c9/screenshots` (17 PNG),
`evidence/c9/playwright.log`, `evidence/c9/pytest-*.log`, `evidence/c9/web-build.log`.

### Regression tallies

| Suite | Result |
| --- | --- |
| Dedicated C9 suite | **32 passed** |
| `tests/services/llm` + `tests/services/narration` | **919 passed**, 3 failed — the pre-existing `claude_code` login-copy and 2× `github_copilot` unavailable-model failures, identical to C6/C7/C8 |
| Embedding + imagegen + media + videogen + narration routing/eligibility | **286 passed**, 0 failed |
| `tests/api` (whole tree) | **1223 passed**, 23 skipped, 3 failed — all three reproduce identically at C8 baseline `b964a6d98` (verified by exporting `git archive b964a6d98` and running them there); one asserts `'\\tmp' == '/tmp'`, i.e. Windows-specific |
| `tests/api/test_ai_usage_api.py` | 6 passed |
| `test_narration_routing.py` + `test_narration_eligibility.py` | 76 passed (was 61 passed / 15 failed) |
| `tsc --noEmit` | 0 errors |
| Production build | success |
| `eslint` (changed files) | clean |
| `contracts:check` | pass |
| `i18n:check` | red on the pre-existing `vi`/`zh` parity gaps; every C9 key was added to `en`, `de` and `fa-IR` |

No suite was weakened, skipped or narrowed to reach these numbers.

## 12. Remaining hard-enforcement blockers

1. No provider returns a usage document for media or speech, so a "confirmed"
   charge does not exist for them; the upper bound is the only defensible figure
   and it can exceed real spend.
2. Two speech dimensions are derived, so a limit built on them would stack two
   estimates. They are `enforcement_eligible: false`.
3. Installation-wide thresholds are evaluated across independent per-owner SQLite
   files, which cannot be made atomic without a different storage/topology
   decision (section 4).
4. Audio seconds and audio tokens have no pre-dispatch bound, so a narration
   request is structurally `indeterminate` on those dimensions.
5. Six `REASON_COPY` sentences from section 9 remain absent from the `en` bundle.
6. Narration's per-lesson USD budget is still a second, narrower gate that is not
   reconciled with the policy evaluator.

No threshold in this phase is a spending ceiling, and no shadow verdict is an
enforcement denial.

## 13. C10 readiness

**GO** for: reconciling the narration USD budget with the policy evaluator,
completing the missing `REASON_COPY` keys, and deciding the single-owner
transactional mechanism that installation-wide enforcement would need.

**NO-GO** for production hard quota enforcement, for claiming guaranteed spending
ceilings, and for claiming multi-user atomic admission.

## 14. Recommended next phase

Smallest justified next phase: **C10 — enforcement readiness assessment**, which
(a) evaluates the shadow data recorded by C9 against real traffic to decide per
dimension whether enforcement is defensible, (b) reconciles the two narration
gates, and (c) specifies the transactional mechanism installation-wide limits
would require — without enabling enforcement.
