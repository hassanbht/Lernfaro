# Phase 1J.3-C5 — dispatch safety, usage dashboards, browser acceptance

Continues C4 in the Product-owned worktree. Two halves: close the dispatch-state
safety gap in the ledger, then put the accounting on screen.

**C5 is not complete.** The backend safety correction is done and tested, the
dashboards build, typecheck and lint clean, and a real learner produced real
confirmed usage through get-tok. The browser acceptance suite was written and
executed but **failed at the login step**, so gates G and H are `NOT_TESTED` and
no claim is made that the dashboards render correctly for a user.

## 1. Verified starting state

| Item | Value |
| --- | --- |
| Original checkout | `D:\Project\DeepTutor-Product` |
| Original HEAD (unchanged) | `0f4e2629ef6a5600548ffdd2001b68661b965ee2` |
| Original untracked entries (unchanged) | 152 |
| Worktree | `D:\AI\integration\lernfaro` |
| Branch | `product/lernfaro-consolidated-j3c` |
| Starting HEAD | `33552dd1bcd23718fd2cce34151cad970b79b5d3` |
| Git common dir | `D:/Project/DeepTutor-Product/.git` |

All writes used absolute paths under the worktree.

## 2. Dispatch-intent safety correction

### The defect

C4 recorded dispatch as `dispatch_proven = 1`, set by `begin_dispatch()` with the
failure **swallowed**:

```python
try:
    mark_dispatched(self.reservation_id)
except Exception:
    logging.getLogger(__name__).exception("Unable to record AI dispatch intent")
```

`measure_provider_call` then called `call(**kwargs)`. So if that one SQLite write
failed — a lock timeout, a full disk, a torn file — the request went to the
gateway while the row still read `dispatch_proven = 0`. `recover_stale` treated
`0` as "provably never dispatched" and released the capacity as free.

That is exactly the state the brief asks about: a request that reached get-tok
while the ledger described it as definitely undispatched. It is a real path, not
a theoretical one, because the failure mode is the write itself.

### The correction

"Never dispatched" is now a **fact on the row**, not the absence of a flag.

* `ai_reservations.dispatch_state` with three values:
  `not_attempted` (default), `intent`, `unknown_legacy`.
* `mark_dispatch_intent()` runs `BEGIN IMMEDIATE`, sets
  `dispatch_state='intent', dispatch_proven=1`, verifies `rowcount == 1`, and
  raises `AccountingUnavailable` if the row cannot be recorded.
* `CallMeasurement.begin_dispatch()` no longer catches it. The write is verified
  **before** `call(...)`, so a raise means nothing was sent.
* `recover_stale` releases only `dispatch_state = 'not_attempted'`; `intent` and
  `unknown_legacy` are held at their full reservation.
* `release_proven_non_dispatched` requires the positive `not_attempted` record in
  both the proposal logic and the guarded `UPDATE`.

### Migration

`_migrate_dispatch_state` runs on every writable connect, is idempotent, and only
touches a ledger that predates C5:

| Pre-C5 row | Migrated to | Why |
| --- | --- | --- |
| `dispatch_proven = 1` | `intent` | a dispatch was recorded |
| `dispatch_proven = 0` and still `reserved` | `unknown_legacy` | cannot prove nothing was sent |
| `dispatch_proven = 0` and terminal | `not_attempted` | already settled; nothing to release |

Legacy rows are therefore held, never freed. Read paths use
`select_columns()`, so an un-migrated ledger still reports instead of failing
with `no such column`.

## 3. Reservation lifecycle

```
reserve()            → state=reserved, dispatch_state=not_attempted
begin_dispatch()     → dispatch_state=intent          (durable, verified, pre-transport)
transport            → the request leaves (or does not)
settle_dispatch()    → settled | held_conservative | released
recover_stale()      → not_attempted ⇒ released (0 charge)
                       intent / unknown_legacy ⇒ held at full reservation
reconcile()          → mark_reviewed_hold_retained (no capacity change)
                       release_proven_non_dispatched (only from not_attempted)
```

The distinctions the brief asks for are preserved: never attempted / may have
occurred / gateway acknowledged / provider responded / completed / failed /
cancelled / timed out / ambiguous. `intent` says only "may have occurred" — it is
not acknowledgement.

## 4. Tests (S1–S10)

`tests/services/llm/test_dispatch_safety.py` — 11 tests:

| Case | Test |
| --- | --- |
| S1, S2 | `test_reservation_and_intent_are_both_durable_before_the_transport` — the fake transport reads the ledger at the instant it is invoked and sees one row already at `intent` |
| S2 (failure path) | `test_a_failed_intent_write_refuses_to_dispatch` — the transport is never called; the row stays `not_attempted` |
| S3 | `test_crash_before_intent_never_fabricates_confirmed_usage` |
| S4 | `test_crash_after_intent_cannot_be_released` |
| S5 | `test_crash_during_transport_is_recovered_conservatively` |
| S6 | `test_duplicate_settlement_does_not_double_count` |
| S7 | `test_concurrent_reconciliation_attempts_apply_exactly_one_decision` |
| S8 | `test_the_migration_treats_every_legacy_reserved_row_as_unknown` (builds a real C4-schema database) and `test_a_legacy_row_is_refused_for_release` |
| S9 | `test_an_ambiguous_row_is_not_reopened_or_charged_twice` |
| S10 | `test_reporting_keeps_every_capacity_category_separate` |

