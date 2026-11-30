# Phase 1J.3-C17-R2 — Data recovery audit

Question this document answers: **what replaced the Product's chat history and
usage ledger, and what can be restored with evidence rather than hope?**

Nothing in the live Product data was modified. Every forensic read used a
read-only SQLite connection, and every rehearsal ran on copies under
`D:\AI\release-validation\c17r2\recovery`. The live hashes were compared before
and after the whole phase (`rehearsal-report.json` → `live_unchanged: true`).

Repository: `D:\Project\DeepTutor-Product`, branch
`product/phase-0.5-preserve-product-layer`, starting SHA
`f1960c7bd971c126ae937ed40bdf96d42e684301`.

---

## §1 What C17-R1 believed, and what is now proven

C17-R1 concluded that the Product's chat history and ledger had been replaced by
*unknown* content at 17:42Z / 17:44Z on 2026-11-30 and left the writer unresolved.
That was correct as far as it went. C17-R2 identified the content:

**The live Product data home is the `product-data-c13.tar.gz` archive state.**
The archive was restored into `D:\AI\tmp\c14-restore` on 2026-11-29 14:44 as a
rehearsal (`docs-for-dev/PHASE_1J3_C14_FINAL_CONSOLIDATION.md` §2), and the same
content is what the Product home holds today:

| Store | C13 archive (via `c14-restore`) | Live Product | Comparison |
| --- | --- | --- | --- |
| `llm_calls` | 50 rows | 50 rows | **all 50 rows value-identical** (`call_id`, `started_at`, `session_id`, `turn_id`, `source`, `usage_json`) |
| `chat_history` sessions | 0 | 0 | identical |
| `course_factory` courses | 121 (`c-…` ids) | 121 | **121/121 ids identical, 0 either side only** |
| `mastery` paths / events | 15 / 78 | 17 / 90 | 15 paths are the same ids; 2 paths + 12 events were added later |

This is not a coincidence of sizes: the course set, the mastery path ids and all
50 ledger rows match row for row. The Product home was **rolled back to the C13
archive content**, and then used again (the two extra mastery paths and the four
test courses C17 created and removed).

The C15 backup and the C16 gateway home still carry the *later* state — the same
110-session `chat_history.db` (`c7a5a07b…`, 5 980 160 bytes) — so the rollback
happened after 2026-11-29 15:25Z and before the 2026-11-30T17:42Z write that
created today's files.

---

## §2 Timeline (UTC)

| Time | Event | Evidence |
| --- | --- | --- |
| 2026-10-23T23:36Z | timestamp of the `data/` tree inside the C13 archive | `c14-restore\data\data` directory timestamps |
| 2026-11-29T14:25Z | C15 application backup: 110 sessions, 174 calls, 3 reservations, 121 courses | `c15\backup\user\*` hashes |
| 2026-11-29T14:44Z | C13 archive restored into `D:\AI\tmp\c14-restore` (rehearsal) | restore directories + C14 doc |
| 2026-11-29 15:25Z → 2026-11-30 17:42Z | the window in which the Product home came to hold C13 content | C15/C16 files still hold the later state |
| 2026-11-30T17:42:06Z | live `chat_history.db` written (empty, fresh schema) | file mtime, 52 pages, 0 rows |
| 2026-11-30T17:44:11Z | live `usage.sqlite3` written (C13 ledger) | file mtime, 50 identical rows |
| 2026-11-30T17:55:35Z | `mastery.sqlite3` written (C13 + 2 paths) | file mtime |
| 2026-11-30T17:56:46Z | C17's disclosed unsafe `pytest tests/multi_user` creates four courses | C17 failure register F3 |
| 2026-11-30T18:00:46Z | those four courses deleted again (125 → 121) | F3, verified by id set |

### Classification

Of the categories in the brief, this is **C — copying an older data directory over
a newer one — executed through F, a supported restore routine**. It is not a test
fixture (E): no test writes 50 foreign ledger rows and deletes 110 sessions; the
content is byte-for-byte the archive. It is not D (path resolution): the paths are
the Product's own. Not B (fresh init): a fresh home does not contain 121 archived
courses.

### What is still unresolved

**Which command executed the restore, and who ran it.** No shell history, log or
C17/C16 evidence file records a restore into `D:\Project\DeepTutor-Product`
itself. The strongest available statement is: the content is the C13 archive, the
write happened in the 17:42–17:44Z window, and the phase that produced that
archive is C13/C14. Attribution beyond "a restore of the C13 archive" is not
supported by evidence and is left unresolved rather than guessed.

One testable hypothesis is worth recording: `c14-restore` was created the day
before, and a repeated rehearsal pointed at the real home instead of a temporary
one would produce exactly this state — including the courses and mastery rows
that later activity added on top. It is a hypothesis, not a finding.

