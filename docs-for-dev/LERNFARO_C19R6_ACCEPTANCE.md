# C19-R6 — Stable runtime and Sub2API acceptance

## Verdict: `PARTIAL_PRODUCT_DEFECT`

This phase established a restartable, isolated production runtime and completed
the frontend build and native-proxy browser proof. It did **not** establish all
mandatory Sub2API settings-browser and persisted-ledger gates, so it does not
declare `PASS_SYNTHETIC_LOCAL_SUB2API_INTEGRATION` and makes no real-model claim.

## Starting state and preservation

* Branch and starting SHA: `product/phase-0.5-preserve-product-layer` at
  `9c651d3f15b7709e4695654d54b0f163f0523378`.
* The pre-existing C19-R4/R5 tracked changes were captured at
  `D:\AI\release-validation\c19r6\evidence\starting-tracked-changes.patch`,
  with complete status and `web/` untracked inventories beside it.
* No reset, rebase, clean, data restore, live Sub2API configuration change,
  account change, balance change, OAuth action, compliance acceptance, or real
  model request occurred.
* The first hash capture included historical repository-local test homes; it is
  evidence of the pre-existing working directory, not an assertion that those
  test homes are Product data. C19-R6 execution uses only
  `D:\AI\release-validation\c19r6\home`.

## Durable topology and configuration

Reusable launcher: `scripts/c19r6_acceptance.ps1`.

It supplies `preflight`, `build`, `start`, `status`, `test`, `stop`, and
`restart-backend`. It records selected loopback ports, PIDs, command lines and
sanitized logs under `D:\AI\release-validation\c19r6`, and stops only the
recorded launcher processes. It does not kill a process merely because it owns
a desired port.

Effective C19-R6 topology:

```text
Browser -> Next 16 production server (127.0.0.1:53403)
        -> native /api proxy, DEEPTUTOR_API_BASE_URL=http://127.0.0.1:53402
        -> isolated Product backend (127.0.0.1:53402)
        -> deterministic in-process Course Factory provider
```

`web/lib/backend-runtime-config.ts` confirms that the native proxy resolves
`DEEPTUTOR_API_BASE_URL` server-side. `NEXT_PUBLIC_API_BASE` alone is not the
authoritative Next proxy configuration. The launcher uses the former for the
exact Next process and verifies `/health/live`, `/login`, and frontend
`/api/auth/status` through the proxy. The saved runtime configuration is in
`evidence/runtime-status-after-auth.json`.

The live owner endpoint at `127.0.0.1:8080/v1` was not used. Its recorded
Docker binding remains `0.0.0.0:8080`; the owner should separately change the
live compose mapping to `127.0.0.1:8080:8080` after reviewing firewall and
deployment requirements.

## Frontend build and browser evidence

* Node `v24.13.1`, npm `11.8.0`, Python `3.12.0`.
* `npm run typecheck`: pass.
* `npm run i18n:parity`: pass (existing non-release locale notices retained).
* `npm run contracts:check`: pass.
* Changed-component ESLint: pass.
* Production `npm run build`, isolated `web/.next-c19r6`: pass. The complete
  58-route build output and standalone artifact are in the build log.
* `next start` using the isolated build: serving; the Next warning about
  `output: standalone` is recorded, but the requested `next start` route was
  actually exercised and hydrated.
* Browser live authentication suite: **4/4 passed** (login persistence,
  invalid-credential retry, logout, independent sessions). This is real
  production frontend -> native proxy -> isolated backend evidence.
* A live login screenshot was captured through the browser tool without any
  credentials embedded in source or this report.

## Course Factory acceptance

The first production-browser run of
`course-factory-practice-authoring.live.ts` reached and passed:

1. browser source-only PDF upload,
2. course creation, parsing, grounded outline, lesson approval and publication,
3. practice draft generation, edit, approval and persisted no-duplicate check.

It then found a test-contract mismatch: the foreign authenticated author was
securely refused with **403**, while the old test asserted only **404**. The
Product’s documented authorization contract permits `403/404`; the test now
asserts either secure non-success result and does not create sharing.

The clean rerun then exposed a distinct intermittent UI publication problem:
the UI sequence completed but the final read returned `published_revision: 0`.
This is not masked by the prior successful run. Remaining Course Factory steps
(learner practice, reload, unapproved-draft refusal, backend restart and SQLite
ledger inspection) are therefore **not accepted** in C19-R6.

Logs: `logs/course-factory-playwright.log` and
`logs/course-factory-playwright-rerun.log`.

## Sub2API provider acceptance

Focused isolated tests completed fresh:

| Suite | Result |
| --- | ---: |
| Sub2API/provider probe/protocol matrix | 94 passed |
| Course Factory focused regression | 43 passed, 1 warning |

The twelve exactly named owner-reported candidates remain provider-scoped,
deduplicated and explicitly unverified. No synthetic result is described as an
OpenAI qualification. The mandatory administrator **browser** connection
create/test/save/apply/reload/backend-restart/model-approval journey was not
completed in this phase, and no synthetic Sub2API HTTP gateway was added or
started for that journey. It remains open.

## Accounting and authorization

The C19-R4 worker rebind regression is included in the fresh 43-test Course
Factory run. However, persisted SQLite reservation/intent/settlement owner
records for two concurrent authenticated authors were not collected in this
phase. That mandatory acceptance gate remains **NOT_TESTED**; no ledger rows
were fabricated.

## Commit and publishing

No commit and no push were made: mandatory provider browser persistence,
persisted ownership ledger, and full Course Factory acceptance remain open.
The working tree and earlier C19-R4/R5 material remain preserved. No GitHub
workflow, `main`, `smarttutor`, or `upstream` was changed.

## Classification and real-model readiness

The durable runtime/build lifecycle is no longer the blocker. The current
classification is `PARTIAL_PRODUCT_DEFECT` because a repeatable production UI
Course Factory run failed its publication postcondition after a prior pass.
Separately, the mandatory provider settings browser journey and SQLite owner
ledger are unfinished. The integration is **not ready** for separately
authorized real-model verification.
