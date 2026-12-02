# C20 — proposed live tests (not authorized or ready to dispatch)

`REAL_UPSTREAM_DISPATCH_ALLOWED=false`. Neither test was executed. Separate
owner authorization is mandatory after credential configuration, successful
read-only discovery, approval, applicable gateway/provider terms review, and
agreement on a monetary budget and pricing. No token count alone is a spend
ceiling. Do not accept terms, top up, alter balances or rotate keys automatically.

Candidate `gpt-6` is only a provisional exact ID, not a superiority claim; use it
only if authenticated discovery advertises it and the operator approves it.
Otherwise choose one advertised ID and revise this plan before approval. Both
tests use the same ID; no second model or hidden model failover.

## L1 — basic response

Proposed one non-streaming `POST /v1/chat/completions` with the approved exact
model, a synthetic prompt such as `Reply with OK.`, maximum 32 output tokens,
30-second timeout, one Product wire request, no retries, one upstream dispatch
maximum, and no failover. Record status, exact requested/returned model, parseable
output, usage receipt and correlation identifiers without secrets or private
content. A direct API call alone does not demonstrate Product canonical accounting.

## L2 — Course Factory JSON

Only after L1 succeeds: one synthetic course source (e.g. a two-sentence public
fact), one `POST /v1/chat/completions` through the approved Course Factory path,
same model, non-streaming JSON-object response, application schema validation,
exact model identity and canonical authenticated reservation/intent/settlement
evidence. Target one request, maximum 256 output tokens, 120-second timeout,
no retries or failover, maximum one upstream dispatch. This is an intended cap,
**not currently an enforceable operational plan**: current Course Factory uses
8,000 output tokens and `max_retries=1`, and transport compatibility paths may
retry. Do not perform L2 until a separately reviewed mechanism establishes the
stated caps without bypassing approval or accounting; otherwise revise and seek
new explicit authorization for the actual limits. JSON-object mode is not strict
schema enforcement; validate the actual course schema locally.

## Boundary and stop conditions

The gateway can retry or fail over internally: one Product wire call is not a
guarantee of one upstream dispatch. Obtain operator-verifiable gateway controls
and evidence that internal retries and failover are disabled and the maximum
upstream dispatch count is one; otherwise neither test is ready. Fix endpoint,
API format, one key and no model substitution, and verify response-format retry
behavior before dispatch. Agree a monetary ceiling using actual pricing, input,
output, minimum charges and possible gateway accounting; if no enforceable
ceiling is available, explicitly disclose and obtain authorization for the
residual risk, never claim a ceiling. These calls may consume quota or incur
charges. Stop on 401/403/429, any non-2xx, timeout or ambiguous result, model
mismatch, missing usage, malformed output, schema failure, accounting mismatch,
unbounded retries, missing consent, or any unexpected dispatch. Never retry an
ambiguous attempt. Preserve sanitized status and codes, timestamps, request
counts and receipt/ledger identifiers; no prompts containing real user data.
