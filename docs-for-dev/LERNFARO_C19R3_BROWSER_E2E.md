# C19-R3 — Browser and Course Factory E2E

## Status: NOT_TESTED

C19-R2 left `B8–B11` blocked on new-provider persistence. This phase verified
the backend promotion path (see `LERNFARO_C19R3_PROVIDER_PERSISTENCE.md`) but
did **not** re-run the real Next.js admin browser journey: no production build
was started, no Playwright run was performed, no screenshots were captured and
no desktop/mobile widths were exercised.

Accordingly:

| Gate | Status |
| --- | --- |
| Administrator login / provider page | NOT_TESTED this phase (C19-R2: PASS) |
| Add provider, test, save, apply, reload | NOT_TESTED in browser (backend path PASS) |
| Model discovery / approval in the form | NOT_TESTED (discovery 401/403 at the account) |
| Provider edit / disable / restart persistence | NOT_TESTED in browser |
| Learner cannot reach admin settings | C19-R2 API check PASS; not re-run |
| No secrets in browser responses | C19-R2 `api_key:"***"` PASS; not re-run |

Course Factory was not re-driven in this phase; the C19-R2 API run (20 steps,
account-scoped learner access BLOCKED, attribution `local-admin`) is unchanged.

## Honest summary

The provider can be *shown* to persist through the backend endpoints with a new
connection, so the R2 failure is in the settings UI state plumbing rather
than the catalog store. Until a browser run confirms the fix, the phase is
**PARTIAL**, not complete.

## Next browser run

1. Production Next.js build against an isolated backend home.
2. Admin login, `/settings/connections`, Add provider, Sub2API (Standalone).
3. Test provider, Save draft, Apply changes, reload.
4. Capture the draft PUT body and the apply response for the new connection.
5. Restart the backend, confirm the provider and endpoint remain.
6. Edit, disable, and confirm the learner stays out of provider settings.
