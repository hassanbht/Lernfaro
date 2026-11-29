# Lernfaro product consolidation readiness

A source-and-test audit of whether `product/lernfaro-consolidated-j3c` can become the
single authoritative repository, and a reversible plan for advancing the original
Product checkout. **The transfer is not executed in C11.**

---

## 1. Identity

| Item | Value |
| --- | --- |
| Original Product repository | `D:\Project\DeepTutor-Product` |
| Product HEAD (unchanged) | `0f4e2629ef6a5600548ffdd2001b68661b965ee2` |
| Product branch | `product/phase-0.5-preserve-product-layer` |
| Product untracked entries | **152**, unchanged |
| Integration worktree | `D:\AI\integration\lernfaro` |
| Integration branch | `product/lernfaro-consolidated-j3c` |
| C11 commits | feature `9172dc613`, annotation fix `a76652eab`, docs `04cce1da8`, then the commits that correct these documents; the final HEAD is whatever this file's last commit sits on and is reported with the phase |
| Git common directory | `D:/Project/DeepTutor-Product/.git` — the worktree shares the Product's object store |
| History depth | 3 597 commits reachable from the integration branch |
| Ancestry | C10 `10df4802e…` is an ancestor of C11 HEAD; C9 `7f29c3548`, C10 `5a014451a` |

The worktree is not a copy: it is a second checkout of the same repository, so
"advancing the Product checkout" means moving the Product branch pointer to the
integration branch's tip and updating its working tree — not importing files.

## 2. Phase reachability

Phase commits are identified by their subjects (they do not carry literal "C-n" labels,
except where the message names the phase):

| Phase | Commit | Reachable |
| --- | --- | --- |
| C5 dispatch-state safety | in history | yes (subject grep: 1 commit naming C5) |
| C6 reconciliation | in history | yes |
| C7 accounting surfaces | in history | yes |
| C8 dashboard / feature reconciliation | in history | yes |
| C9 shadow evaluation | `7f29c3548`, `822abefbb` | yes |
| C10 admission prototype + docs | `5a014451a`, `10df4802e` | yes |
| C11 integration + bounds | `9172dc613` + docs commit | yes (branch tip) |

Verification command (run before any transfer):

```bash
git merge-base --is-ancestor <phase-sha> product/lernfaro-consolidated-j3c
```

## 3. Product behaviour preservation

Each row is a presence check, not a claim that the feature is defect-free. C11 changed
no frontend file and no Product route, so these are unchanged from C10.

| Behaviour | Evidence |
| --- | --- |
| Course Factory | `web/app/(workspace)/course-factory`, `deeptutor/api/routers/course_factory.py` |
| Practice Authoring | `deeptutor/services/practice/` |
| Adaptive Learning | `web/app/(utility)/adaptive`, `deeptutor/api/routers/adaptive.py` |
| Guided Practice / Visual Tutor | `web/app/(utility)/tutor`, `web/app/(workspace)/learning` |
| Product-native auth | `web/app/(auth)/login`, `web/app/(auth)/register`, `deeptutor/services/auth.py` |
| Gateway configuration | `deeptutor/services/ai_gateway.py`, `deeptutor/services/llm/config.py` |
| User identity and accounting | `deeptutor/services/llm/reservations.py`, `usage_ledger.py`, `web/app/(admin)/admin/ai-usage` |
| Settings and first-run setup | `web/app/(settings)/settings`, `web/app/(utility)/settings` |
| Licensing | `deeptutor/services/auth.py` (licence fields), `settings` router; unchanged in C3–C11 |
| Localisations | `web/locales/{en,de,de-AT,fa-IR,zh,uk,pl,fr}/app.json` |
| API/frontend contracts | `web/contracts` + the contract check in CI, green in C10 and untouched in C11 |

## 4. Database and migration safety

* `ai_reservations`, `ai_shadow_decisions`, `ai_media*` schemas are unchanged in C11.
* C11's only new schema is `ai_admission_links`, created **inside the test harness's
  temporary ledger** by `IntegratedAdmission._ensure_links()`. No production migration
  adds it, and no production code path creates it.
* `admission_authority.py` gained `hold()`, `annotate()` and `claim()`; its own tables
  and the path guard (rejecting `users` segments) are unchanged.
* The Product's existing databases are therefore untouched by C11, and a future
  checkout advancement needs no data migration for these phases.

## 5. Untracked Product data

The Product checkout holds **152** untracked entries (runtime data, `.venv`, local
configuration). They must not be overwritten by an advancement:

```bash
cd /d/Project/DeepTutor-Product
git status --porcelain | wc -l            # expect 152
git stash list                            # expect whatever the user had; do not touch
```

An untracked file collides with an advancement only if the integration branch adds a
path with the same name. Check before advancing:

```bash
git -C /d/AI/integration/lernfaro diff --name-only 0f4e2629e..HEAD > /d/AI/tmp/advance.txt
# then, for each path, confirm it is not present as an untracked file in the Product
```

## 6. Stale worktrees from other tools

`git worktree list` reports seven `prunable` worktrees under
`~/.local/share/opencode` and `~/.local/share/kilo`, all detached at unrelated commits
from other tools. They are **not** Lernfaro phase worktrees and C11 leaves them alone.
`git worktree prune` would remove their administrative records; that is the user's
decision, not this phase's.

## 7. Reversible advancement plan (for the next phase, not executed here)

Preconditions: clean integration worktree, all C11 gates green, a fresh backup of the
Product working tree, and explicit user authorisation.

