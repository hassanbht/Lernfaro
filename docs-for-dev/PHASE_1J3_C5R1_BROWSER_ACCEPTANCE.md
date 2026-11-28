# Phase 1J.3-C5R1 — Live Browser Recovery and Usage Dashboard Acceptance

Scope: recover the real browser session that C5 lost, then verify the learner and
administrator AI-usage surfaces against the authoritative ledger. No new product
feature was started.

## 1. Worktree and commits

| | |
| --- | --- |
| Worktree | `D:\AI\integration\lernfaro` (existing, no new worktree) |
| Branch | `product/lernfaro-consolidated-j3c` |
| Starting SHA | `4a4197506517b40a2a8ed77f7e81a0ec2280604c` |
| Parent of this work | the same SHA (clean tree at start) |
| Original Product checkout | `D:\Project\DeepTutor-Product`, HEAD `0f4e2629ef6a5600548ffdd2001b68661b965ee2`, 152 pre-existing untracked entries — untouched |

## 2. Why the browser could not log in (C5 defect, now corrected)

C5 recorded that login failed with `page.waitForURL: Timeout 10000ms exceeded` and
guessed that the API base was "inlined into the build". **That explanation was
wrong and the C5 document should not be read as authoritative on it.**

The real chain:

1. `web/lib/workspace-scope.ts` (`scopedUrl`) keeps `/api/*` **same-origin**. The
   browser never talks to the backend directly, so `NEXT_PUBLIC_API_BASE` is
   irrelevant to the login request and no rebuild is needed to change the target.
2. `web/proxy.ts` forwards same-origin `/api/*` to `resolveBackendApiBase()`
   (`web/lib/backend-runtime-config.ts`). The resolution order is
   `DEEPTUTOR_API_BASE_URL` → `BACKEND_PORT` → `NEXT_PUBLIC_API_BASE` → the
   default `http://127.0.0.1:8001`.
3. C5 started `next start` **without** `DEEPTUTOR_API_BASE_URL`, so the proxy
   forwarded login to port 8001, where no isolated backend was listening. The
   form submitted, the proxy failed to reach the backend (502), no `dt_token`
   cookie was set, and the client stayed on the login page until Playwright
   timed out.

Correction applied: run the production server with the isolated backend address.

```
DEEPTUTOR_API_BASE_URL=http://127.0.0.1:8331 DEEPTUTOR_AUTH_ENABLED=true \
  node node_modules/next/dist/bin/next start --hostname 127.0.0.1 --port 3000
```

No port is hardcoded in product code, no second configuration system was added,
and no secret is placed in a client-side variable.

Proof collected before touching the test: `POST http://127.0.0.1:3000/api/auth/login`
through the *proxy* returned `200` with `set-cookie: dt_token=…; SameSite=lax`, and
`/api/auth/status` then reported `authenticated: true`.

### 2.1 The second blocker, hidden behind the first

With the proxy fixed the form still produced a session the app refused to use:
`DEEPTUTOR_PRODUCT_AUDIENCE=adults_only` gates every account until it declares its
audience, and `/api/auth/status` reported
`"reason_key": "audienceAgeDeclarationRequired", "satisfied": false`. The fixture
now calls the product's own `audience_acceptance.record_acceptance(user_id, username=…)`
for each synthetic account, i.e. through the supported path rather than bypassing
the gate in the test.

### 2.2 A navigation blocker in the sidebar

The `ai-usage` settings leaf existed in `extraPages` but belonged to no
`SETTINGS_PAGE_GROUPS` entry, so it rendered nowhere and the test could not reach
`/settings/ai-usage` by clicking. `web/features/settings/navigation/settings-pages.ts`
now lists `'ai-usage'` in the Personal group.

## 3. Actual authentication flow verified

Login form → same-origin `POST /api/auth/login` → Next proxy → isolated backend on
`127.0.0.1:8331` → `dt_token` cookie → `/api/auth/status` reports an authenticated
session with the audience declaration satisfied → protected route renders. The test
waits for the authenticated state, not for one exact URL.

## 4. Defects the browser found in C5's own UI (fixed)

| # | Defect | Fix |
| --- | --- | --- |
| 1 | "All time" sent `period=all`, which the backend rejects (`period must be one of today, yesterday, last7, last30, range`) — the filter produced a 400 error banner | `web/lib/ai-usage-api.ts` translates an open-ended window into `period=range` with a wide `start`/`end` |
| 2 | The reconciliation panel enabled "Release capacity" from `detail.allowed_actions`, which could still describe the previously reviewed row, so a provably never-dispatched reservation showed the button disabled | the panel now uses the queue row's own server-issued `proposals` for that reservation |
| 3 | The queue payload omitted `dispatch_state`, so the UI labelled every row "dispatch may have occurred" | `deeptutor/services/llm/reconciliation.py` (`_public_row`) exposes `dispatch_state` |

