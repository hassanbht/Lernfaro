# Phase 1J.3-C10 — Enforcement readiness, atomic organization quota prototype, narration budget reconciliation

C9 could say *what a gate would have decided*. C10 asks a different question:
**could the Product actually enforce that decision?** The answer is not one
answer, and this phase exists to stop the single word "enforceable" from being
spread over nine dimensions that differ in every way that matters.

The result, in one line: **counting a native unit before dispatch is enforceable
per owner; computing a spend from it is not; and nothing installation-wide is
atomic today.** All enforcement stays off.

---

## 1. Baseline

| Item | Value |
| --- | --- |
| Product checkout | `D:\Project\DeepTutor-Product` @ `0f4e2629ef6a5600548ffdd2001b68661b965ee2`, 152 untracked entries, unchanged before and after |
| Integration worktree | `D:\AI\integration\lernfaro`, common dir `D:/Project/DeepTutor-Product/.git` |
| Branch | `product/lernfaro-consolidated-j3c` |
| Starting HEAD | `822abefbb93120d7d402a59d01c0b99034398757` (C9 final, verified ancestor) |
| Starting worktree | clean (0 entries) |
| Final HEAD | the documentation commit containing this file |

No new worktree, no new phase checkout, no writes to the Product checkout.

## 2. The C9 accounting baseline this phase builds on

C9 left six families converging on `reservations.reserve()`: chat and agent loop
(via `CallMeasurement._admit` → `admit_dispatch`), embeddings, image, video and
narration (via `begin_media_dispatch` / `begin_narration_dispatch`). One
`ai_reservations` row per dispatch per owner, in that owner's `usage.sqlite3`;
media units in `ai_media_invocations`; shadow verdicts in `ai_shadow_decisions`,
unique on `(reservation_id, dimension)`, 30-day retention, `enforced: 0` on every
row. `mode` accepts only `audit_only` and a file that asks for anything else is
rejected, not half-honoured.

C10 adds two diagnostic fields and no new authority: `contributing` (which
reservation ids fed a verdict, bounded to five with an unbounded count) and a
persisted `atomic_across_owners` flag per decision, exposed through the summary
and the administrator card.

## 3. Enforcement eligibility, in one table

Full reasoning per dimension is in
[`LERNFARO_ENFORCEMENT_ELIGIBILITY_MATRIX.md`](LERNFARO_ENFORCEMENT_ELIGIBILITY_MATRIX.md).

| Dimension | Verdict | Why, in one sentence |
| --- | --- | --- |
| `llm_output_tokens` | **ELIGIBLE** | the cap is a real request parameter, so a per-owner reservation of `max_tokens` is a true upper bound on what the provider may generate |
| `images_requested` | **ELIGIBLE** | the count of requested images is exact before dispatch; a provider that fails returns fewer, which over-counts conservatively |
| `video_jobs_submitted` | **ELIGIBLE** | one submitted job is one job, whatever it later costs |
| `tts_input_characters` | **ELIGIBLE** | the characters are counted from the approved text before any provider is chosen |
| `llm_input_tokens` | CONDITIONALLY_ELIGIBLE | input is counted by the application's own estimator; it is a defensible upper bound only if the estimator over-counts for the routed model, which no test here proves |
| `embedding_input_tokens` | CONDITIONALLY_ELIGIBLE | there is no output side to bound, but the input estimate assumes one tokenizer and the Product routes several embedding models |
| `tts_audio_seconds` | NOT_ELIGIBLE | the duration does not exist until the audio does |
| `tts_audio_tokens` | NOT_ELIGIBLE | derived from that duration at a published rate; a derived number cannot be a pre-dispatch bound |
| `tts_input_tokens` | NOT_ELIGIBLE | derived from characters, and only Gemini bills that way |

And the sentence the matrix exists to make obvious: **no dimension is a spending
ceiling.** A count cap bounds a count. The money a count becomes depends on
size, quality, duration, resolution, model, free tier and whatever the provider
reports — none of which an admission decision can see.

## 4. Shadow boundary behaviour (gate B)

Evaluation still runs **after** the reservation commits, excluding its own id.
C10 verified the ordering against every path that reaches it:

| Path | What happens | Evidence |
| --- | --- | --- |
| Normal reservation | reservation commits, then one decision per configured dimension | R1 |
| Duplicate idempotency key | the existing reservation is returned; no new reservation, no new decision | R4 |
| Rejected admission (`mode: enforced` at the *reservation* boundary) | nothing is reserved, so nothing is evaluated; no decision is invented | R2 |
| Local validation failure | raises before any reservation; nothing recorded | existing C5/C6 tests |
| Cached operation | a cache hit returns before `admit_dispatch`; no reservation, no verdict | `narration/service.py` cache branch |
| Unowned background operation | accounted in the deployment ledger, labelled installation scope | `UNOWNED_OWNER` branch |
| Missing policy | empty policy, one file check, zero decisions | S1-adjacent, C9 |
| Malformed policy | `load_policy` returns unconfigured and logs; no decisions, no failure | `usage_policy.load_policy` |
| SQLite busy/locked | the decision write is swallowed and logged; the dispatch proceeds | R3 |
| Shadow-evaluation exception | `_record_shadow_decision` catches `Exception`, never raises | R3 |
| Concurrent reservation | each dispatch gets its own reservation id, so each gets its own row set | R5 |
| Crash between reservation and decision | the reservation exists with no verdict; **nothing reconstructs it**, so a later reader sees a real gap rather than a fabricated verdict | design |
| Crash after decision, before transport | the verdict exists describing a dispatch that never happened; the reservation is resolved by `recover_stale` as unsent | `recover_stale` |

R3 is the load-bearing one: a failing diagnostic write returns `admitted=True`,
because a shadow verdict is evidence, not a gate.

## 5. Per-owner atomicity (gate D)

Within one `usage.sqlite3`, `BEGIN IMMEDIATE` on a single connection serializes
read-decide-write, and the admission counter, the reservation insert and the
duplicate-key check are one transaction. That is what C5–C8 already rely on.

R5 adds the concurrency evidence: eight threads reserving 20 tokens each produce
eight rows and a reserved total of 160 — no lost update, because the write is
serialized rather than read-modify-written outside a transaction.

What the schema **cannot** do: enforce anything installation-wide, because the
files are independent. Reading six of them and summing gives a report; two
writers can each read 900 under a limit of 1000 and each commit 100 into their
own file.

### A labelling defect this audit found and fixed

C9 labelled a decision's scope as installation-wide whenever *any* configured
limit was installation-scoped. With one installation-wide dimension and five
per-user ones, every per-user verdict was then reported as installation-wide and
carried `atomic_across_owners: false` — telling an administrator that a
single-account threshold had been computed across every account. The scope now
travels with the limit that produced it (plus the unowned-operation case), and
R25b pins it.

## 6. Installation-wide atomicity prototype (gate E, and its limit)

`deeptutor/services/llm/admission_authority.py` — an installation-scoped
authority with one row per `(dimension, window)` claimed under `BEGIN IMMEDIATE`.
Design and the exact guarantee boundary:
[`LERNFARO_INSTALLATION_QUOTA_ATOMICITY_DESIGN.md`](LERNFARO_INSTALLATION_QUOTA_ATOMICITY_DESIGN.md).

Evidence, all on temporary databases under `D:\AI`:

| Property | Test | Result |
| --- | --- | --- |
| One winner when one unit of capacity is left | R6 | pass |
| Six real OS processes race for one slot | R7 | pass — exactly one `admitted`, counter 60 |
| A retried claim is not a second claim | R8 | pass — `duplicate_claim`, counter unchanged |
| Crash leaves capacity held, not released | R9 | pass — 300 of 500 stays occupied; the next 300 is refused |
| Partial synchronization is visible | R10 | pass — `difference: 60`, `consistent: false` |
| Settlement and release are idempotent | R11 | pass |
| UTC hourly / daily boundaries | R12, R13 | pass |
| Held capacity still presses on the counter | R14 | pass |

**No production activation path exists.** Nothing under `deeptutor/` imports
`admission_authority` except itself; `admit()` is called only from the test
suite; `GUARANTEE` states in code that admission is atomic inside the file and
consumption is not atomic at all.

## 7. Why cross-ledger atomicity is not claimed (gate F)