---

## §3 Inventory

Full machine-readable inventory: `c17r2\evidence\snapshots\manifest.json` (32
databases, consistent `sqlite3.backup` copies, per-file SHA-256, WAL sidecars
recorded). The stores that matter to the incident:

| Store | Path | Pre-incident | Now | Foreign keys |
| --- | --- | --- | --- | --- |
| Chat history | `data/user/chat_history.db` | 110 sessions / 215 messages / 110 turns / 110 submissions / 1 576 events | 0 / 0 / 0 / 0 / 0 | messages, turns, submissions, events → sessions/turns |
| Usage ledger | `data/user/usage.sqlite3` | 174 calls / 3 reservations | 50 calls / 25 reservations | none declared |
| Course factory | `data/user/workspace/learning/course_factory/course_factory.sqlite3` | 121 courses (legit) + 4 test | 121 (exact archive set) | none declared |
| Mastery | `data/user/workspace/learning/mastery/mastery.sqlite3` | 5 paths / 14 events (C15) | 17 / 90 (15 archive paths + 2) | paths keyed by `owner_session_id` |
| Identities | `data/users/<owner>/…` (69 dirs) | **no pre-C17 inventory exists** | 69 dirs | n/a (filesystem) |
| Installation | `data/system/license/installation.json` | id `inst_b9a446892a52473791b01af0ecb4a841` | same | referenced by live reservations |

Two ownership facts decide the ledger question:

1. The live ledger's 25 reservations declare
   `installation_scope = inst_b9a446892a52473791b01af0ecb4a841`, which **is** this
   installation's id, and 19 of them carry `mock-verified-model` (C17-era test
   dispatch).
