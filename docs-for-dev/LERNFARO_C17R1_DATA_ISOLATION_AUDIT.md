# Phase 1J.3-C17-R1 — Data isolation audit

Scope: what the unsafe C17 test run (and the runs around it) actually changed in
the Product's development data home, what can be proven, what cannot, and what a
safe correction would be. No record was restored, deleted or rewritten by this
audit. Everything below comes from read-only SQLite connections
(`mode=ro`), file hashes and file timestamps.

Repository: `D:\Project\DeepTutor-Product` (branch
`product/phase-0.5-preserve-product-layer`, starting SHA
`0f2887741b2953a2010475bed0acae5db7e650cd`).

Evidence root: `D:\AI\release-validation\c17r1\evidence`.

---

## §1 Evidence and method

| Item | Path | SHA-256 | Note |
| --- | --- | --- | --- |
| Verified pre-incident `chat_history.db` | `c15\backup\user\chat_history.db` (2026-11-29T14:25:08Z) | `c7a5a07b…75e187` | application backup taken before C17 began |
| Same file, C17-R1 snapshot | `c17r1\evidence\snapshots\pre-c17\chat_history.db` | `c7a5a07b…75e187` | byte-identical to the C15 backup |
| Verified pre-incident `usage.sqlite3` | `c15\backup\user\usage.sqlite3` | `80c2eefb…21d78c8` | byte-identical to the C17-R1 snapshot copy |
| Current `chat_history.db` | `data\user\chat_history.db` (mtime 2026-11-30T17:42:06Z) | `4022e7dc…4e416d` | 212,992 bytes, 52 pages, 0 rows |
| Current `usage.sqlite3` | `data\user\usage.sqlite3` (mtime 2026-11-30T17:44:11Z) | `ffdf9d40…26db36e` | identical to `c17\evidence\product-db-backup\usage.sqlite3.bak` |
| Current `course_factory.sqlite3` | `data\user\workspace\learning\course_factory\` (mtime 2026-11-30T18:00:46Z) | `2c42dab4…060a03d` | 121 courses |
| Current `mastery.sqlite3` | `data\user\workspace\learning\mastery\` (mtime 2026-11-30T17:55:35Z) | `21edbf0a…10f6fc9` | 17 paths / 90 events |

Method:

1. The C15 application backup was chosen as the baseline because it is the last
   verified snapshot taken *before* any C17 activity. It is byte-identical to the
   C17-R1 snapshot copy of the same two files, so there is no ambiguity about
   which "pre-C17" state is being compared.
2. Every comparison opened the live files with `mode=ro`, so the audit cannot
   write. `PRAGMA integrity_check` returned `ok` for all five databases.
3. Files were compared by hash and size; rows by primary-key sets, not by counts
   alone, so a "same count" cannot hide a replacement.
4. No database was restored, repaired or vacuumed, and no row was deleted.

Raw counts: `c17r1\evidence\data-audit-counts.json` (produced by
`c17r1\audit-diff.py`).

---

## §2 What C17 disclosed, and what the audit found

C17's failure register (F3) recorded: four test-created courses in the Product's
`course_factory.sqlite3`, removed again (125 → 121), and that
"`chat_history.db` / `usage.sqlite3` were touched" — with the claim that *"no
user, ledger, session or knowledge-base record was created or lost."*

That last sentence is **not supported**. Session and ledger records were
replaced, not merely touched:

| Store | Pre-C17 (C15 backup) | Current | Verdict |
| --- | --- | --- | --- |
| `chat_history.db` sessions | 110 | **0** | all 110 rows gone; 0 of 110 ids present |
| `chat_history.db` messages | 215 | **0** | all gone |
| `chat_history.db` turns / submissions | 110 / 110 | **0 / 0** | all gone |
| `chat_history.db` turn_events | 1,576 | **0** | all gone |
| `usage.sqlite3` `llm_calls` | 174 (2026-11-23T17:54–21:19Z) | 50 (2026-10-25T14:01–2026-10-29T14:38Z) | **zero id overlap**: a different, older ledger now occupies the file |
| `usage.sqlite3` `ai_reservations` | 3 | 25 | replaced, not extended |
| `course_factory.sqlite3` courses | 125 at C17 start | 121 | reconciled: exactly the four F3 ids removed |
| `mastery.sqlite3` paths / events | 5 / 14 (C15) | 17 / 90 | 0 of the 5 old path ids survive; current paths belong to new sessions |

The current `chat_history.db` is not a truncated database: 52 pages, `freelist_count
= 0`, all 15 tables present, every table empty. That is the shape of a **freshly
initialised file**, i.e. the file was replaced, not `DELETE`d from.

The current ledger is dated **2026-10-25 to 2026-10-29**, roughly four weeks
*before* the 174 rows it replaced (2026-11-23). Whatever wrote it did not derive
from the installation's November history, which is why "disjoint" — not
"partially preserved" — is the correct description.

---

## §3 Timeline (UTC, from file mtimes and C17 evidence)

| Time | Event | Evidence |
| --- | --- | --- |
| 2026-11-29T14:25Z | Last verified backup of the Product home | `c15\backup\manifest.json` |
| 2026-11-30T17:42:06Z | `data\user\chat_history.db` replaced by an empty fresh file | file mtime, 52 pages / 0 rows |
| 2026-11-30T17:44:11Z | `data\user\usage.sqlite3` replaced by the Oct-dated ledger | file mtime, 0 id overlap |
| 2026-11-30T17:44Z | C17 learning suite finishes (`1441 passed in 178.08s`) — the run that spans the two writes above | `c17\evidence\pytest-learning.log` |
| 2026-11-30T17:55:35Z | `mastery.sqlite3` written | file mtime |
| 2026-11-30T17:56:46Z | Disclosed unsafe `pytest tests/multi_user` run creates four courses | C17 F3 |
| 2026-11-30T18:00:35Z | C17 copies `usage.sqlite3` to evidence (already the Oct ledger) | `product-db-backup\usage.sqlite3.bak` hash = current |
| 2026-11-30T18:00:46Z | Four test courses deleted (125 → 121) | F3; current id set = 125 − 4 |

### Attribution — what is proven and what is not

**Proven.** The two destructive writes happened at 17:42Z and 17:44Z, inside the
window of the C17 learning-suite run that finished at 17:44Z, and *before* the
disclosed 17:56Z multi-user run. The C17 application backup taken at 18:00Z
already contained the replaced files, so they were not written afterwards.

**Not proven.** Which specific process or fixture wrote them. The suite ran
without an explicit `DEEPTUTOR_HOME` (the same defect class as F3), so it resolved
the repository default home; no per-test home was recorded, and no test module in
`deeptutor/learning/tests` or `tests/` contains code that deletes a resolved home
database (checked by search). The writer is therefore **unresolved** and is
reported as such rather than guessed.

This is exactly why C17-R1 added the fail-closed guard (§5): the failure mode is
"a suite silently resolves the Product's home", and remembering to export a
variable is not a control.

---

## §4 Per-store reconciliation

### 4.1 Course factory — reconciled

C17's correction is verified, not taken on trust: the C17 pre-correction backup
holds 125 courses; the live database holds 121; the difference is exactly
`c-cdde68f1a8ce`, `c-9f7bbf0b28da`, `c-1517a7d4c594`, `c-a463761b5a70`; every one
of the 121 remaining ids pre-existed, and none of the four is referenced by any
live row. `PRAGMA integrity_check` = `ok`.

### 4.2 Chat history — loss, unresolved origin

110 sessions, 215 messages, 110 turns, 110 submissions and 1,576 turn events are
absent. The data is **not destroyed beyond recovery**: the C15 backup and the
C17-R1 snapshot both hold the complete file. Nothing in the current database
collides with those rows, so an insert-only restore is technically safe (§6).

### 4.3 Usage ledger — replaced by a foreign, older ledger

The 174 pre-C17 `llm_calls` and their 3 reservations are absent. What is present
are 50 calls dated 2026-10-25…29 with no id overlap, plus 25 reservations. Keeping
both sets would double-count an undefined period, so this store needs a decision,
not just a copy (§6.2).

### 4.4 Mastery — old state absent, new state coherent

The five C15 paths and 14 events are not present (0 id overlap). The current 17
paths / 90 events reference sessions created after the replacement, so the live
store is internally coherent; the old mastery state is only recoverable together
with the old chat sessions it points at.

### 4.5 Identity store — not comparable

`data\users\` holds 69 account directories today. The C15 backup contains `user/`
but no `users/` tree, so no before/after comparison is possible from the
available evidence. C17-R1 did not write to the identity store and made no
account changes; this is stated as a gap, not as a clean result.

---

## §5 Isolation control added by C17-R1 (and what it proves)

Implemented in the repository:

- `tests/_home_guard.py` — resolves `DEEPTUTOR_HOME` to a canonical path
  (`realpath`, so junctions/symlinks cannot escape), requires it to exist inside
  the approved test root, refuses the Product's `data/` directory and any path
  outside the root, and refuses an unset/empty value. Exit code `4`.
- `scripts/run_isolated_tests.py` — every pytest invocation gets its own home
  under the approved root, validated before pytest starts.
- `pytest_configure` hooks in `tests/conftest.py` and
  `deeptutor/learning/tests/conftest.py` — the same policy inside pytest itself,
  so a bare `pytest` cannot fall back to the default home either.
- CI: `DEEPTUTOR_TEST_ROOT`/`DEEPTUTOR_HOME` set in
  `.github/workflows/{tests,memory-evaluation,smarttutor-learning-journey}.yml`;
  `/.pytest-homes/` ignored by git.

Proof (`c17r1\evidence`): `tests/test_home_isolation_guard.py` **10 passed**
(unset home, empty home, `DEEPTUTOR_HOME=…\data`, outside-root path, junction
escape). Live refusal: each unsafe invocation exited `4` with
`refusing to run tests:` before pytest imported a Product module, therefore
before any database could be opened.

Proof that the Product home stayed untouched during the whole isolated rerun:
`sha256sum -c c17r1/evidence/snapshots/current-hashes.txt` from the repository
root returns `OK` for all four files, checked again after the C17-R1 test suites
and the live browser runs.

---

## §6 Proposed surgical correction (NOT applied — needs your authorization)

No record was restored in C17-R1. The brief forbids replacing a database over
current Product data without explicit authorization, and the usage ledger needs a
semantic decision that a copy cannot make.

### 6.1 Chat history, mastery — insert-only restore

Preconditions: (a) no process using `D:\Project\DeepTutor-Product` as its home is
running (verified — the C17-R1 backends use isolated homes); (b) a fresh snapshot
of the current files is taken first; (c) the target tables are still empty, which
is what makes this insert-only rather than a merge.

```sql
-- run against a copy first, verify counts, then against the live file
ATTACH 'D:/AI/release-validation/c17r1/evidence/snapshots/pre-c17/chat_history.db' AS pre;
BEGIN IMMEDIATE;
INSERT INTO sessions            SELECT * FROM pre.sessions;
INSERT INTO messages            SELECT * FROM pre.messages;
INSERT INTO turns               SELECT * FROM pre.turns;
INSERT INTO turn_submissions    SELECT * FROM pre.turn_submissions;
INSERT INTO turn_events         SELECT * FROM pre.turn_events;
-- notebook / practice / quiz tables: insert only where the live table is empty
COMMIT;
```

Verification after the insert: `sessions = 110`, `messages = 215`,
`turn_events = 1576`, all 110 pre-C17 session ids present, `integrity_check = ok`,
and the four unrelated live tables unchanged. Overwrite risk is nil because every
target table currently has zero rows; the check must be re-run immediately before
execution, not assumed.

The five pre-C17 mastery paths are only coherent after their sessions exist, so
mastery should be restored in the same operation or not at all.

### 6.2 Usage ledger — a decision, then a script

Two options, both requiring your choice:

1. **Restore the November ledger and quarantine the October rows** — insert the
   174 pre-C17 `llm_calls` and 3 reservations, and move the 50 Oct-dated rows
   into a `llm_calls_quarantine` table (not deleted) so no reporting period
   silently mixes two installations. Recommended: the Oct rows do not belong to
   this installation's history, and deleting them destroys the only trace of
   whatever wrote the file.
2. **Keep the current ledger and archive the November rows** as a separate
   evidence database — accurate for "what the app has been doing since the
   replacement", but the installation's real November spend stays outside the
   ledger the app reports.

Either way the restoration must not simply concatenate both sets.

### 6.3 What will not be done

- No whole-database overwrite of a live file.
- No deletion of the Oct-dated rows, the four-course correction or anything else
  chosen by timestamp.
- No claim of "data restored" until the counts, ids and integrity above are
  re-measured after the correction and recorded.

---

## §7 Limitations of this audit

1. The writer of the 17:42Z / 17:44Z replacement is not identified per process;
   only its time window and the suite that spans it are proven.
2. No pre-C17 inventory of `data\users\` exists, so identity-store integrity is
   asserted from absence of writes, not from a comparison.
3. Knowledge bases under `data\knowledge_bases` and `data\user\knowledge_bases`
   were not content-compared (they are not SQLite); C17 recorded no upload other
   than the synthetic `photosynthesis.pdf` in the C17 home, and C17-R1 used
   isolated homes only.
4. The Oct-dated ledger rows cannot be attributed to a phase. They are older than
   the rows they replaced and are treated as unknown-origin data.