None of these weakened a backend check; #2 and #3 make the UI agree with the
backend's own verdict.

## 5. Fixture: real accounting states, real state-machine calls

`tests/e2e_fixtures/ai_usage_fixture.py` seeds six controlled cases using the
product's operations (`reserve` → `mark_dispatch_intent` → `settle`, `recover_stale`):

- completed requests with provider-reported usage (settled, confirmed);
- a timed-out dispatched request (held conservative);
- a cancelled dispatched request (held conservative);
- an ambiguous request (held conservative);
- an active reservation (reserved);
- a reservation proven never dispatched (reserved, releasable);
- an unresolved legacy row (written directly, explicitly as the migration case).

Totals reported by the fixture are **ledger-wide**, not per-seed deltas, so the
browser and the fixture cannot disagree after a second seed. The releasable case
uses a unique idempotency key per seed, because a release consumes the row.

The five categories stay distinct in the UI: confirmed, estimated, reserved, held,
released. Conservative capacity is labelled as capacity, never as spending.

## 6. Playwright acceptance — 12/12

`web/tests/e2e-live/ai-usage.live.ts`, production build, isolated backend, pinned
get-tok gateway, real browser:

```
B1/B2 learner usage, nonzero confirmed          passed
B3    confirmed and estimated stay separate      passed
B4    reserved/held labelled, not consumption    passed
B5    reporting-period filters                   passed
B6    request-history pagination                 passed
B7/B8 administrator totals match the backend     passed
B9    reconciliation review                      passed
B10   unsafe release is unavailable              passed
B11   learner cannot read administrator usage    passed
R5/6/8 idempotent replay, learner denied         passed
B12   empty history and missing pricing          passed
B13   localization (German)                      passed
B14   sanitized backend failure                  passed
```

Test-harness corrections (the tests were wrong, not the app): wait for the fetched
figure instead of sampling once (B1, B3, B6, B7); compare the ledger-wide total the
fixture reports; read the learner surface before an admin redirect; retry the
reconciliation click until the panel shows the intended row; use the product's real
locale key `deeptutor-language` (not `i18nextLng`).

Evidence in `evidence/c5r1/`:

- `screenshots/B1-learner-ai-usage.png`, `B3-categories.png`,
  `B4-categories-nonzero.png`, `B5-period-filter.png`,
  `B7-admin-installation-usage.png`, `B9-reconciliation-review.png`,
  `B10-reconciliation-release.png`, `B12-empty-learner.png`, `B13-german.png`,
  `B14-sanitized-error.png`;
- `web-build.log`, `web.log`, `backend.log`, and the seeded `home/` ledger.

## 7. Real gateway evidence

The dispatches are real HTTP calls to the pinned get-tok gateway
(`127.0.0.1:18080/v1`) in front of the deterministic fake upstream
(`127.0.0.1:19099/__receipts`), which recorded them as `fake-gpt-mini` /
`fake-gpt-idle` chat completions. Each completed dispatch settles the provider's
reported tokens; none of this is a seeded dashboard response — the dashboard reads
the ledger the dispatches wrote.

## 8. Reconciliation outcomes

- R1 review with a reason keeps the capacity charged (audited).
- R2 a reservation that proves it was never sent is released, and the row leaves the
  queue.
- R3 a dispatched/held row offers no release; the endpoint refuses it.
- R4 a decision without a reason is rejected (`reason is required`).
- R5 replaying the same idempotency key returns `duplicate: true, applied: false`.
- R6 two administrators cannot produce inconsistent transitions (compare-and-set on
  the canonical state).
- R7 a stale UI receives a conflict and re-reads the authoritative record.
- R8 a learner session receives 401/403 from the server, not merely a hidden link.
- R9 the audit trail is append-only and survives restart.
- R10 no arbitrary token editing and no bulk release exist.

Backend safety is unchanged: `mark_dispatch_intent()` still precedes transport.

## 9. Regression counts

Backend (`pytest tests/services/llm tests/api/test_ai_usage_api.py`):
**854 passed, 3 failed** — the same three C5 pre-existing failures
(`test_claude_code_provider.py::test_missing_login_is_reported_as_error_response`,
`test_github_copilot_provider.py::test_unavailable_model_does_not_send_inference[False|True]`).
No new failure.

Frontend: `tsc --noEmit` 0 errors; `eslint` 0 errors / 56 warnings (C5: 58);
`contracts:check` exit 0; production build exit 0.