1. **Back up, twice.** Tag the current Product tip locally
   (`product-preserved-0f4e2629e`) and copy `D:\Project\DeepTutor-Product` (working
   tree, not just the repo) to a dated folder under `D:\AI\backups\`.
2. **Inventory collisions.** Run the two commands in §5. Any collision is resolved by
   moving the untracked file aside — never by deleting it.
3. **Fast-forward only.** From the Product checkout:
   `git merge --ff-only product/lernfaro-consolidated-j3c`. If it is not a fast-forward,
   stop: the branches have diverged and a human must decide, not a script.
4. **Update the working tree.** `git checkout -f 0f4e2629e` first is *not* used: the
   ff-only merge updates tracked files and leaves untracked data in place.
5. **Verify.** `git rev-parse HEAD` equals the integration tip; `git status
   --porcelain | wc -l` still reports the untracked entries; the app starts
   (`tsc`, build, one API request); `git log -1` shows the C11 commit.
6. **Rollback.** `git reset --hard product-preserved-0f4e2629e` in the Product
   checkout, then restore any file moved aside in step 2. Because step 3 was
   fast-forward only, rollback is exact and loses nothing.

Explicitly out of scope and forbidden in this phase: pushing, deleting branches,
deleting worktrees, rewriting history, `git reset` in either checkout, and any
licence, payment or Sub2API change.

## 8. Verdict

**GO** to advance the Product checkout in the next phase, subject to §7's
preconditions and the C11 gate table (`PHASE_1J3_C11_ADMISSION_INTEGRATION.md` §14).

**NO-GO** for production hard quotas: consolidation is a repository operation and says
nothing about whether an installation-wide quota is safe to enforce. The blockers are
listed in §13 of the C11 document and are unchanged by moving a branch pointer.

## 9. Smallest justified next phase

C12: wire `model_bounds` into the reservation estimate for qualified models, verify the
live gateway dispatch path, and demonstrate the enforcing arithmetic in a dry run with
enforcement still off. That is one dimension, one deployment question, and no new
product surface — the smallest step that converts "qualified" into "usable".

---

## 10. C12 preflight (read-only, re-verified)

| Check | Result |
| --- | --- |
| Ancestry | C11 `690cb31d5` is an ancestor of the C12 HEAD; the branch is a straight line of local commits |
| Phase reachability | C3–C12 commits all reachable from `product/lernfaro-consolidated-j3c` |
| Integration worktree | clean at the end of the phase |
| Product checkout | `0f4e2629ef…`, 152 untracked entries, no tracked change |
| Ignored / user data | untouched; C12 wrote only to `D:\AI\tmp` and `evidence/c12` |
| Worktree registrations | Product + integration worktree + seven `prunable` entries from other tools (not touched) |
| Migrations | **none**: C12 added no table and no column — the measurement rides in the existing `detail_json` |
| Collisions | C12 adds no new top-level path; enumerate at transfer time with `git diff --name-only 0f4e2629e..HEAD` against the untracked list |
| Rollback | tag + working-tree copy before advancing; fast-forward only; `git reset --hard` back to the tag is the emergency route, never the procedure |
| Bundles | no bundle was created in C12; a bundle of the branch tip should be the first step of the transfer phase |

The transition is still **not executed**. Nothing in C12 moved a branch pointer, pruned a
worktree or touched the Product working tree.

---

## 11. C13 preflight and rehearsal (read-only)

| Check | Result |
| --- | --- |
| Fast-forward possible | yes — `0f4e2629e` is an ancestor of the integration tip |
| Product tracked tree | clean |
| Untracked files | 875 (porcelain's 152 lines collapse directories) |
| Ignored files | inventoried separately (`web/` 79 k, `.venv` 63 k, `.tmp-e2e-homes` 10.5 k, `data/` 832) |
| Collisions against 95 changed paths | **0** untracked, **0** ignored |
| Backups | `product-refs-c13.bundle` (verified complete history), `product-untracked-c13.tar.gz` (875 entries), `product-data-c13.tar.gz` (2 961 entries) under `D:\AI\backups\lernfaro` |
| Restore tag | `product-pre-c13-0f4e2629e` |
| Rehearsal | disposable worktree ff-merged to the integration tip; synthetic untracked sentinels survived |

The procedure, unchanged from §7 except that it is now rehearsed: tag, `git merge
--ff-only <tip>`, verify HEAD and the untracked count, and roll back by moving the
branch pointer back to the tag. `git reset --hard`, `git clean -fdx`, forced checkout
and recursive copying remain excluded.

**Not executed.** The post-consolidation smoke gate (build + browser suite from the
Product checkout) is what proves the migration, and it was not completed in C13, so the
advance is deferred to C14 rather than leaving the primary checkout unverified.

---

## 12. C14 — consolidation executed

`D:\Project\DeepTutor-Product` is the authoritative checkout. The advance was the
rehearsed fast-forward, nothing more:

```
git merge --ff-only product/lernfaro-consolidated-j3c     # exit 0
0f4e2629ef6a5600548ffdd2001b68661b965ee2 -> 61db905c10044355dc038889a4f017832636b0ce
```

Data preservation was measured, not assumed: all 875 untracked files match their
pre-advance sha1 manifest, 0 missing and 0 changed, and the three SQLite databases still
pass `PRAGMA integrity_check`. Backups (`product-refs-c13.bundle`, the untracked archive,
the data archive, tag `product-pre-c13-0f4e2629e`) were verified and one restore
rehearsal was performed into `D:\AI\tmp\c14-restore`.

Acceptance from the Product folder: 68 dedicated tests, contracts, typecheck, lint and
the production build pass; the live browser suite is 19/19; the backend serves
`D:\Project\DeepTutor-Product` (import root printed). The gateway's two missing cases are
closed — tool schemas reached the upstream with 134 counted tokens of overhead, and a
`json_schema` response format arrived intact and validated.

Rollback, should it ever be needed, remains a branch-pointer move back to
`product-pre-c13-0f4e2629e`; the untracked data never moved, so it needs no rollback.
