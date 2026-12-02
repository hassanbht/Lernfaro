# C19-R3 — Authenticated usage attribution

## Status: BLOCKED (defect located, not fixed)

C19-R2 recorded 14 settled provider calls whose ledger rows said
`user_id=local-admin` instead of the authenticated author.

The fallback is in `deeptutor/multi_user/context.py`:

```python
def get_current_user() -> CurrentUser:
    user = _current_user.get()
    if user is not None:
        return user
    if identity_required():
        raise MissingIdentityError(...)
    return local_admin_user()

def identity_required() -> bool:
    if production_mode():
        return True
    return bool(auth_service.AUTH_ENABLED)
```

`user_from_token_payload()` (same module) only produces `local-admin` when no
token payload was required **and** `identity_required()` is false — the
single-user local mode. An authenticated request never resolves to
`local-admin` there.

So the R2 ledger rows mean the generation/accounting path ran **without** an
identity bound, or called a helper that hard-codes `LOCAL_ADMIN_ID`
(`deeptutor/multi_user/models.py:103`) instead of `get_current_user()`. The
ledger writer is not reached with the request's principal; the worker captured
its own detached context. With `AUTH_ENABLED` true this is a defect, not the
documented single-user behaviour.

## Required property (not yet implemented)

Every user-initiated AI request carries the initiating principal into the job
and the ledger: the executing system actor may stay recorded as the system,
while the owner for usage and access control is the authenticated owner.
Never take a client-submitted user id, and never impersonate a user.

## Not changed

No attribution code was modified in this phase. The fix needs the Course
Factory generation path to bind the initiating `CurrentUser` (not
`detached_identity()`) before reserving and settling, plus tests for
admin/author/learner, background generation, concurrency, cancellation,
restart and cross-user reporting.
