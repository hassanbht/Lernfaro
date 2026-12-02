# C19-R4 — Final Sub2API acceptance

## Verdict: PARTIAL — not complete

| Item | Result |
| --- | --- |
| Starting Product SHA | `9c651d3f15b7709e4695654d54b0f163f0523378` |
| Product data | PASS — tests used `D:\AI\release-validation\c19r4\pytest-homes` |
| Browser provider persistence | NOT_TESTED — no C19-R4 production-browser run completed |
| Browser saved state / masking | NOT_TESTED |
| Authenticated worker-owner propagation | PASS (focused regression) |
| Full persisted reservation/settlement attribution matrix | NOT_TESTED |
| Twelve runtime candidates | PASS (provider-scoped manual candidates) |
| Live `/v1/models` discovery | BLOCKED — previous authenticated read returned HTTP 401 |
| Full Course Factory browser E2E | NOT_TESTED |
| Provider retry/accounting full regression | NOT_TESTED this phase |
| License / Setup Wizard regression | NOT_TESTED this phase |
| Real paid dispatch / compliance acceptance | NOT PERFORMED |
| GitHub push | NOT PERFORMED — required acceptance gates remain open |

## Team deployment inventory (read-only)

`D:\Project\sub2api-standalone` is at `8f47de2ca2b7d1ab7e596188869c8521526dd241`.
Its tracked `deploy/*` files are deleted in the working tree, while an untracked
`sub2api/` directory contains the active `docker-compose.local.yml`, `.env`,
and persistent data directories. No files were restored, changed, rebuilt, or
restarted.

The running container is `sub2api`, image `weishaw/sub2api:latest`, image id
`sha256:2fae951d1050f0e0d4d62c1691af9ff919439201f3fec0b5ab7f4aefee83a8fa`.
It publishes `0.0.0.0:8080->8080/tcp`. This evidence does not establish it as
the team-built test image. The deployment configuration and its data require
separate review because they may contain live secrets.

## Focused regression evidence

* Python isolated suite: **122 passed, 1 warning**.
* Frontend TypeScript: PASS.
* Frontend ESLint for changed component: PASS.
* i18n parity: PASS (existing untranslated-entry notices in non-release locales
  remain informational).
* OpenAPI contracts check: PASS.

## Safety and blockers

No Product development database or live Sub2API volume was modified. No raw
credential was printed or committed. No upstream merge, reset, rebase,
force-push, account/balance/OAuth modification, or real inference occurred.
`REAL_UPSTREAM_DISPATCH_ALLOWED` remains false for this acceptance scope.

The required isolated production Next.js + real backend Playwright journey must
still prove browser persistence after reload and backend restart, model approval
and purpose mapping, Course Factory outline/lesson/practice lifecycle, SQLite
reservation and settlement ownership, reporting, authorization refusal, and
the retry/streaming matrix. The current evidence cannot declare Sub2API
integration complete or claim that bounded real-model verification is the only
remaining step.