2. The pre-incident ledger's 3 reservations declare `installation_scope =
   unregistered`, and its 174 calls are all `lernfaro-r8-*` gateway models, 91 of
   them with `source = chat`.

Neither ledger is commercial spend. The pre-incident rows are the R8 gateway
acceptance runs; the current rows are a C13-era experiment (`gpt-test`,
`google/gemma-4-26b-a4b-it:free`) plus C17 reservations. No real payer data is in
either.

---

## §4 Chat history recovery rehearsal

Script: `c17r2\recovery\rehearse.py`; report: `recovery\rehearsal-report.json`.

Procedure, executed entirely on a copy of the live store:

1. Destination = consistent copy of the live `chat_history.db` (so the rehearsal
   cannot touch the Product).
2. One schema revision gap found: the source has `reading_quiz_help_events`, the
   live store does not. The table and its index are recreated from the source's
   own DDL before the insert (the same objects the application creates on
   startup).
3. Column lists compared per table — all 15 identical, so an insert with explicit
   columns is safe.
4. Collision check on both `rowid` and the first column (the key): **0 overlaps**.
5. Insert inside `BEGIN IMMEDIATE`, dependency order: sessions → messages → turns
   → turn_submissions → turn_events → the remaining tables.
6. Verification.

| Requirement | Result |
| --- | --- |
| Source backup verified | SHA-256 `c7a5a07b…75e187`, byte-identical to the C15 backup used as baseline |
| Destination snapshot preserved | `recovery\chat\chat_history.before-insert.db` (+ hash in the report) |
| No source modification | source opened `mode=ro`; hash unchanged |
| Rows inserted | 110 sessions, 215 messages, 110 turns, 110 submissions, 1 576 events |
| Duplicate records | none — key overlap 0 before insert |
| Foreign keys | `pragma foreign_key_check` → **0 rows** |
| Relationships | per-session message map identical to the source (110/110 sessions) |
| Ownership | legacy `sessions` table has no owner column; the store is the home's default owner, so ownership is preserved by construction, not reassigned |
| Application reopen | `SQLiteSessionStore` listed **110** sessions and read messages for the first three (2 each, first role `user`) |
| Current data lost | none — the destination's own tables were empty; nothing was deleted |
| Deterministic rollback | the pre-insert copy, plus a documented SHA-256 |
| Integrity | `pragma integrity_check` → `ok` |

`live_unchanged: true` — the live chat, usage and mastery hashes are identical
before and after the rehearsal.

---

## §5 Usage ledger alternatives

| | Option A — restore beside, keep live | Option B — restore as active, quarantine live | Option C — logical merge |
| --- | --- | --- | --- |
| Data preserved | live ledger untouched; archive ledger restored as `pre-c17-usage.recovered.sqlite3` (174 calls, 3 reservations, hash recorded) | archive ledger becomes the active file; live ledger kept as `usage.live-quarantined.sqlite3` | both |
| Data excluded | neither | neither | — |
| Ledger identity | two ledgers, two identities, no ambiguity | one active identity (archive, `unregistered`), one quarantined | mixed `unregistered` + `inst_b9a4…` |
| Ownership compatibility | n/a (separate files) | the archive rows are `unregistered`, so owner reporting treats them as installation-level | **not provable** |
| Reporting effect | the app keeps reporting today's 50 calls; the archive ledger is an evidence artifact | the app reports 174 synthetic gateway calls again; today's 50 become invisible | one report mixing two installations and two model families |
| Reversibility | copy a file | copy a file | row-level surgery |
| Risk | none to live data | low, but it re-presents old test spend as current | **rejected** |

**Option C rejected, with evidence.** The two ledgers disagree on installation
identity (`unregistered` vs `inst_b9a44689…`), on model family (`lernfaro-r8-*` vs
`gpt-test` / `google/gemma-4-26b-a4b-it:free`) and on reporting period
(2026-11-23 vs 2026-10-25…29). Concatenating them would produce a spend report
that no ledger actually witnessed. The overlap is zero precisely because they are
different installations, not two halves of one history.

**Recommendation: Option A.** The live ledger is the one the running installation
wrote; it is already what the admin dashboard shows. Restore the pre-incident
ledger beside it as evidence. If the owner wants the November numbers visible in
the app, Option B is available and reversible — but it must be a deliberate
choice, because it makes the app report month-old synthetic gateway runs.

---

## §6 Mastery and adaptive state

| | Current | Pre-incident (C15) |
| --- | --- | --- |
| Paths / events | 17 / 90 | 5 / 14 |
| Overlap with the other | 0 path ids | 0 path ids |
| Provenance | 15 paths are the C13 archive's own, 2 were created by C17-R1's learner journey | sessions that no longer exist |

The pre-incident paths are keyed by `owner_session_id`, and **none of those
sessions exists in the live store or in any store this installation now has**
except the chat backup. Copying the paths without their sessions would create
mastery rows with no causal event history — the exact thing the product's own
policy forbids. A merge is therefore not valid, and no mastery score was rewritten.

**Recommendation: keep current state; archive the pre-incident mastery database as
evidence** (`recovery\mastery\pre-c17-mastery.recovered.sqlite3`). If the chat
recovery is ever approved, restoring those sessions makes the archive mastery
coherent again — then and only then would restoring it be meaningful, and it would
still be a separate decision.

---

## §7 What can be recovered with high confidence

| Data | Confidence | Why |
| --- | --- | --- |
| 110 sessions / 215 messages / 1 576 events | **high** — rehearsed, verified, app-readable | byte-identical backup, insert in a copy, 0 FK violations, store lists them |
| 174-call / 3-reservation ledger | **high** as a file; **not** as "the installation's spend" | same hash as the C15 backup; provenance is a different installation scope |
| 5-path / 14-event mastery | **medium** | rows restore, but they point at the recovered sessions; meaningful only together |
| Identities | **not comparable** | no pre-C17 inventory of `data/users` exists; nothing suggests a change, and no account was created or removed by this phase |
| C13-era courses | already present | live set = archive set, 121/121 |

---

## §8 Exact live operations, if the owner approves

Chat history (Option A or B — the same insert, different target):

1. Stop every process using `D:\Project\DeepTutor-Product` as its home.
2. Snapshot (do not move) `data/user/chat_history.db`, `usage.sqlite3`,
   `mastery.sqlite3`; record hashes.
3. Apply `recovery\rehearse.py`'s insert step to the live copy, with the
   pre-insert verification re-run immediately before it (tables empty, key overlap
   0). It aborts on any difference.
4. Verify: 110 / 215 / 110 / 110 / 1576, `foreign_key_check` empty,
   `integrity_check` ok, and the app lists the sessions.
5. If any check fails, restore the snapshot from step 2 (byte copy).

Ledger (Option A): copy the recovered ledger to
`data/user/evidence/usage.pre-c17.sqlite3` (outside the live ledger path) — no
write to the active ledger, no reporting change.

Not executed in C17-R2. Nothing in the repositories, services or dashboards was
pointed at a recovered file.

---

## §9 Residual limitations

1. The restore executor is unidentified; only the content and the window are
   proven.
2. There is no pre-C17 inventory of the identity store, so identity integrity is
   argued from absence of writes, not from a comparison.
3. Knowledge-base files were not content-compared (not SQLite); the C13 archive
   contains `knowledge_bases/` and the live tree has one, so a restore would also
   have replaced it — not audited here because no user artefact is referenced by
   the recovered sessions.
4. A rehearsal proves the procedure, not the policy: the decision to present old
   synthetic spend as current remains the owner's.
