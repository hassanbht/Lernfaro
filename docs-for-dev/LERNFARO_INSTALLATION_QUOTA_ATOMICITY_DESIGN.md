# Installation-wide quota atomicity — design and prototype

C9 reported `atomic_across_owners: false` for every installation-scoped verdict,
and that was correct: the Product keeps **one SQLite file per owner**, so reading
six of them and summing produces a report, not a decision two workers must agree
on. This document records the design C10 built to close that gap, the exact
guarantee it does and does not provide, and what integrating it would take.

The prototype lives in `deeptutor/services/llm/admission_authority.py` and is
**not wired into any dispatch path**.

---

## 1. The problem, stated precisely

Two workers, one limit of 1000, 900 already spent:

```
worker A: read total = 900  →  900 + 100 ≤ 1000  →  write 100 into A's file
worker B: read total = 900  →  900 + 100 ≤ 1000  →  write 100 into B's file
```

Both decisions are consistent with what each worker read, and the installation
ends at 1100. No lock in either file can prevent this, because the invariant
spans two files. The fix is not a distributed transaction; it is to stop using
consumption records as an admission counter.

## 2. The separation

| Concern | Home | Authority |
| --- | --- | --- |
| May this dispatch start? | `organization_admission.sqlite3` | **this prototype**, when enabled |
| What was actually consumed? | the owner's `usage.sqlite3` | unchanged, canonical |
| What was spent in money? | provider documents (absent) | nothing claims it |

Two questions, two stores, one direction of flow: **admission precedes the write
it authorises.** That ordering is what makes a missing consumption row
recoverable and a consumption row without a claim impossible.

## 3. Schema

```sql
CREATE TABLE admission_capacity (
  dimension TEXT NOT NULL,
  window_kind TEXT NOT NULL,
  window_start REAL NOT NULL,
  committed REAL NOT NULL,          -- claimed and not released
  limit_amount REAL,                -- for operator repair, not for decisions
  updated_at REAL NOT NULL,
  PRIMARY KEY (dimension, window_kind, window_start)
);

CREATE TABLE admission_claims (
  claim_id TEXT PRIMARY KEY,
  claim_key TEXT NOT NULL UNIQUE,   -- idempotency, mirrors idempotency_key
  dimension TEXT NOT NULL,
  window_kind TEXT NOT NULL,
  window_start REAL NOT NULL,
  amount REAL NOT NULL,             -- what was claimed
  settled_amount REAL,              -- what was measured, when it was
  state TEXT NOT NULL,              -- reserved | settled | held | released
  created_at REAL NOT NULL,
  settled_at REAL,
  external_id TEXT NOT NULL,
  detail_json TEXT NOT NULL
);
```

One row per `(dimension, window)` holds the counter; one row per dispatch holds
the claim. `PRIMARY KEY` and `UNIQUE` are the concurrency control that survives
a crash: a redelivered job cannot create a second claim for the same key.

## 4. Transaction semantics

Every mutation is one `BEGIN IMMEDIATE` transaction on one connection:

```
BEGIN IMMEDIATE
  claim exists?           → return it, no counter change      (idempotent retry)
  committed + amount > limit? → return a refusal, write nothing
  else                    → upsert counter, insert claim        (atomic win)
COMMIT
```

`BEGIN IMMEDIATE` takes the write lock at the *start*, so two processes
serialize on the lock rather than interleaving a read with someone else's write.
`busy_timeout` turns contention into waiting instead of `SQLITE_BUSY`. WAL keeps
readers (reports, dashboards) from blocking the decision.

Why this is enough, and what it is not: SQLite's exclusive write lock is a
property of **one file**. It makes the decision atomic for every process that
opens that file. It says nothing about any other file, which is why consumption
stays where it is.

## 5. Claims, release and the crash path

A claim has four states, and the transitions are the whole safety argument:

```
reserved ──settle──▶ settled     (measured consumption; counter adjusted by the difference)
    │
    ├──release─────▶ released    (proof that nothing was sent; capacity returned)
    └──recover─────▶ held        (stale; capacity KEPT)
```