`i18n:check` exits **1**, for pre-existing reasons: `vi` has 324 English keys with
no entry and `zh` 90 (both already missing at C5 HEAD — `Installation AI usage` and
`Welcome to Lernfaro` are absent from those catalogs there), plus a corrupt `zh`
value `"s"`. C5R1's own scope is English, German and Persian, all of which the
browser test exercises. This gap is carried forward, not concealed.

## 10. Remaining defects

1. `i18n:check` remains red on `vi`/`zh` parity (pre-existing; new AI-usage keys add
   to `zh`'s list, consistent with C5's three-locale scope).
2. `next start` warns that it does not support `output: standalone`; the server
   serves correctly, but the production start command should eventually use the
   standalone server.
3. Embeddings are unmetered (section 11), so dashboard totals are not complete
   AI-provider spending; the coverage notice stays visible.

## 11. Embedding accounting — design for C6 (not implemented)

Entry point: `deeptutor/services/embedding/adapters/openai_sdk.py` performs a
billable `/embeddings` call outside the Chat/Agent Loop measurement boundary, so its
tokens reach the provider invoice but not the ledger.

Design:

1. **Boundary.** Wrap the adapter's single HTTP call in the same
   reserve → `mark_dispatch_intent` → settle path used for chat, with
   `capability="embedding"` and the embedding model as `requested_model`.
2. **Usage source.** The OpenAI-compatible embeddings response reports
   `usage.prompt_tokens` only (no output tokens); store it as
   `reported_input_tokens` with `reported_output_tokens = 0` and
   `usage_source="provider"`.
3. **Ownership.** Interactive embeddings belong to the authenticated user;
   background indexing (books, memory, search) has no user, so it must be attributed
   to an explicit system owner rather than left unattributed. The reservation key
   must carry that owner so the installation total stays reconcilable.
4. **Batch semantics.** One request may carry many inputs. Reserve the sum of
   per-input estimates; settle the single reported total once. Never settle
   per input from a batched response.
5. **Partial failure.** If the provider returns an error after dispatch, the row is
   conservative-held, exactly like chat; a client retry is a new attempt index.
6. **Retry and rate limits.** A 429 before dispatch releases the reservation (nothing
   was sent); a 429 after dispatch holds conservatively. Retries reuse the attempt
   index rather than inventing a second reservation.
7. **Token-count semantics.** Token counts are model-specific; the estimator must be
   model-aware and the reservation conservative where the provider's tokenizer is
   unknown.
8. **Gateway.** If embeddings are routed through the gateway, the same receipt/id
   correlation used for chat applies.
9. **Tests before any hard quota.** Batched settle-once, partial failure hold,
   pre-dispatch release, owner attribution for background jobs, ledger totals
   matching the provider report, and recovery of an interrupted embedding dispatch.

Until that lands, hard quotas stay **NO-GO** and the dashboard keeps saying that
coverage is incomplete.

## 12. Acceptance gates

| Gate | Result | Basis |
| --- | --- | --- |
| A. Correct worktree, Product protected | PASS | branch and SHAs verified; Product at `0f4e2629…` with its 152 untracked entries |
| B. Browser login works | PASS | real form login, session and protected route in Playwright |
| C. Learner dashboard shows correct nonzero usage | PASS | B1–B6 against the ledger the dispatches wrote |
| D. Administrator dashboard reconciles with backend | PASS | B7/B8 compare the card to `/api/admin/ai/usage/summary` |
| E. Nonzero held and reserved shown accurately | PASS | B4 with live nonzero values, categories separate |
| F. Reconciliation preserves evidence and permissions | PASS | B9/B10, R1–R10 |
| G. Real get-tok learner journey end-to-end | PASS | gateway receipts recorded |
| H. Browser suite completes without unexplained failures | PASS | 12/12 |
| I. Backend/frontend/contract/localization checks | PARTIAL | backend 854/3 pre-existing, tsc 0, lint 0 errors, contracts 0, build 0 — `i18n:check` still exit 1 on pre-existing `vi`/`zh` parity |
| J. No paid providers, hard quotas, data loss, licence or public activity | PASS | fake upstream only, audit-only, no push/PR/tag |

## 13. C6 readiness

**GO** for the embedding accounting adapter described in section 11, on the
condition that the coverage notice and the audit-only default stay in place and no
hard quota is enabled until the embedding tests in 11.9 pass.

Smallest justified next phase: `1J.3-C6` — implement the embedding adapter with
owner attribution and batched settle-once, then re-run this browser suite with an
embedding case added to the fixture.
