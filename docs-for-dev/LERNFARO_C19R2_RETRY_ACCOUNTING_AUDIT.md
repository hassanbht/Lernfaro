# C19-R2 — Retry and accounting audit

**Status:** root cause found and fixed; one dispatch per reservation restored for
single-key and gateway profiles.
**Date:** 2026-12-02
**Baseline:** `7df35054250ae3fa8a2da1151521ceab02a568bd`
**Related:** `LERNFARO_C19R2_SUB2API_BROWSER_E2E.md`,
`LERNFARO_C19R2_TEAM_DEPLOYMENT_READINESS.md`.

## 1. The finding

C19-R1 recorded that an HTTP 429 produced **two identical wire requests** while
the Product held **one** reservation. The question this phase had to answer was
where the second request came from and whether it could be billed.

## 2. Root cause

`deeptutor/services/llm/provider_core/openai_compat_provider.py`:

```python
api_key = self._key_pool.next()
attempts = max(2, len(self._key_pool))     # before
```

The `max(2, …)` floor made the retry unconditional. With a single configured
key, `self._key_pool.next()` returns the same credential again, so the second
attempt was **the same request, on the same key, to the same endpoint** — no
rotation occurred, and nothing new could be learned from it.

Attempts are issued through the OpenAI SDK with `max_retries=0`, so this was the
Product's own loop, not SDK retry behaviour.

## 3. Classification of the second attempt

Using the categories the phase asked for:

**B — after a definitive provider rejection**, with an important caveat.

* The Product received a complete HTTP 429 response before sending attempt two,
  so the outcome was *definitive as a refusal* and not an ambiguous timeout.
* A 429 does **not** prove the upstream performed no work: a gateway can accept
  the request, fail on rate limiting downstream, or account the attempt before
  answering. The Product therefore cannot treat the second attempt as free.
* Because the second attempt carried the same credential, it could only be
  rejected the same way — it added duplicate dispatch risk with no chance of
  success.

Not A (the request had already been answered), not C (the response was not
ambiguous), not D (there was evidence).

## 4. Resolution

One attempt per configured key, and no replay of a key that has already
answered 429:

```python
attempts = len(self._key_pool)
...
rotated = self._key_pool.next()
if rotated == api_key:
    raise            # no unused key left; do not resend the same one
api_key = rotated
```

What is preserved:

* key rotation across **distinct** credentials, which is the feature's purpose;
* `KeyPool.mark_429()` strike/cooldown accounting;
* failure classification, status mapping and error categories;
* every other provider that shares the transport — no provider-specific branch,
  no global removal of retries.

What changed: a single-key profile now makes exactly one wire attempt per
dispatch, so a Product reservation and a Product wire dispatch are 1:1 again.

## 5. Evidence

Deterministic probe (`D:\AI\release-validation\c19r2\`):

| Probe | Before | After |
| --- | --- | --- |
| `probe_429.py` (single key, gateway 429) | 2 identical `POST /v1/chat/completions`, `finish_reason=error`, `error_status=429` | test `test_r2_single_key_429_is_not_resent` asserts **1** |
| Two-key pool | 2 attempts on the same key | 2 attempts on **distinct** keys (`test_r2_rotation_to_a_different_key_is_still_allowed`) |

New suite `tests/services/llm/test_gateway_retry_safety.py` — **11 passed**:

| Test | Guarantee |
| --- | --- |
| R1 | one successful request → exactly one dispatch, provider usage reported |
| R2 | single-key 429 is not resent; rotation still works; a key is never replayed |
| R3 | ambiguous post-dispatch failure → `held_conservative`, full reservation charged |
| R4 | no wire retry after `mark_dispatch_intent`; `dispatch_state=intent` preserved |
| R5 | interrupted stream reports no usage |
| R6 | missing usage settles as `estimated` at the reserved amount |
| R7 | duplicate settlement is a no-op; charge unchanged |
| R8 | four concurrent requests → four reservations, four dispatches |
| R9 | accounting survives a reopened ledger |

Regression on the shared transport and Sub2API surface — **67 passed**
(`test_provider_pool.py`, `test_provider_retry_classification.py`,
`test_provider_auth_retry.py`, `test_sub2api_provider.py`,
`test_sub2api_protocol_matrix.py`).

R10 (get-tok does not regress): the get-tok integration is a separate container
and was not reconfigured; the shared retry-classification and pool suites above
are the regression surface for it and pass unchanged. No get-tok-specific test
was added, so R10 is recorded as **PASS (shared-transport regressions only)**.

## 6. Wire attempts versus upstream dispatches

These are different counts and must not be conflated:

| Layer | Count | Visibility |
| --- | --- | --- |
| Product reservation | 1 per logical call | Product ledger |
| Product wire dispatch | 1 per reservation (after this fix, single key) | Product logs / gateway access log |
| Sub2API internal upstream attempt | 0..n | **only the gateway knows** |

The team gateway keeps its own ledger (`usage_logs`, `input`/`output`/`cost`
columns) and applies its own account selection, retry, cooldown and failover.
Protocol probes against the isolated team instance showed it can re-dispatch
internally: one upstream 5xx removes the only account from rotation and later
calls return 429/503; an upstream model 404 is reported to the caller as 429
"all accounts rate-limited".

**Therefore:** Lernfaro cannot bound or meter the gateway's internal retries. A
Product reservation constrains *Product* dispatch, not the gateway's upstream
attempts. Any cost-control claim must be scoped to that boundary.

## 7. Accounting guarantees held in this phase

* Charges are conservative for unknown outcomes (R3), never free.
* Only a proven pre-dispatch failure is released (`P11` in the matrix suite).
* Settlement is single-shot (R7) and durable (R9).
* Attribution uses the authenticated owner (matrix `P21`) — with one open gap
  found in the Course Factory run: background generation recorded
  `user_id=local-admin` instead of the authenticated author. That is a Product
  identity-context gap in the worker path, not a Sub2API issue, and is recorded
  as a blocker rather than fixed here.
* No hard quota was enabled; admission stays `audit_only`.

## 8. Residual risk

1. A multi-key profile still rotates after a 429, which is a genuine second
   dispatch (different credential) — intentional, but it means "one dispatch per
   reservation" holds only for single-key profiles. Operators wanting strict 1:1
   should configure one key per gateway profile.
2. Gateway-internal retries and failover are outside Product accounting.
3. A gateway that maps a request to a larger model can exceed the reserved
   bound; the reservation is a capacity claim, not a spend ceiling.