`recover` deliberately does **not** release. A stale claim may belong to a
request that already reached a provider; freeing it would hand the same capacity
to a second request while the first is still spending — the exact over-admission
a quota exists to prevent. This mirrors `reservations.recover_stale`, which
marks an unsent reservation `ambiguous` and keeps its charge.

`settle(amount=...)` adjusts the counter by `measured − claimed`, so a cap that
reserved 200 and spent 40 returns 160 to the window instead of leaking capacity
for the rest of the day.

## 6. Synchronization and reconciliation

The seam is unavoidable, so it is instrumented rather than hidden:

```python
reconcile(authority, dimension=..., ledger_total=..., window="daily")
# → {"committed": 100, "ledger_total": 40, "difference": 60,
#    "consistent": False,
#    "note": "claims and consumption live in different files; a difference is
#             partial synchronization, not a transactional failure"}
```

- **Positive difference** — capacity claimed and never settled: a crash, or a
  dispatch that failed after admission. `recover` moves it to `held`; only
  evidence-backed `release` returns it.
- **Negative difference** — the ledger holds more than anyone claimed:
  consumption recorded before the authority existed, or by a path that bypasses
  it. An integration must treat this as a deployment error, not a rounding
  difference.

R10 asserts both directions, and R9 asserts that a crash leaves the counter
occupied.

## 7. Windows

`window_bounds()` from `usage_policy` is reused, so hourly and daily windows are
the same fixed UTC half-open intervals the shadow evaluator and the reporting
layer already use. There is no second definition of "today" in the system.
Claims are assigned to the window of the instant they were made, which is the
only instant every dispatch has.

## 8. Path safety

The file must be `organization_admission.sqlite3` under the installation's
settings directory, derived from installation state only. The constructor rejects
any path with a `users` segment and any non-`.sqlite3` suffix, so the prototype
cannot be pointed at an owner's ledger — which would create a second, contradicting
record of the same consumption.

## 9. What integration would require (not done in C10)

1. **Acquire inside `reserve()`** — before the owner's insert, after the owner's
   policy resolves a limit. A refusal at that point returns
   `Admission(admitted=False)`; everything downstream is unchanged.
2. **Carry the claim key** — the reservation's `idempotency_key` is already the
   natural key; the claim row would store it.
3. **Settle on the settlement path** — `reservations.settle()` already handles a
   duplicate settlement; the authority call would sit beside it, best-effort with
   `reconcile` as the backstop.
4. **Schedule reconciliation** — a periodic task comparing claim totals with the
   owner ledgers, reporting differences rather than silently correcting them.
5. **Decide the failure mode** — if the authority is unreachable, does a dispatch
   proceed (available, over-admitting) or wait (correct, unavailable)? C8's
   accounting contract chose "refuse rather than dispatch unrecorded" for
   reservations; an installation cap should make the same choice explicitly, and
   that decision belongs to a phase with an operator-facing setting, not to a
   prototype.
6. **A settings surface that still cannot enable it** — `mode` would gain a value
   only when 1–5 are proven, not before.

Until then the prototype is evidence: it shows the atomicity is achievable with
the Product's own storage technology, in one file, without a new service.

## 10. Alternatives considered and rejected

| Alternative | Why not |
| --- | --- |
| Write to every owner ledger in one transaction | separate files; SQLite cannot do this, and pretending otherwise is the bug this design exists to avoid |
| A second billing ledger | two records of the same spend is worse than a missing one; the owner ledger stays canonical |
| Central Postgres/Redis counter | a new service in a self-hosted deployment that currently needs none, and a distributed transaction with the owner ledgers either way |
| Advisory file lock across ledgers | a lock protects the critical section, not the invariant: readers can still see pre-write totals, and a crashed holder stalls every account |
| Enforce only per-user limits | honest, and it is the current state — but it leaves the installation-wide report unable to become a rule |

## 11. Guarantee, in one sentence

**Admission is atomic inside one file across threads and processes; consumption
recording is not atomic across files; the difference between them is measured,
reported, and never hidden.**