No claim of exactly-once billing is made anywhere.

## 5. Learner dashboard — `/settings/ai-usage`

Native Product page (`app/(settings)/settings/ai-usage/page.tsx`), reachable from
the existing settings navigation (a leaf added to `settings-pages.ts`).

Shows confirmed input/output/total, estimated, active reserved, conservatively
held, released, unknown-usage requests, request outcomes, confirmed usage by
model and by capability, and a paginated request history with period selection.
No quota progress bar — hard quotas are not active. An unavailable cost is never
rendered as currency.

## 6. Administrator dashboard — `/admin/ai-usage`

`app/(admin)/admin/ai-usage/page.tsx`, linked from `/admin/users`. Three tabs:
overview (installation totals, status distribution, by user / capability / model /
provider, ledger diagnostics), request history with server-side filters and
pagination, and reconciliation.

Authorization is the backend's `require_admin`; hiding the route is not the
control.

## 7. Reconciliation interface

Queue rows carry their own proposals, so the UI cannot offer an action the server
would refuse. A decision requires a reason; the release button is disabled unless
`release_proven_non_dispatched` is in `allowed_actions`; a 409 reloads the
authoritative state. No token editing, no bulk release.

## 8. Embedding coverage

`deeptutor/services/embedding/adapters/openai_sdk.py` still constructs its own
`AsyncOpenAI` outside `CallMeasurement`. It is classified
`accounting_coverage = unverified_or_unmetered`, returned as data by
`usage_reporting.coverage()` and rendered as a notice on both dashboards. Neither
page claims total AI-provider spending. Hard-quota readiness stays `false`.

A future adapter would have to record embedding batches as their own charge; chat
token accounting is not reused.

## 9. API and authorization contracts

Unchanged from C4: `/api/ai/usage/me`, `/me/requests` (owner from `require_auth`);
`/api/admin/ai/usage/{summary,users,capabilities,models,requests,diagnostics}`
and `/reconciliation{,/{id}}` behind `require_admin`. Reporting is `mode=ro`.

The only contract addition is `coverage` on summaries.

## 10. Authenticated learner usage — what actually ran

`tests/e2e_fixtures/ai_usage_fixture.py` seeds a real administrator, learner A and
learner B, points the installation at the pinned `lernfaro-gettok:30a9779` gateway
and dispatches **as learner A**, inside that learner's own request context,
through the agent-loop client.

Result of `seed`:

* 2 reservations, both `dispatch_state=intent`, both settled, owner = learner A's
  id, in `data/users/<learner-a>/user/usage.sqlite3`;
* `reported_total_tokens = 18` each → **36 confirmed tokens**;
* fake-upstream receipts incremented, so the dispatches really went out.

Learner B's ledger stayed a separate, empty file.

This proves the accounting side of the learner journey. It does **not** prove the
dashboard displays it, because the browser run did not get that far.

## 11. Browser acceptance — the result

`web/tests/e2e-live/ai-usage.live.ts` implements B1–B14 and is registered in
`scripts/e2e/live-suite-manifest.json`.

It was executed against a live stack: backend `uvicorn` on 127.0.0.1:8331 with the
seeded home, web `next start` on 127.0.0.1:3000 from a build stamped with
`NEXT_PUBLIC_API_BASE=http://127.0.0.1:8331`.

```
1 failed, 10 did not run
B1/B2  page.waitForURL: Timeout 10000ms exceeded  (loginThroughForm)
```

The login step did not complete. The API itself is healthy — the same credentials
return `200` from `POST /api/auth/login` — so the failure is in the page/browser
plumbing of this run, not in authentication. It was not diagnosed further.

**No screenshot, trace or browser assertion is claimed.** B1–B14 are `NOT_TESTED`.

## 12. Backend and frontend regression

| Check | Command | Result |
| --- | --- | --- |
| Reservation, reconciliation, reporting, API tests | `pytest tests/services/llm tests/api/test_ai_usage_api.py` | **854 passed, 3 failed** |
| The 3 failures | — | the known C3R1/C4 trio (claude_code missing-login, github_copilot unavailable-model ×2), reproduced on the untouched checkout |
| Snapshot of the new safety tests | `pytest tests/services/llm/test_dispatch_safety.py` | **11 passed** |
| Typecheck | `npx tsc --noEmit` | **0 errors** |
| Lint | `npm run lint` | **0 errors, 58 warnings** (2 that this phase introduced were fixed) |
| Build | `npm run build` | **exit 0** |

Not run: `contracts:check` (no route contract changed), `i18n:check`, the
Playwright unit suites, and any frontend test beyond typecheck/lint/build.

## 13. Known baseline failures

Unchanged and unrelated: the three provider tests above. The `tests/app` and
`tests/runtime` failures from C4's comparison (13 here vs 47 on the untouched
checkout) are untouched by this phase.

## 14. Remaining blockers

1. **Browser acceptance did not run** — the gate that decides this phase.
2. Embeddings are unmetered; hard quotas remain NO-GO.
3. The web client's API base is inlined at build time, which makes a live browser
   run depend on a stamped rebuild.
4. No held or in-flight row was produced by the fixture, so B4's labels were never
   checked against live non-zero data.

## 15. C6 readiness

**NO-GO for declaring C5 done.** The backend is ready; the UI is unverified. C6
should begin by making the browser suite pass against a live stack — that is the
smallest next phase, and nothing else should be built on top of unverified
dashboards.
