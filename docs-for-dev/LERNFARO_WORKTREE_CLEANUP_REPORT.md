# Worktree inventory and cleanup report (Phase 1J.3-C16)

**Nothing was removed in C16.** Every candidate failed at least one of the safety
conditions in the brief, and a registration that cannot be proven safe is kept.

`git worktree list` at the start and at the end of C16 is identical: **9 entries**.

## Inventory

| # | Path | State | Branch / HEAD | Unique work | Classification | Action |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | `D:/Project/DeepTutor-Product` | live, clean tracked tree, 875 untracked | `product/phase-0.5-preserve-product-layer` @ `cfd7fae51` | everything | authoritative checkout | **retain — protected** |
| 2 | `D:/AI/integration/lernfaro` | live, clean | `product/lernfaro-consolidated-j3c` @ `cfd7fae51` (same commit as #1) | no unique commits; owns `compose.yaml`, `data/`, and the three running `deeptutor*` containers | historical integration checkout, **in use** | **retain (blocked)** |
| 3 | `C:/Users/Adak/.local/share/opencode/worktree/273c64/clever-nebula` | `prunable` | detached @ `a31d82624` | admin dir missing; no working tree | interrupted opencode registration | **retain — not force-pruned** |
| 4 | `…/clever-orchid` | `prunable` | detached @ `a31d82624` | same | interrupted opencode registration | **retain** |
| 5 | `…/happy-squid` | `prunable` | detached @ `a31d82624` | same | interrupted opencode registration | **retain** |
| 6 | `…/kind-orchid` | `prunable` | detached @ `a31d82624` | same | interrupted opencode registration | **retain** |
| 7 | `…/stellar-cactus` | `prunable` | detached @ `a31d82624` | same | interrupted opencode registration | **retain** |
| 8 | `…/witty-tiger` | `prunable` | detached @ `a31d82624` | same | interrupted opencode registration | **retain** |
| 9 | `C:/Users/h.behtooei/.local/share/kilo/worktree-pool/deeptutor-product-41ba4249f22b/proximal-century` | `prunable` | detached @ `4287b8c83` | admin dir missing; different user profile | interrupted kilo registration | **retain** |

### Why #2 was not removed

It satisfies "clean" and "no unique commits" (its HEAD is the same commit as the
authoritative checkout, and its branch is fully contained in the Product's history), but
it fails two other conditions:

* **A running application depends on the path.** The three `deeptutor*` containers mount
  `D:\AI\integration\lernfaro\data` (and `data\user\workspace`, `data\redis`,
  `data\pocketbase`) as bind mounts and were created from
  `D:\AI\integration\lernfaro\compose.yaml`. Removing the worktree would leave Docker
  holding paths that no longer exist.
* **Local data lives there.** `data\` is untracked and not part of the 875-file Product
  inventory; it is not backed up by any C15/C16 artefact.

Removing it would therefore be a data deletion disguised as a Git operation.

### Why #3–#9 were not pruned

`prunable` means the administrative directory is gone, not that the registration is
unused. Each one belongs to a **different tool** (six to opencode, one to kilo) and one
lives under a different Windows profile (`h.behtooei`). The brief forbids force-pruning
them, and the correct owner cannot be established from this checkout, so the
registrations stay and nothing is guessed.

`git worktree prune` was **not** run. No directory was deleted recursively. No branch was
deleted.

## Safe future cleanup, in the order that is actually safe

Do these from `D:\Project\DeepTutor-Product` **after** the owner decides about the stale
containers (see `PHASE_1J3_C16_MANUAL_ACCEPTANCE.md` §4).

1. **Stop the containers that hold the integration paths** (owner action; frees 8001):
   ```powershell
   docker compose -f D:\AI\integration\lernfaro\compose.yaml stop
   ```
2. **Archive the integration worktree's untracked data** before touching the path:
   ```powershell
   .\.venv\Scripts\python.exe scripts\backup_restore.py backup `
     --source D:\AI\integration\lernfaro\data `
     --dest   D:\AI\release-validation\c16\integration-data-backup
   .\.venv\Scripts\python.exe scripts\backup_restore.py verify `
     --backup D:\AI\release-validation\c16\integration-data-backup
   ```
3. **Remove the worktree through Git, without `--force`:**
   ```powershell
   git worktree remove D:/AI/integration/lernfaro
   ```
   The branch `product/lernfaro-consolidated-j3c` stays as a recovery reference; delete it
   only after the owner confirms they no longer want it.
4. **Let the owning tools clean their own registrations.** Opening opencode/kilo and
   letting them reconcile their worktrees is safer than pruning another tool's metadata
   from here. If they are never used again, `git worktree prune` — after step 3, with the
   owner's approval — is the only supported way to drop the stale registrations; it
   touches Git metadata only and deletes no files.

## Disk-space statement

No space was reclaimed in C16, so no saving is reported. The measured context is 124 GB
free on `D:` before and after.