The prototype makes the *decision* atomic and leaves *recording* where it is.
That is a deliberate, stated split, not a partial rollout: a claim that is never
settled shows up as a positive `reconcile` difference, and a fallback settlement
inside the owner ledger happens after the claim. Nothing in this phase writes to
two databases and calls the pair a transaction, and there is no second billing
ledger — the owner's `usage.sqlite3` remains the only record of consumption.

## 8. Narration's USD budget, reconciled (gate G)

Two gates, unchanged and in this order:

1. **Eligibility** (`narration/eligibility.py`) — may this provider be used at
   all for this audience? Fail-closed; no recorded determination means blocked.
2. **Per-lesson USD budget** (`narration/service.py:NarrationBudget`) — blocks
   before the call when no ceiling is approved or the *estimate* would cross it,
   then charges the *actual* cost once, after a successful call, per lesson.

3. The native-unit usage policy (shadow) — reports what a count gate would say,
   and refuses nothing.

Findings: the USD budget is authoritative for Narration and stays so. It prices
before dispatch from the verified table (`PriceUnknown` blocks rather than
defaults to zero), it never charges a request that was refused or failed, and a
cached second request costs and counts nothing (R20, R21). It is per lesson, so
it cannot express an installation-wide ceiling — which is exactly the gap the
shadow policy reports and does not fill. Retries inside one lesson share the
budget object, so a retry loop cannot creep past the ceiling. **Monetary
enforcement remains not ready**, and the two policies are documented as separate
rather than merged into one number that would misrepresent both.

## 9. Narration localization (gate H)

Six `REASON_COPY` sentences were absent from `en`: `credentialMissing`,
`providerDisabled`, `providerNotApproved`, `providerNotConfigured`,
`routeDisabled`, `invalidRoute`. `de-AT` and `fa-IR` already translated them,
which is why the defect was invisible in those locales and visible as raw keys in
English.

Fixed: English (source), German (translated), `de-AT` and `fa-IR` (already
correct, verified present), and `zh`/`uk`/`pl`/`fr` now carry the English source
so the key resolves instead of rendering as `credentialMissing`. Those four
remain untranslated for these six strings — an honest fallback, not a fabricated
translation.

R23 is the guard: it parses `REASON_COPY` from the component, asserts all eight
keys resolve in all eight bundles, and asserts the German and Persian values are
actually translations rather than the English string repeated. The i18n parity
checker was not weakened; the pre-existing `vi`/`zh` gaps remain as they were
(`zh` gains six English keys, which is a *smaller* problem than rendering keys).

## 10. Provider usage provenance

- **Chat / agent loop.** `requested_model` and `actual_model` are separate
  columns and `usage_policy` separates them for this reason: a gateway may route
  a request to a model the caller never named, and a cap is not a price list.
  Failover is bounded by `attempt_index`, and each attempt is its own reservation,
  so two attempts are two rows — never one row updated twice.
- **Embeddings.** Bounded input, no output side. The bound assumes the routed
  model's tokenizer; no test in this repository proves token counts across the
  several embedding models the Product can use, so the dimension is
  conditionally eligible.
- **Images.** Requested count is exact; the charge depends on size and quality,
  which no admission decision reads.
- **Video.** A submitted job is a job. Duration, resolution and completion are
  known only afterwards, and one job has no fixed price.
- **Narration.** Five distinct things stay distinct: characters sent (a fact),
  derived input tokens (an estimate), decoded duration (measured from the bytes),
  derived audio tokens (25 per second, not provider billing), and confirmed
  charges (which this deployment has no document for).

## 11. Acceptance results

R1–R30: **31 passed**, one test per requirement plus R25b (the scope-labelling
regression), in `tests/services/llm/test_enforcement_readiness.py`. The
multi-process race (R7) spawns six `python` subprocesses against one database;
nothing is mocked and no clock is the wall clock by accident.

Plus the C9 suite: 32 passed, unchanged.

No requirement is reported as passing without a test that ran.

## 12. Browser

