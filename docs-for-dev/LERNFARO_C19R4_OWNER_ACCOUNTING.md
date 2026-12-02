# C19-R4 — Course Factory authenticated owner accounting

## Status: PARTIAL

## Root cause

Course Factory HTTP handlers invoked synchronous services through
`asyncio.to_thread`. The generation path then resolved owner-scoped files and
reservations after crossing that boundary. C19-R3 correctly identified this as
the path capable of losing the authenticated principal and falling back to
`local-admin` in non-strict execution.

## Correction

`deeptutor/api/routers/course_factory.py` now captures the already-authenticated
`CurrentUser` installed by `require_learning_surface`, re-enters it with
`user_context()` inside the worker, and uses the same binding for the async
practice path. The API accepts no owner/account field, so the caller cannot
impersonate another author.

This preserves the distinction between request initiator/accounting owner, the
account-scoped Course Factory store, an explicit background/system actor, and
unowned maintenance work (`unowned` deployment-ledger label). Historical ledger
rows were not rewritten.

## Evidence and remaining acceptance

`test_http_worker_rebinds_the_authenticated_owner_before_work_runs` runs the
actual Course Factory `_run` worker boundary with an authenticated synthetic
author and confirms `current_owner_id() == "author-c19r4"`, not `local-admin`.
Focused isolated validation: **122 passed**.

The full A1–A12 matrix has **not** been executed against persisted SQLite
reservation and settlement rows through the browser/API Course Factory flow.
Concurrent authors, retry, and restart/recovery still require the isolated full
E2E run.
