# C19-R5 — Sub2API integration acceptance

## Verdict: BLOCKED — mandatory browser and persisted-ledger acceptance not completed

Starting SHA: `9c651d3f15b7709e4695654d54b0f163f0523378` on
`product/phase-0.5-preserve-product-layer`.

## Preservation

The C19-R4 tracked diff was captured before execution at
`D:\AI\release-validation\c19r5\evidence\c19r4-tracked.patch`; its status,
diff stat, untracked-file inventory, and Product model-catalog SHA are recorded
beside it. No reset, clean, restore, Product-data mutation, live Sub2API
Compose change, account change, real dispatch, or credentials-in-evidence action
was performed.

## Execution result

| Gate | Status | Evidence |
| --- | --- | --- |
| Isolated backend | PARTIAL | Started successfully on `127.0.0.1:18191`; `/health/live` returned 200. The harness later terminated its process when the managed command timeout elapsed, preventing a durable browser run. |
| Production frontend | BLOCKED | Initial `next start` was correctly identified as built with an old API base. A rebuilt `.next-c19r5` production bundle with `NEXT_PUBLIC_API_BASE=http://127.0.0.1:18191` exceeded the managed execution window before completion. |
| Browser provider persistence | NOT_TESTED | No valid isolated production frontend/backend pair remained alive long enough for B1–B22. Endpoint-only evidence is not substituted. |
| Twelve-model UI | NOT_TESTED | The code and focused tests remain, but browser selection/persistence was not completed. |
| Authenticated persisted ledger | NOT_TESTED | The Course Factory HTTP driver reached the adult-audience gate; its first account acceptance attempt was made after the backend had terminated. No ledger rows were fabricated or modified. |
| Course Factory E2E | NOT_TESTED | Not run to completion. |
| Focused C19-R4 regressions | PASS (prior isolated run) | 122 passed in the isolated C19-R4 home; not counted as C19-R5 browser evidence. |
| Live `/v1/models` qualification | BLOCKED | No live credential operation was performed; prior read-only outcome remains HTTP 401. |
| Team deployment | PASS (read-only) | Team SHA remains `8f47de2ca2b7d1ab7e596188869c8521526dd241`; tracked `deploy/*` deletions and untracked `sub2api/` were not changed. |

## Network exposure

Docker reports the live `sub2api` container published as `0.0.0.0:8080->8080/tcp`.
This permits LAN reachability unless blocked by the host firewall. The Product did
not alter the live Compose configuration. For a local-only gateway, the operator
should review the live Compose port mapping and explicitly bind it to
`127.0.0.1:8080`; PostgreSQL, Redis, administrator routes, and credentials must
remain non-public.

## Commit and push

No commit or push was made. The mandatory B, D, F, G, I, and J acceptance
criteria are unproven, so the C19-R4 changes remain preserved in the working tree
for a subsequent run with a durable isolated process supervisor.