The C9 suite was preserved and extended by one case: *an installation-wide
verdict says it is not atomic, and nothing can enforce it*. It asserts the amber
notice, a per-row `Non-atomic across owners` marker, scope and contributing
count per verdict, the two disclaiming sentences (*"a threshold is not a
guaranteed spending ceiling"*, *"Hard quotas are not enabled"*), that no button
inside the section and no control named "enforce" exists, and that the section
neither overflows horizontally nor vertically.

**19/19 passed** on a fresh seed against the real backend and the production
build. Evidence: `evidence/c10/screenshots` (19 PNG), `evidence/c10/playwright.log`.

The fixture now configures its image cap **installation-scoped**, so the run
produces one verdict whose numbers come from two owner databases and six that do
not — the case cannot pass on a page that labels everything the same way.

Visual review of `C10-admin-shadow-card.png` (the card element, because this
layout's full-page capture leaves the lower cards unpainted — the same in C9):
vendor and disclaimer copy legible, no untranslated keys, the verdict leads its
own line so it cannot be clipped by a long number, and the counts agree with the
ledger (7 evaluations, 1 would-deny, 2 indeterminate). The apparent cut at the
card's right edge was measured (`scrollWidth == clientWidth`) and is right-aligned
text sitting flush, not overflow — now asserted in the test.

Three browser findings were fixed rather than worked around:

1. the pre-existing B4 test read the DOM before the fetch resolved and failed
   ~1 run in 3; it now polls, with the same assertions;
2. the shadow rows clipped their own verdict label at 1280 px, so the verdict
   moved to its own line;
3. the first capture of the section was an element shot of an inner div without
   padding; the reviewed artefact is the whole card.

## 13. Regression counts

| Suite | Result |
| --- | --- |
| `tests/services/llm` + `tests/services/narration` | **950 passed**, 3 failed — the same pre-existing `claude_code` login-copy and 2× `github_copilot` unavailable-model failures as C6–C9 |
| embedding + imagegen + media + videogen + narration routing/eligibility | **286 passed**, 0 failed — identical to the C9 baseline |
| `tests/api` (whole tree) | **1223 passed**, 23 skipped, 3 failed — the same three as C9 (plugins wheel subprocess, render-storage local browser, subagents roundtrip), all reproduced at the C8 baseline during C9 |
| `tsc --noEmit` | 0 errors |
| Production build | success |
| `eslint` (changed files) | clean |
| `contracts:check` | pass |
| `i18n:check` | red on the pre-existing `vi`/`zh` parity gaps; `zh` is back to **128** English keys with no entry, i.e. the same count C9 left |
| Playwright (live, real backend) | **19/19 passed** |

No assertion was weakened, no failure suppressed, and no count above is carried
over from the C9 report.

## 14. Attack surface and privacy (R24–R30)

A learner's summary reads only their own ledger (R24); an administrator's
verdict states its scope and its provenance, and a non-atomic verdict says so in
words (R25); an unknown unit never produces a projection, so no guarantee can be
read from it (R26); `mode: enforced` is still rejected (R27); a late settlement
moves no tokens between windows (R28); media dispatches still reserve zero tokens
and keep their native unit (R29); and no policy or accounting path opens a socket
(R30).

## 15. Remaining blockers

1. Input token estimates are not proven per model, so `llm_input_tokens` and
   `embedding_input_tokens` stay conditionally eligible.
2. No provider usage document exists for Azure/Gemini speech, image or video in
   this deployment, so no charge is confirmed and no spending ceiling is
   claimable.
3. Narration's duration and token dimensions have no pre-dispatch bound.
4. Installation-wide limits have an atomic prototype but no integration: the
   claim would have to be acquired inside `reserve()` before the owner write, and
   the reconciliation path has to become routine.
5. The six eligibility strings remain untranslated in `zh`/`uk`/`pl`/`fr`.

## 16. Next phase

**GO** for C11: a readiness-hardening phase that (a) proves input token estimates
against the models actually routed, (b) integrates the admission authority behind
a flag that still cannot reach production, and (c) adds provider usage documents
for one speech provider end to end. **NO-GO** for enabling any threshold, for a
spending guarantee, and for presenting the prototype as an installation quota.

## 17. Confirmations

No paid provider was called (every test uses fakes or local files; R30 asserts no
socket is opened). No data was migrated or deleted. No licensing change, no
Sub2API acknowledgement, no push, no PR, no tag, no public GitHub activity. Only
the two servers this phase started were stopped.
